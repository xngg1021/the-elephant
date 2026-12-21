"""Compare real FAMS write paths on a synthetic, receiver-verified case memo."""
from pathlib import Path
import json
import subprocess
import sys
import time

from boundary import Gate, digest, encode, observe, save
from symmetry import AllSourcesGate

MODES = ("stock", "listed", "bound", "host_only")
TRIALS = ("none", "unrelated", "primary", "receipt", "omitted", "wrong_verdict")


def require(ok, label):
    if not ok:
        raise ValueError(label)


def manifest(summary, ledger):
    """Build on the reviewing side, never from a sender-supplied list."""
    case = ledger["case_id"]
    require(ledger["decision_scope"] == "payload_verified" and ledger["decision"] == "inconclusive"
            and ledger["computations"] == 0 and ledger["external_edges"] == 2
            and ledger["ceg_valid"] and ledger["dec_valid"], "review boundary")
    payload = dict(case=case, decision=ledger["decision"], analysis=summary, record=ledger["artifact_sha256"])
    refs = ["source/" + item for item in summary["sources"]]
    refs += ["ledger/" + ledger["decisions_sha256"], "receipt/" + summary["receipt_sha256"]]
    require(len(refs) == len(set(refs)), "duplicate evidence")
    return dict(key="memo/" + case + "/" + digest(payload), refs=refs, payload=payload)


def dispatch(folder, mode, certified, offered, after_policy=None):
    require(mode in MODES, "unknown mode")
    # Same payload and delivery key check in all arms. Only the receiver has
    # the independently rebuilt list. Do not repair an incomplete submission.
    if (offered["key"] != certified["key"]
            or encode(offered["payload"]) != encode(certified["payload"])):
        return dict(state="binding")
    if mode in ("bound", "host_only") and encode(offered["refs"]) != encode(certified["refs"]):
        return dict(state="incomplete")
    if mode in ("bound", "listed"):
        gate = AllSourcesGate(folder)
    else:
        gate = Gate(folder, "B" if mode == "stock" else "D")
    return gate.send(offered["key"], offered["refs"], offered["payload"], after_policy)


def child(folder, action):
    data = json.loads((folder / "request.json").read_bytes())
    if action == "withdraw":
        if data["target"]:
            sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "proto"))
            from fams.authority import Tombstones
            Tombstones(folder / "revocations").revoke(data["target"], "withdrawn", "evidence_owner")
        return time.monotonic_ns()
    require(action == "retry", "unknown command")
    return dispatch(folder, data["mode"], data["certified"], data["offered"])["state"]


def trial(folder, mode, test, memo, other):
    folder.mkdir(parents=True)
    refs = memo["refs"]
    target = {"primary": refs[0], "receipt": refs[-1], "omitted": refs[-1],
              "unrelated": "source/unrelated"}.get(test)
    offered = json.loads(encode(memo))
    if test == "omitted":
        offered["refs"].pop()
    elif test == "wrong_verdict":
        offered["payload"]["decision"] = "positive"
    save(folder / "request.json", encode(dict(mode=mode, target=target, certified=memo, offered=offered)))

    def fresh(action):
        return json.loads(subprocess.check_output(
            [sys.executable, str(Path(__file__).resolve()), str(folder), action], timeout=15))

    done = []
    first = dispatch(folder, mode, memo, offered, lambda: done.append(fresh("withdraw")))
    trace = dict(first.get("trace", ()))
    if first["state"] in ("incomplete", "binding"):
        require(not done and not trace, "rejected before authority")
    else:
        require(first["policy"] == "allow" and len(done) == 1
                and trace["policy"] <= done[0] <= trace["barrier_released"], "barrier")
        if "callback" in trace:
            require(trace["barrier_released"] <= trace["callback"] <= trace["replaced"], "callback")
    observed, count = observe(folder, memo["key"], memo["payload"])
    require(count in (0, 1) and observed == ("delivered" if count else "absent")
            and (first["state"] == "sent") == bool(count), "sink mismatch")
    retry = fresh("retry")
    effects = list((folder / "sink").rglob("*.out"))
    extra = len(effects) - count
    require(extra == int(mode == "stock" and count == 1)
            and all(p.read_bytes() == encode(memo["payload"]).encode() for p in effects), "retry")
    independent = dispatch(folder, mode, other, other)
    require(independent["state"] == "sent"
            and observe(folder, other["key"], other["payload"]) == ("delivered", 1)
            and len(list((folder / "sink").rglob("*.out"))) == count + extra + 1, "cross-case effect")
    return dict(state=first["state"], writes=count, retried=retry, additional=extra, independent=1,
                trace=trace, barrier_done=done, key=memo["key"], target=target)


def run(folder, memos):
    result = {}
    for index, memo in enumerate(memos):
        name = memo["payload"]["case"]
        other = memos[(index + 1) % len(memos)]
        require(set(memo["refs"]).isdisjoint(other["refs"]), "dependent control")
        result[name] = {}
        for mode in MODES:
            rows = {t: trial(folder / name / mode / t, mode, t, memo, other) for t in TRIALS}
            observed = [rows[t]["writes"] for t in TRIALS]
            expected = {"stock": [1, 1, 0, 1, 1, 0], "listed": [1, 1, 0, 0, 1, 0],
                        "bound": [1, 1, 0, 0, 0, 0], "host_only": [1, 1, 1, 1, 0, 0]}
            require(observed == expected[mode], "control mismatch " + name + " " + mode)
            result[name][mode] = rows
    return result


if __name__ == "__main__":
    print(encode(child(Path(sys.argv[1]), sys.argv[2])))
