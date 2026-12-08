"""Record a measured strict score and per-slug text observations for one reply."""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from map_40_8 import SLUG_NAME, family_of

KERNEL = Path(__file__).resolve().parent


def process(args, **options):
    return subprocess.run(args, capture_output=True, timeout=180, **options)


def record(prefix):
    default = KERNEL.parents[2] / "drop/rfc143379-20261125-reply-stage/RFC-REPLY-FULL-TREATMENT-20261206.md"
    reply = Path(os.environ.get("ELEPHANT_REPLY", default)).read_bytes()
    text = reply.decode("utf-8").casefold()
    locator = "urn:sha256:" + sha256(reply).hexdigest()
    out = Path(os.environ.get("ELEPHANT_COMPOSITION_OUT", KERNEL)).resolve()
    scripts = ["40-8-reply-strict.py", "map_40_8.py", "check-40-8-map.py", "build-40-8-evidence.py"]
    bindings = {name: sha256((KERNEL / name).read_bytes()).hexdigest() for name in scripts}
    now = datetime.now(timezone.utc).isoformat()
    with TemporaryDirectory() as temp:
        work = Path(temp)
        source, anchors = work / "reply.md", work / "anchors.json"
        source.write_bytes(reply)
        env = dict(os.environ, ELEPHANT_REPLY=str(source), ELEPHANT_EVIDENCE_OUT=str(anchors))
        process([sys.executable, str(KERNEL / "check-40-8-map.py")], check=True, env=env)
        strict = process([sys.executable, str(KERNEL / "40-8-reply-strict.py")], text=True, env=env)
        score = re.search(r"^40/8 composition \(STRICT[^\n]*? — (\d+)/40 fired", strict.stdout, re.M)
        if not score or strict.returncode not in (0, 1):
            raise ValueError("strict composition unavailable")
        count = int(score[1])
        if count > 40 or (count == 40) != (strict.returncode == 0):
            raise ValueError("strict score and exit status disagree")
        process([sys.executable, str(KERNEL / "build-40-8-evidence.py")], check=True, env=env)
        rows = json.loads(anchors.read_bytes())
        if set(rows) != set(SLUG_NAME):
            raise ValueError("incomplete mechanism observations")
        from academic_research_kernel.state_db import (
            validate_ceg_semantics, validate_decision_ledger_semantics, validate_schema,
        )

        def ark(*args):
            proc = process([os.environ.get("ARK", "academic-research-kernel"), "ledger", "--db",
                            str(work / "record.db"), *args], text=True)
            if proc.returncode:
                raise ValueError(proc.stderr or proc.stdout)
        measurements = {"strict_fired": count, "strict_total": 40, "body_sha256": sha256(reply).hexdigest(),
                        "strict_stdout_sha256": sha256(strict.stdout.encode()).hexdigest(), "input_sha256": bindings}
        ark("--action", "register-artifact", "--artifact-id", "measurement", "--artifact-kind", "computation_artifact",
            "--locator", locator, "--payload-json", json.dumps({"expression": "strict score over the supplied text",
                "result": f"{count}/40", "verified": True, "backend": "40-8-reply-strict",
                "inputs": {"measurement": json.dumps(measurements, sort_keys=True)}}))
        for slug, obs in sorted(rows.items()):
            hits = [p for p, found in obs["patterns_found"].items() if found]
            if bool(hits) != obs["fired"] or any(p.casefold() not in text for p in hits):
                raise ValueError(f"unbound text observation for {slug}")
            detail = obs["evidence"] if hits else "None of the configured phrases occurred in the supplied reply."
            claim = f"[{family_of(slug)}] {SLUG_NAME[slug]}: {detail}"
            payload = {"schema_version": "1.0", "query": f"Which phrases for {slug} occur in the supplied reply?",
                       "identifiers": dict.fromkeys(("doi", "arxiv_id", "openalex_id", "pmid")),
                       "sources": [{"source": "reply text", "queried_at": now, "status": "ok", "coverage": "phrase scan"}],
                       "claims": [{"claim": claim, "evidence_type": "full_text", "source": "reply text",
                                   "locator": locator, "support_status": "supported"}], "generated_at": now}
            ark("--action", "register-artifact", "--artifact-id", "ev-" + slug, "--artifact-kind", "evidence_receipt",
                "--locator", locator, "--payload-json", json.dumps(payload))
            ark("--action", "add-claim", "--claim-id", slug, "--claim-type", "fact", "--locator", locator,
                "--stance", "supports" if hits else "qualifies", "--text", claim, "--artifact-id", "ev-" + slug)
        ark("--action", "record-decision", "--decision-id", "measurement-recorded", "--status", "active",
            "--verdict", "positive", "--title", f"Recorded a strict measurement of {count}/40 on the supplied reply",
            "--rationale", "Recording succeeded. Text observations are scoped to the supplied reply.",
            "--artifact-id", "measurement")
        graph, decisions = work / (prefix + "-ceg.json"), work / (prefix + "-decisions.json")
        ark("--action", "export-ceg", "--output", str(graph))
        ark("--action", "export-decisions", "--output", str(decisions))
        g = json.loads(graph.read_bytes())
        semantics = validate_ceg_semantics(g)
        errors = list(validate_schema(g, "claim-evidence-graph.schema.json")) + semantics["semantic_errors"]
        errors += validate_decision_ledger_semantics(json.loads(decisions.read_bytes()))
        if errors or semantics["dangling_edges"]:
            raise ValueError(f"invalid final exports: {errors}")
        out.mkdir(parents=True, exist_ok=True)
        for path in (graph, decisions):
            (out / path.name).write_bytes(path.read_bytes())
            measurements[path.name] = sha256(path.read_bytes()).hexdigest()
        (out / (prefix + "-measurement.json")).write_text(json.dumps(measurements, indent=2) + "\n")
        print(f"Measured {count}/40 on the supplied reply. Validated the final graph and decisions.")
    return 0
