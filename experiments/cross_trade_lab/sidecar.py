"""Offline evidence sidecar. A late finish is the negation of the deadline claim."""
import argparse
import dataclasses
import hashlib
import json
from importlib.metadata import version
from pathlib import Path

from academic_research_kernel.state_db import ResearchStateDB
from logos_engine import (TemporalConstraint as Rel, TemporalCycleStep, TemporalSatCertificate,
                          TemporalUnsatCertificate, certify_temporal_constraints,
                          verify_temporal_certificate)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def hours(finish, due):
    # Event names have no numeric semantics in Logos. Ground both events on one clock.
    require(all(type(n) is int and 0 <= n <= 24 for n in (finish, due)), "day-hour required")
    return [Rel(f"h{i}", "<", f"h{i+1}", f"clock-{i}") for i in range(24)] + [
        Rel("finish", "==", f"h{finish}", "selected-plan.finish"),
        Rel("due", "==", f"h{due}", "request.deadline"),
        Rel("due", "<", "finish", "negated-claim")]


def check_db(path, rows, verify):
    with ResearchStateDB(path, readonly=verify) as db:
        if not verify:
            db.batch_ingest(rows)
        saved = db.extract_authoritative_artifacts()
        for row in rows:
            kind, _, payload = saved[row["artifact_id"]]
            require(kind == row["kind"] and payload == row["payload"], "artifact mismatch")
        traces = [db.trace_lineage_verified(name) for name in ("observed", "counterfactual")]
        ancestry = [{"request"}, {"observed", "request", "revised"}]
        for t, expected in zip(traces, ancestry):
            require(t["verification_status"] == "intact" and set(t["ancestors"]) == expected,
                    "unexpected lineage")
        return [t["verification_status"] for t in traces]


def run(source, directory, verify):
    versions = {p: version(p) for p in ("academic-research-kernel", "logos-formal-kernel")}
    require(list(versions.values()) == ["3.3.0", "1.0.0"], "unexpected kernel version")
    raw = source.read_bytes()
    doc = json.loads(raw)
    request, choice = doc["request"], doc["outputs"]["choice"]
    schedule = doc["outputs"]["schedule"]
    require(choice["ok"] is True and schedule["ok"] is True, "successful plan required")
    plan, = [row for row in schedule["rows"] if row["id"] == choice["id"]]
    finish, due = plan["finish"], request["deadline"]
    require(plan["status"] == "OPTIMAL" and finish == plan["install"][1] == choice["finish"],
            "schedule and choice disagree")
    original = hours(finish, due)
    revised = dict(request, deadline=finish - 1)
    changed = hours(finish, revised["deadline"])
    if not verify:
        directory.mkdir(parents=True, exist_ok=False)
    dbpath = directory / "audit.db"
    rows = [
        dict(artifact_id="request", kind="source", payload=request),
        dict(artifact_id="observed", kind="data_snapshot", parents=["request"],
             payload={"executor": "external", "event": doc, "sha256": hashlib.sha256(raw).hexdigest()}),
        dict(artifact_id="revised", kind="source", payload=revised),
        dict(artifact_id="counterfactual", kind="data_snapshot", parents=["observed", "revised"],
             payload={"frozen_finish": finish, "new_limit": revised["deadline"], "rescheduled": False})]
    lineage = check_db(dbpath, rows, verify)
    # Never write to the evidence DB during verification. Replay the same-ID control in memory.
    with ResearchStateDB() as probe:
        probe.batch_ingest(rows[:1])
        require(probe.batch_ingest(rows[:1])[0]["replayed"], "exact replay did not match")
        try:
            probe.register_artifact("request", "source", revised)
        except ValueError as exc:
            require("Artifact collision" in str(exc), "unexpected ARK rejection")
        else:
            raise ValueError("changed source accepted under old ID")

    certificates = []
    for name, constraints in (("original", original), ("changed", changed)):
        path = directory / (name + ".json")
        expected = [dataclasses.asdict(x) for x in constraints]
        if not verify:
            sat, cert = certify_temporal_constraints(constraints)
            path.write_text(json.dumps(dict(constraints=expected, sat=sat, proof=dataclasses.asdict(cert)),
                                       sort_keys=True), encoding="utf-8")
        packet = json.loads(path.read_bytes())
        require(packet["constraints"] == expected and type(packet["sat"]) is bool, "query drift")
        evidence = packet["proof"]
        cert = (TemporalSatCertificate(**evidence) if packet["sat"] else
                TemporalUnsatCertificate(tuple(TemporalCycleStep(**s) for s in evidence["steps"])))
        ok, detail = verify_temporal_certificate(constraints, cert)
        require(ok, detail)
        certificates.append(cert)
    sat = [isinstance(c, TemporalSatCertificate) for c in certificates]
    require(sat == [False, True], "expected a timely event and a late counterfactual")
    require(not verify_temporal_certificate(changed, certificates[0])[0], "stale certificate accepted")
    return dict(versions=versions, source_sha256=rows[1]["payload"]["sha256"],
                hours=[[finish, due], [finish, revised["deadline"]]], late_satisfiable=sat,
                verified=[True, True], lineage=lineage,
                old_input_rejected=True, old_certificate_rejected=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--verify", action="store_true")
    print(json.dumps(run(**vars(parser.parse_args())), sort_keys=True))
