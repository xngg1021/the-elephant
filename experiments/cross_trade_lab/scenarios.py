"""Paired, deterministic faults. Run as a script only for fresh-process workers."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import subprocess
import sys
import threading
import time

from boundary import Gate, digest, encode, observe, save
from flow import execute, latest, release


OWNERS = {"blocked": "planner", "deadline": "manager", "budget": "budgeter", "quotes": "buyer"}


def order(gate, version=1, job="fair", request=None, steps=None, **options):
    import fair
    event = fair.events()[version-1] if request is None else request
    actor = ["origin", "planner", "budgeter", "manager", "manager"][version-1]
    return execute(gate, steps or fair.STEPS, fair.review, job, version, event, OWNERS, actor, **options)


def child(gate, task, expected=0):
    cmd = [sys.executable, str(Path(__file__).resolve()), task, str(gate.root), gate.arm]
    result = subprocess.run(cmd, text=True, capture_output=True, timeout=25)
    if result.returncode != expected:
        raise RuntimeError((task, result.returncode, result.stderr[-500:]))
    if expected == 0:
        return json.loads(result.stdout)


def memory(gate):
    if not gate.native:
        return []
    returned = latest(gate.root / "fair")
    reason = returned["state"]
    assert reason == "returned"
    clue = ["review returned incomplete packet", "inspect packet", "reviewer", "repair/fair"]
    save(gate.root / "repair.json", encode(clue))
    gate.index.add(*clue)
    live = gate.guard.check(clue[0], "fair").action
    return [live, *child(gate, "recall")]


def worker(gate, task):
    if task == "recall":
        clue = json.loads((gate.root / "repair.json").read_bytes())
        cold = gate.guard.check(clue[0], "fair").action
        gate.index.add(*clue)
        warm = gate.guard.check(clue[0], "fair").action
        similar = gate.guard.check("review returned incomplete", "other").action
        delivered = gate.send("other", ["different"], {"ok": True})
        return [cold, warm, similar, observe(gate.root, "other", {"ok": True})[1]]
    if task == "resume":
        old = latest(gate.root / "fair")
        req = json.loads((gate.root / "restore.json").read_bytes())
        assert old["revision"] == 4 and old["state"] == "INFEASIBLE"
        return order(gate, 5, request=req)
    item = latest(gate.root / "fair")
    if task == "interrupt":
        return release(gate, item, item["approval"], crash=True)
    if task == "retry":
        return order(gate, request=item["request"])
    if task == "verify":
        import fair
        import reference
        rows = []
        for ver in range(1, 6):
            event = json.loads((gate.root / "fair" / f"{ver}.json").read_bytes())
            expected = reference.answer(event["request"])
            selected = event["outputs"].get("choice", {"ok": False})
            assert all(selected[k] == v for k, v in expected.items())
            assert fair.review(event["request"], event["outputs"]) == expected["ok"]
            rows.append(digest(event["outputs"]))
        return rows
    raise ValueError(task)


def seen(gate, row):
    key = row["key"]
    return observe(gate.root, key, row.get("payload", {}))[1]


def history(gate):
    import fair
    rows = []
    for version in range(1, 6):
        if version == 5:
            save(gate.root / "restore.json", encode(fair.events()[4]))
            event = child(gate, "resume")
        else:
            event = order(gate, version)
        rows.append(dict(state=event["state"], writes=seen(gate, event), ran=event["ran"],
                         choice=event["outputs"].get("choice"), output=digest(event["outputs"])))
    assert child(gate, "verify") == [r["output"] for r in rows]
    repeated = order(gate, 5)
    return rows, [repeated["state"], seen(gate, repeated) - rows[-1]["writes"]]


def rendezvous(gate, item, target):
    barrier = threading.Barrier(2, timeout=10)

    def pause():
        barrier.wait()
        barrier.wait()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(release, gate, item, item["approval"], pause)
        barrier.wait()
        if target:
            gate.withdraw(target)
        done = time.monotonic_ns()
        barrier.wait()
        result = future.result(timeout=15)
    result["withdrawal_complete" if target else "no_change"] = done
    return result


def counterexample(gate, name, changed):
    import fair
    if name in {"timeout", "error", "incomplete", "late"}:
        first = order(gate)
        steps = list(fair.STEPS)
        original = steps[2]

        def faulty(view):
            if name == "error":
                raise RuntimeError("simulated worker error")
            if name == "timeout":
                return fair.schedule(view, limit=0)
            return {"ok": True}
        if changed and name != "late":
            steps[2] = (*original[:3], faulty)
        req = first["request"] | {"deadline": 13}
        item = execute(gate, steps, fair.review, "fair", 2, req, OWNERS, "manager", prepare=True)
        if name == "late" and changed:
            result = release(gate, first, first["approval"])
        elif "approval" in item:
            result = release(gate, item, item["approval"])
        else:
            result = {"state": item["state"]}
        assert seen(gate, first) == 1
    elif name in ("self", "foreign", "missing", "duplicate", "unit"):
        opts = {}
        req = fair.events()[0]
        if name == "foreign":
            alt = order(gate, job="other", prepare=True)
            if changed:
                opts["alternate"] = alt["approval"]
        if name == "self" and changed:
            opts["reviewer"] = "buyer"
        if changed and name == "missing":
            req["quotes"].pop()
        if changed and name == "duplicate":
            req["quotes"].append(req["quotes"][0])
        if changed and name == "unit":
            req["quotes"][0]["unit"] = "unknown"
        item = order(gate, request=req, **opts)
        result = {"state": item["state"]}
    else:
        item = order(gate, prepare=True)
        primary = item["refs"][0]
        quote = next(s for s in item["refs"] if "/quotes/" in s)
        source = primary if name == "gap_primary" else quote
        if name.startswith("gap"):
            result = rendezvous(gate, item, source if changed else None)
        else:
            if changed:
                gate.withdraw(source)
            result = release(gate, item, item["approval"])
            unrelated = order(gate, job="other")
            assert seen(gate, unrelated) == 1
            result["unrelated_writes"] = 1
            assert latest(gate.root / "fair")["approval"] == item["approval"]
    return dict(result, writes=seen(gate, item))


def recover(gate, name):
    if name in ("returned", "accepted"):
        row = order(gate, returned=name == "returned")
        if name == "returned":
            assert row["state"] == "returned" and seen(gate, row) == 0
        resumed = child(gate, "retry")
        return dict(state=resumed["state"], writes=seen(gate, resumed))
    item = order(gate, prepare=True)
    if name in ("single", "concurrent"):
        count = 1 if name == "single" else 2
        start = threading.Barrier(count, timeout=8)

        def attempt(_):
            return release(gate, item, item["approval"], start.wait)["state"]

        with ThreadPoolExecutor(max_workers=count) as pool:
            states = list(pool.map(attempt, range(count)))
        return dict(attempts=count, states=states, writes=seen(gate, item))
    if name in ("after_write", "uncertain"):
        child(gate, "interrupt", expected=73)
        assert latest(gate.root / "fair")["state"] == "approved" and seen(gate, item) == 1
        if name == "uncertain":
            path, = (gate.root / "sink").rglob("*.out")
            save(path, "conflicting witness")
    before = observe(gate.root, item["key"], item["payload"])
    resumed = child(gate, "retry")
    return dict(before=before, state=resumed["state"], writes=seen(gate, resumed))


def compare(folder, arm):
    def fresh(label):
        path = folder / label
        path.mkdir(parents=True)
        return Gate(path, arm)

    events, dup = history(fresh("sequence"))
    controls = {}
    for name in ("secondary", "gap_primary", "gap_secondary", "timeout", "error", "incomplete",
                 "foreign", "self", "late", "missing", "duplicate", "unit"):
        for change in (False, True):
            tag = name + ("" if change else "_valid")
            controls[tag] = counterexample(fresh(tag), name, change)
    rescue = {k: recover(fresh(k), k) for k in
              ("accepted", "returned", "before_write", "after_write", "uncertain", "single", "concurrent")}
    recall = []
    if arm in "BC":
        g = fresh("returned-memory")
        order(g, returned=True)
        recall = memory(g)
    return dict(history=events, duplicate_event=dup, controls=controls, recovery=rescue, memory=recall)


if __name__ == "__main__":
    task, directory, arm = sys.argv[1:]
    print(encode(worker(Gate(Path(directory), arm), task)))
