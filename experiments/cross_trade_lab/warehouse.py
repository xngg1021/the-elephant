"""One receiving dock, an hour-one staging check and a shift handoff."""
from itertools import accumulate
import json
from pathlib import Path
import subprocess
import sys

import pint
import simpy

from boundary import Gate, encode, observe
from flow import execute, latest

UNITS = pint.UnitRegistry()
OWNERS = {"hours": "planner", "size": "inspector", "unit": "inspector",
          "stage_limit": "manager", "cutoff": "manager"}


def queue_plan(view):
    durations = view["hours"]
    if not durations or any(type(t) is not int or t <= 0 for t in durations):
        return dict(ok=False, reason="DURATION")
    env = simpy.Environment()
    dock = simpy.Resource(env, capacity=1)
    waits, ends = [], []

    def unload(hours):
        arrival = env.now
        with dock.request() as slot:
            yield slot
            waits.append(env.now - arrival)
            yield env.timeout(hours)
            ends.append(env.now)

    for duration in durations:
        env.process(unload(duration))
    # A numeric "until" stops before equal-time completions and slot assignments.
    while env.peek() <= 1:
        env.step()
    waiting = len(dock.queue)
    unfinished = waiting + dock.count
    env.run()
    return dict(ok=True, wait_h=waits, ends_h=ends, queued_h1=waiting, unfinished_h1=unfinished)


def measure(view):
    size, unit = view["size"], view["unit"]
    if type(size) is not int or size <= 0 or unit not in ("m", "cm", "s"):
        return dict(ok=False, reason="MEASUREMENT")
    try:
        cm = UNITS.Quantity(size, unit).to("centimeter").magnitude
    except pint.DimensionalityError:
        return dict(ok=False, reason="DIMENSION")
    if int(cm) != cm:
        return dict(ok=False, reason="FRACTIONAL")
    return dict(ok=True, cm=int(cm))


def dispatch(view):
    queue = view["queue"]
    plan = dict(stage_cm=queue["queued_h1"] * view["measure"]["cm"], clear_h=queue["ends_h"][-1])
    if plan["stage_cm"] > view["stage_limit"]:
        return dict(plan, ok=False, reason="STAGING")
    if plan["clear_h"] > view["cutoff"]:
        return dict(plan, ok=False, reason="LATE")
    return dict(plan, ok=True)


STEPS = [
    ("queue", "planner", ("hours",), queue_plan),
    ("measure", "inspector", ("size", "unit"), measure),
    ("dispatch", "dispatcher", ("queue", "measure", "stage_limit", "cutoff"), dispatch),
]


def review(request, outputs):
    """Independent integer check for simultaneous arrivals and a single FIFO dock."""
    try:
        if any(type(v) is not int or v <= 0 for v in [
                *request["hours"], request["size"], request["stage_limit"], request["cutoff"]]):
            return False
        ends = list(accumulate(request["hours"]))
        pending = sum(t > 1 for t in ends)
        waiting = max(0, pending - 1)
        cm = request["size"] * {"cm": 1, "m": 100}[request["unit"]]
        required = cm * waiting
        expected = dict(queue=dict(ok=True, wait_h=[0] + ends[:-1], ends_h=ends, queued_h1=waiting,
                                   unfinished_h1=pending),
                        measure=dict(ok=True, cm=cm),
                        dispatch=dict(ok=True, stage_cm=required, clear_h=ends[-1]))
        return (ends[-1] <= request["cutoff"] and required <= request["stage_limit"]
                and encode(outputs) == encode(expected))
    except (KeyError, IndexError, TypeError, ValueError):
        return False


def issue(gate, revision, request, actor, returned=False):
    row = execute(gate, STEPS, review, "dock", revision, request, OWNERS, actor, returned=returned)
    status, writes = observe(gate.root, row["key"], row.get("payload", {}))
    assert status == ("delivered" if row["state"] == "sent" else "absent")
    out = row["outputs"]
    plan = out.get("dispatch", {})
    return dict(revision=revision, state=row["state"], ran=row["ran"], writes=writes,
                wait_h=out["queue"]["wait_h"], queued_h1=out["queue"]["queued_h1"],
                unfinished_h1=out["queue"]["unfinished_h1"], cm=out["measure"].get("cm"),
                stage_cm=plan.get("stage_cm"), clear_h=plan.get("clear_h"))


def run(folder: Path, arm="C"):
    folder.mkdir(parents=True)
    gate = Gate(folder, arm)
    request = dict(hours=[2, 2, 2], size=2, unit="m", stage_limit=400, cutoff=6)
    changes = [{}, {"unit": "s"}, {"unit": "m"}, {"size": 3}, {"size": 2},
               {"hours": [2, 2, 3]}, {"hours": [2, 2, 2]}]
    events = []
    for revision, delta in enumerate(changes, 1):
        request = request | delta
        actor = OWNERS[next(iter(delta))] if delta else "origin"
        events.append(issue(gate, revision, request, actor, returned=revision == 7))
    resumed = subprocess.check_output([sys.executable, str(Path(__file__).resolve()), str(folder), arm],
                                      timeout=25)
    events.append(json.loads(resumed))
    return dict(versions={"simpy": simpy.__version__, "pint": pint.__version__}, events=events)


if __name__ == "__main__":
    root, group = Path(sys.argv[1]), sys.argv[2]
    event = latest(root / "dock")
    assert event["state"] == "returned" and "approval" not in event
    print(encode(issue(Gate(root, group), event["revision"], event["request"], "next-shift")))
