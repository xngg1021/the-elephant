"""One ARK 3.3.0 ledger per case. External receipts remain external."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from academic_research_kernel import ResearchStateDB, __version__


def require(ok, label):
    if not ok:
        raise ValueError(label)


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def snapshot(case_id, summary):
    require(__version__ == "3.3.0", "wrong ARK environment")
    require(re.fullmatch("[a-z0-9][a-z0-9._-]{0,63}", case_id), "invalid case ID")
    for name in ("source_sha256", "receipt_sha256"):
        value = summary.get(name)
        require(isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value), name)
    verdict = summary.get("verdict")
    require(isinstance(verdict, str) and re.fullmatch("[A-Za-z0-9_-]{1,64}", verdict), "verdict")
    require("witness" in summary, "witness")
    for name in ("observation", "claim"):
        if name in summary:
            text = summary[name]
            require(isinstance(text, str) and 0 < len(text) <= 1000 and not text.startswith("-"), name)
    return dict(case_id=case_id, external=summary)


def ledger(folder, action, *args):
    # Absolute interpreter and isolated module lookup avoid picking up a different CLI on PATH.
    cmd = [sys.executable, "-I", "-B", "-m", "academic_research_kernel", "ledger",
           "--db", "case.db", "--action", action, *args]
    reply = subprocess.run(cmd, cwd=folder, capture_output=True, timeout=30)
    require(reply.returncode == 0, "ARK action failed: " + action)
    return json.loads(reply.stdout)


def decision(folder, case_id, verdict, linked):
    link = ["--artifact-id", "audit"] if linked else []
    saved = ledger(folder, "record-decision", "--decision-id", case_id, "--title", "External audit",
                   "--rationale", "External evidence only.", "--status", "active", "--verdict", verdict, *link)
    check = ledger(folder, "validate-decisions")
    require(saved["verdict"] == verdict and check["valid"], "decision mismatch")
    expected = "payload_verified" if linked else "structure_and_self_consistency_only"
    require(check["verification_scope"] == expected, "unexpected decision verification scope")
    return dict(verdict=saved["verdict"], linked=linked, valid=check["valid"], scope=check["verification_scope"])


def run(folder: Path, case_id: str, summary: dict) -> dict:
    payload = snapshot(case_id, summary)
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "snapshot.json").write_bytes(encode(payload))
    accepted = ledger(folder, "register-artifact", "--artifact-id", "audit", "--artifact-kind", "data_snapshot",
                      "--payload-file", "snapshot.json")
    require(accepted["payload_sha256"] == digest(payload), "registration mismatch")
    observed = summary.get("observation", "The external probe reports witness digest " + digest(summary["witness"]))
    scope = summary.get("claim", "Under the submitted premises the external result is " + summary["verdict"])
    for name, kind, text in (("witness", "empirical_finding", observed), ("scope", "theoretical_claim", scope)):
        ledger(folder, "add-claim", "--artifact-id", "audit", "--claim-id", name, "--claim-type", kind,
               "--text", text)
    # Copy the closed, pre-decision SQLite snapshot to disposable DBs. Vary only verdict and link.
    require(not (folder / "case.db-wal").exists(), "open writer")
    controls = []
    for linked, verdict in [(False, "inconclusive"), (False, "positive"), (True, "positive")]:
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            probe = Path(temp)
            (probe / "case.db").write_bytes((folder / "case.db").read_bytes())
            controls.append(decision(probe, case_id, verdict, linked))
    decision(folder, case_id, "inconclusive", True)
    require(ledger(folder, "validate-ceg")["valid"], "invalid evidence graph")
    for name in ("ceg", "decisions"):
        (folder / (name + ".json")).write_bytes(encode(ledger(folder, "export-" + name)))
    return dict(verify(folder, case_id, summary), decision_controls=controls)


def verify(folder: Path, case_id: str, summary: dict) -> dict:
    """Reopen read-only against a caller-provided independently recomputed result."""
    payload = snapshot(case_id, summary)
    require((folder / "snapshot.json").read_bytes() == encode(payload), "changed external input")
    with ResearchStateDB(folder / "case.db", readonly=True) as db:
        kind, sha, restored = db.extract_authoritative_artifacts()["audit"]
        require(kind == "data_snapshot" and sha == digest(payload) and encode(restored) == encode(payload),
                "changed artifact")
        graph, decisions = db.export_ceg_dict(), db.export_decision_ledger_dict()
        require((folder / "ceg.json").read_bytes() == encode(graph), "graph drift")
        require((folder / "decisions.json").read_bytes() == encode(decisions), "decision drift")
        base, dec = db.validate_ceg(), db.validate_decisions()
        provenance = base["provenance_summary"]
        require(base["valid"] and dec["valid"] and decisions["verification_manifest"] == {"audit": sha},
                "unverified binding")
        entry, = decisions["decisions"]
        require(entry["id"] == case_id and entry["metadata"]["verdict"] == "inconclusive", "case mismatch")
        require(provenance["kernel_executed_support_edges"] == 0 and
                provenance["external_unverified_support_edges"] == 2, "unexpected execution")
        strict = db.validate_ceg(strict_provenance=True)
        # Self-consistent portable labels alone cannot establish execution in the authoritative DB.
        changed = json.loads(encode(graph))
        for item in changed["evidence_anchors"] + changed["support_edges"]:
            item["metadata"]["artifact_provenance_tier"] = "kernel_executed"
        del changed["graph_id"], changed["graph_digest"]
        new_digest = digest(changed)
        changed.update(graph_id="ceg-" + new_digest[:16], graph_digest=new_digest)
        ordinary = db.validate_ceg(changed)
        guarded = db.validate_ceg(changed, strict_provenance=True)
        require(ordinary["valid"] and ordinary["provenance_summary"] == provenance, "tier drift")
        for result in (strict, guarded):
            require(not result["valid"] and result["provenance_summary"] == provenance and
                    len(result["errors"]) == 1 and "external_unverified" in result["errors"][0],
                    "unexpected strict provenance result")
    return dict(ark=__version__, case_id=case_id, artifact_sha256=sha, graph_sha256=digest(graph),
                decisions_sha256=digest(decisions), ceg_protocol=graph["protocol"],
                ceg_valid=base["valid"], dec_valid=dec["valid"], decision=entry["metadata"]["verdict"],
                decision_scope=dec["verification_scope"], computations=provenance["kernel_executed_support_edges"],
                external_edges=provenance["external_unverified_support_edges"], strict_valid=strict["valid"],
                label_control=dict(valid=ordinary["valid"], strict_valid=guarded["valid"],
                                   computations=ordinary["provenance_summary"]["kernel_executed_support_edges"]))
