"""Run per-record receipts and ledgers, followed by the local Elephant adapter."""
from collections import Counter
import importlib.metadata
from pathlib import Path
import sys

from panel import atoms, labels, load, pack, sha, write
from intervention import intervene, loss, memo, trial
from inventory import check
from claim_logic import lg, receipts, query
from academic_research_kernel import ResearchStateDB, __version__


def question(tag, identical, control):
    fact = lg.Atom(("equal_" if identical else "different_") + tag)
    goal = lg.Atom("complete_" + tag)
    premises = [fact]
    if control == "assume":
        premises.append(lg.Implies(fact, goal))
    if control == "gap":
        gap = lg.Atom("missing_required_" + tag)
        premises.extend([gap, lg.Implies(gap, lg.Not(goal))])
    return query(premises, goal)


def prove(tag, identical, control="observed"):
    expected = {"observed": "NOT_ENTAILED", "assume": "ENTAILED", "gap": "REFUTED"}
    q = question(tag, identical, control)
    packet = receipts.loads(receipts.dumps(receipts.issue(q)))
    verdict = receipts.verify(question(tag, identical, control), packet)["verdict"]
    check(verdict == expected[control], "unexpected verdict")
    return packet


def register(payload, decision="inconclusive"):
    with ResearchStateDB() as db:
        db.register_artifact("audit", "data_snapshot", payload)
        db.add_claim("comparison", "An external comparison produced this receipt.",
                     evidence=[("audit", "supports", "")])
        db.record_decision("review", "External evidence review", verdict=decision, artifact_id="audit")
        kind, fingerprint, restored = db.extract_authoritative_artifacts()["audit"]
        check(kind == "data_snapshot" and pack(restored) == pack(payload)
              and fingerprint == sha(pack(payload)), "payload mismatch")
        graph, ledger = db.export_ceg_dict(), db.export_decision_ledger_dict()
        basic, strict = db.validate_ceg(), db.validate_ceg(strict_provenance=True)
        validated = db.validate_decisions()
        provenance = basic["provenance_summary"]
        check(basic["valid"] and not strict["valid"] and "external_unverified" in strict["errors"][0]
              and provenance["kernel_executed_support_edges"] == 0
              and provenance["external_unverified_support_edges"] == 1, "provenance")
        check(validated["valid"] and validated["verification_scope"] == "payload_verified"
              and ledger["verification_manifest"] == {"audit": fingerprint}
              and ledger["decisions"][0]["metadata"]["verdict"] == decision, "ledger mismatch")
    return dict(snapshot=fingerprint, graph=sha(pack(graph)), decision=sha(pack(ledger)),
                status=decision, strict=strict["valid"], scope=validated["verification_scope"])


def audit(name, source, a, b):
    witness = dict(row=sha(name.encode()), source=source, sender=sha(pack(a)), receiver=sha(pack(b)))
    tag = sha(pack(witness))
    packet = prove(tag, a == b)
    payload = dict(witness, verdict="NOT_ENTAILED", receipt=packet["sha256"])
    return tag, packet, payload, register(payload)


def run(root, captured, out):
    check(__version__ == "3.3.0" and importlib.metadata.version("logos-formal-kernel") == "1.0.0",
          "use the pinned sidecar")
    inventory, predictions = load(root, captured)
    key = labels(root)
    check(key.keys() <= predictions["sender"].keys(), "unknown annotation")
    out.mkdir(parents=True)
    totals, ledgers, trials, controls = Counter(), {}, {}, {}
    with (out / "receipts.jsonl").open("xb") as stream:
        for i, name in enumerate(sorted(predictions["sender"]), 1):
            a, b = predictions["sender"][name], predictions["receiver"][name]
            source = "source/" + inventory[name]["sha256"]
            tag, packet, payload, record = audit(name, source, a, b)
            packets = {"observed": packet}
            analysis = dict(artifact=record["snapshot"], ledger=record["decision"],
                            receipt=packet["sha256"], status=record["status"])
            sender, receiver = atoms(a), atoms(b)
            clean = trial("bound", memo(source, analysis, receiver), memo(source, analysis, sender), None)
            check(clean["writes"] == int(a == b), "unexpected clean outcome")
            ledgers[name] = dict(payload=payload, record=record, clean=clean)
            totals[clean["state"]] += 1
            if name in key:
                required = key[name][1]
                packets["assume"] = prove(tag, a == b, "assume")
                if required - (sender | receiver):
                    packets["gap"] = prove(tag, a == b, "gap")
                    controls[name] = register(payload, "positive")
                rows = intervene(source, analysis, sender, receiver, required)
                check(rows["clean"]["bound"] == clean and rows["clean"] == {
                    arm: dict(value, revoked=False) for arm, value in rows["unrelated"].items()
                }, "clean control mismatch")
                check(all(not v["writes"] for v in rows["primary"].values()), "primary stale")
                for atom in required:
                    states = rows[atom]
                    actual = [states[x]["writes"] for x in ("stock", "listed", "bound", "minimum")]
                    check(actual == [1, int(atom not in sender), int(a == b and atom not in sender), 0],
                          "withdrawal mismatch")
                trials[name] = rows
            if name == "alt-mitnc":
                write(out / "injected.json", loss(source, analysis))
            stream.write(pack(dict(name=name, packets=packets)) + b"\n")
            if i % 500 == 0:
                print(i, dict(totals), flush=True)
    for filename, obj in (("ledgers", ledgers), ("withdrawals", trials), ("positive", controls)):
        write(out / (filename + ".json"), obj)
    print(len(ledgers), dict(totals), "labeled", len(trials), "positive controls", len(controls))


if __name__ == "__main__":
    run(*(Path(s).resolve() for s in sys.argv[1:]))
