"""Replay silent real omissions through the previous full disk ledger and release manifest."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import subprocess
import tempfile

from panel import atoms, labels, load, pack, sha, write
from inventory import check
from intervention import guarded
from joint import question, receipts
from boundary import encode, observe, save, digest
import claim_ledger
import claim_release


def exercise(request, target):
    req = dict(mode="bound", certified=request, offered=request, target=target)
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        save(folder / "request.json", encode(req))

        def child(action):
            cmd = [sys.executable, str(Path(claim_release.__file__).resolve()), temp, action]
            return json.loads(subprocess.check_output(cmd, timeout=30))

        barrier = []
        first = claim_release.dispatch(folder, "bound", request, request, lambda: barrier.append(child("withdraw")))
        trace = dict(first["trace"])
        check(first["policy"] == "allow" and trace["policy"] <= barrier[0] <= trace["barrier_released"]
              <= trace["supplementary_check"], "barrier")
        if "callback" in trace:
            check(trace["supplementary_check"] <= trace["callback"] <= trace["replaced"], "write order")
        observed = observe(folder, request["key"], request["payload"])
        retry = child("retry")
        check(observed == observe(folder, request["key"], request["payload"]), "retry changed sink")
        expected = int(target not in request["refs"])
        check(observed == (("delivered", 1) if expected else ("absent", 0))
              and retry == ("recovered" if expected else "withdrawn")
              and first["state"] == ("sent" if expected else "withdrawn"), "wrong handoff")
        return dict(writes=expected, retry=retry, trace=trace, revoked_at=barrier[0])


def verify_case(job):
    name, raw, a, b, missing, packet, out = job
    case = "blind-" + sha(name.encode())[:24]
    witness = dict(row=sha(name.encode()), source="source/" + raw, sender=sha(pack(a)), receiver=sha(pack(b)))
    verdict = receipts.verify(question(sha(pack(witness)), a == b, "observed"), packet)["verdict"]
    check(verdict == "NOT_ENTAILED", "unexpected verdict")

    def ref(atom):
        return digest([raw, atom])

    def summary(prediction):
        return dict(source_sha256=raw, sources=[raw] + [ref(x) for x in sorted(atoms(prediction))],
                    verdict=verdict, receipt_sha256=packet["sha256"], witness=witness)

    folder = out / case
    saved = claim_ledger.run(folder, case, summary(a))
    reopened = claim_ledger.verify(folder, case, summary(b))
    check(all(saved[k] == v for k, v in reopened.items()), "disk ledger drift")
    req = claim_release.manifest(summary(b), reopened)
    check(req == claim_release.manifest(summary(a), saved), "independent reconstruction")
    controls = {label: exercise(req, req["refs"][n]) for label, n in (("primary", 0), ("ledger", -2), ("receipt", -1))}
    stale = {x: exercise(req, "source/" + ref(x)) for x in sorted(missing)}
    minimum = tuple(req["refs"]) + tuple("source/" + ref(x) for x in sorted(missing))
    with tempfile.TemporaryDirectory() as tmp:
        check(guarded(Path(tmp), req, req, minimum)["state"] == "review", "missed review")
    return name, dict(ledger=saved, controls=controls, stale=stale)


def main(root, captured, joint, out):
    inventory, output = load(root, captured)
    packets = {}
    with (joint / "receipts.jsonl").open("rb") as stream:
        for line in stream:
            row = json.loads(line)
            packets[row["name"]] = row["packets"]["observed"]
    out.mkdir(parents=True)
    cases = []
    for name, (group, required) in labels(root).items():
        a, b = output["sender"][name], output["receiver"][name]
        if group != "synthetic" and a == b and required - atoms(a):
            cases.append((name, inventory[name]["sha256"], a, b, required - atoms(a), packets[name], out))
    with ThreadPoolExecutor(max_workers=3) as workers:
        records = dict(workers.map(verify_case, cases))
    write(out / "disk.json", records)
    print(len(records), "disk cases", sum(len(r["stale"]) for r in records.values()), "withdrawals")


if __name__ == "__main__":
    main(*(Path(s).resolve() for s in sys.argv[1:]))
