"""Validate the exact files delivered to readers using the pinned ARK validators."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from academic_research_kernel.state_db import (
    canonical_json, sha256_hex, validate_ceg_semantics, validate_decision_ledger_semantics, validate_schema,
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_pair(graph, decisions):
    data = json.loads(graph.read_bytes())
    errors = list(validate_schema(data, "claim-evidence-graph.schema.json"))
    facts = validate_ceg_semantics(data)
    errors.extend(facts["semantic_errors"])
    if facts["dangling_edges"]:
        errors.append("dangling evidence edges")
    ledger = json.loads(decisions.read_bytes())
    errors.extend(validate_decision_ledger_semantics(ledger))
    if errors:
        raise ValueError(f"{graph}: {'; '.join(map(str, errors))}")
    return {"graph_sha256": digest(graph), "decisions_sha256": digest(decisions)}


def pairs(root):
    graphs = {p.relative_to(root).as_posix().removesuffix("-ceg.json"): p for p in root.rglob("*-ceg.json")}
    ledgers = {p.relative_to(root).as_posix().removesuffix("-decisions.json"): p for p in root.rglob("*-decisions.json")}
    if not graphs or graphs.keys() != ledgers.keys():
        raise ValueError("empty export set or missing CEG/decision partner")
    return [(graphs[k], ledgers[k]) for k in sorted(graphs)]


def reissue(graph, decisions, output, source_commit, inventory):
    """Create a new archival edition. Only known, pinned historical bytes may be reissued."""
    for path in (graph, decisions):
        data = path.read_bytes()
        blob = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
        if inventory.get(path.name) != blob:
            raise ValueError(f"source blob mismatch for {path.name}")
    doc = json.loads(graph.read_bytes())
    errors = validate_ceg_semantics(doc)["semantic_errors"]
    if any(not error.startswith("graph_digest mismatch") for error in errors):
        raise ValueError(f"unrelated source errors in {graph}")
    for anchor in doc["evidence_anchors"]:
        loc = anchor.get("locator", "")
        if loc.startswith(("/", "<workspace>/")):
            parts = loc.rsplit("/the-elephant/", 1)
            anchor["locator"] = (f"git:{source_commit}:{parts[1]}" if len(parts) == 2
                                 else "urn:sha256:" + hashlib.sha256(loc.encode()).hexdigest())
    core = {k: doc[k] for k in ("protocol", "claims", "evidence_anchors", "support_edges", "claim_relations", "uncertainties")}
    doc["graph_digest"] = sha256_hex(canonical_json(core))
    doc["graph_id"] = "ceg-" + doc["graph_digest"][:16]
    output.mkdir(parents=True, exist_ok=True)
    g, d = output / graph.name, output / decisions.name
    g.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    d.write_bytes(decisions.read_bytes())
    return dict(validate_pair(g, d), original_graph_sha256=digest(graph),
                original_decisions_sha256=digest(decisions), original_graph_digest_mismatch=bool(errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    files = pairs(args.directory)
    for pair in files:
        validate_pair(*pair)
    print(f"validated final bytes for {len(files)} CEG/decision pairs")
