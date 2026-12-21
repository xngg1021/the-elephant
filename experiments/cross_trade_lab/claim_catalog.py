"""Metadata-only audit of openai/math at 25d68c071b4859f800ddbe07a3d51f37830104d2."""
from hashlib import sha256
import re

README = "7296c50d7b653684200c25866b8d92c70468e0e1fa06aacbcdf13744139b2550"
CATALOGUE = "d0f68f3aecf285bce867038fcbd819b1b90434958c16ad3227885676ec50f35d"


def _percentage(ids, pairs):
    """A paper rate requires a complete, unique mapping for exactly these IDs."""
    labels = dict(pairs)
    if (not ids or len(set(ids)) != len(ids) or len(labels) != len(pairs)
            or set(labels) != set(ids) or set(labels.values()) - {"checked", "unchecked"}):
        return None
    return 100 * list(labels.values()).count("unchecked") / len(ids)


def _fields(readme, catalogue):
    # Exact bytes are mandatory. These selectors only handle this one YAML layout.
    for text, expected in ((readme, README), (catalogue, CATALOGUE)):
        if sha256(text.encode()).hexdigest() != expected:
            raise ValueError("wrong catalogue snapshot")
    manuscript, family = re.search(r"contains (\d+) manuscripts organized into (\d+) families", readme).groups()
    pct = re.search(r"~(\d+)% top-line results formalized", readme).group(1)
    source_block = catalogue.split("\nsources:\n")[1].split("\nrelated_formalizations:")[0]
    result_block = catalogue.split("\n  main_results:\n")[1].split("\nautomation:")[0]
    sources = re.findall(r"^    id: (.+)$", source_block, re.M)
    rows = re.findall(r"^    - comparator_config: (.+)\n      declaration: (.+)\n      file: (.+)$",
                      result_block, re.M)
    review = re.search(r"^review:\n  status: (.+)$", catalogue, re.M).group(1)
    if (not sources or not rows or len(set(sources)) != len(sources)
            or len({d for _, d, _ in rows}) != len(rows)
            or re.search(r"^\s+(review|status|source|source_id):", source_block + result_block, re.M)):
        raise ValueError("unexpected identifiers or explicit item labels")
    return int(manuscript), int(family), int(pct), sources, rows, review


def run(readme: str, catalogue: str) -> dict:
    manuscripts, families, pct, sources, rows, review = _fields(readme, catalogue)
    # No item-level review labels exist. A project status cannot fill missing rows.
    controls = {
        "unlabelled": _percentage(["a", "b"], []),
        "partial": _percentage(["a", "b"], [("a", "unchecked")]),
        "duplicate": _percentage(["a", "b"], [("a", "unchecked"), ("a", "checked")]),
        "synthetic_complete": _percentage(list(range(25)), [
            (i, "unchecked" if i < 6 else "checked") for i in range(25)]),
    }
    if list(controls.values()) != [None, None, None, 24]:
        raise ValueError("mapping control failure")
    return dict(manuscripts=manuscripts, families=families, headline_pct=pct,
                top_line_denominator=None, sources=len(sources), declarations=len(rows),
                configs=len({c for c, _, _ in rows}), files=len({f for _, _, f in rows}),
                mapping="not_explicit", review=review, paper_status_labels=0,
                unchecked_paper_pct=_percentage(sources, []), controls=controls)


def cross_check(readme: str, catalogue: str) -> dict:
    """Optional native-seat verification with the existing pinned PyYAML wheel."""
    import yaml

    *_, sources, rows, review = _fields(readme, catalogue)
    parsed = yaml.safe_load(catalogue)
    papers, entries = parsed["sources"], parsed["status"]["main_results"]
    if (any(set(item) != {"id", "authors", "type", "title"} for item in papers)
            or any(set(item) != {"comparator_config", "declaration", "file"} for item in entries)
            or parsed["review"] != {"status": review}
            or [s["id"] for s in papers] != sources
            or [(r["comparator_config"], r["declaration"], r["file"]) for r in entries] != rows):
        raise ValueError("independent YAML projection disagrees")
    return run(readme, catalogue)
