"""Laboratory counterfactuals. A reference minimum must come from an outside reviewer."""
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from boundary import digest, observe
from claim_release import dispatch, require

ARMS = ("stock", "listed", "bound", "minimum")


def guarded(folder, expected, offered, minimum, after_policy=None):
    """The trusted review record is bound to the source. An absent inventory never suffices."""
    if (not isinstance(minimum, tuple) or not minimum or len(set(minimum)) != len(minimum)
            or not all(isinstance(x, str) and x for x in minimum)
            or not expected["refs"] or expected["refs"][0] != minimum[0]
            or not set(minimum).issubset(expected["refs"])):
        return dict(state="review")
    return dispatch(folder, "bound", expected, offered, after_policy)


def unit(source, atom):
    return "evidence/" + digest([source, atom])


def memo(source, analysis, evidence):
    payload = dict(document=source, audit=analysis)
    return dict(key="audit/" + digest(payload), payload=payload,
                refs=[source, *[unit(source, x) for x in sorted(evidence)]])


def trial(arm, expected, offered, minimum, target=None):
    """A new authority connection and a committed withdrawal inside the deterministic barrier."""
    require(arm in ARMS, "unknown arm")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        done = []

        def pause():
            if target:
                from fams.authority import Tombstones
                Tombstones(root / "revocations").revoke(target, "withdrawn", "reviewer")
            done.append(time.monotonic_ns())

        if arm == "minimum":
            first = guarded(root, expected, offered, minimum, pause)
        else:
            first = dispatch(root, arm, expected, offered, pause)
        trace = dict(first.get("trace", []))
        if first["state"] in ("review", "incomplete", "binding"):
            require(not done and not trace, "late rejection")
        else:
            require(first["policy"] == "allow" and len(done) == 1 and
                    trace["policy"] <= done[0] <= trace["barrier_released"], "barrier order")
            if "callback" in trace:
                require(trace["barrier_released"] <= trace["callback"] <= trace["replaced"], "write order")
        seen, count = observe(root, expected["key"], expected["payload"])
        require(count in (0, 1) and seen == ("delivered" if count else "absent")
                and count == len(list((root / "sink").rglob("*.out")))
                and (first["state"] == "sent") == bool(count), "write mismatch")
        return dict(state=first["state"], writes=count, revoked=bool(done and target))


def intervene(source, analysis, sender, receiver, required):
    expected = memo(source, analysis, receiver)
    offered = memo(source, analysis, sender)
    minimum = tuple(memo(source, analysis, required)["refs"])
    cases = {"clean": None, "unrelated": "unrelated", "primary": source}
    cases.update({x: unit(source, x) for x in sorted(required)})
    return {k: {arm: trial(arm, expected, offered, minimum, target) for arm in ARMS}
            for k, target in cases.items()}


def loss(source, analysis):
    """Same missing supplement on both ends. Vary whether the reviewer also loses it."""
    expected = memo(source, analysis, {"flags/notice"})
    full = tuple(memo(source, analysis, {"flags/notice", "refs/addendum.pdf"})["refs"])
    target = unit(source, "refs/addendum.pdf")
    with_item = dict(expected, refs=list(full))
    return {name: trial("minimum", doc, doc, refs, target)
            for name, doc, refs in (("two_omit", expected, full), ("three_omit", expected, tuple(expected["refs"])),
                                    ("complete", with_item, full), ("no_record", expected, None))}
