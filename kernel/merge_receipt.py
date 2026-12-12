"""Create and independently replay receipts for fixes on the actual PR merge tree."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

STAGES = {"base": (False, "regression"), "merged": (True, "regression"),
          "allowed": (True, "allow"), "withdrawn": (False, "regression")}


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], stderr=subprocess.PIPE)


def object_id(raw):
    return raw.decode().strip()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def exact_commit(repo, oid):
    if not re.fullmatch("[0-9a-f]{40}", oid) or object_id(git(repo, "rev-parse", oid + "^{commit}")) != oid:
        raise ValueError("expected a full commit ID")


def binding(repo, base, head, merge):
    for oid in (base, head, merge):
        exact_commit(repo, oid)
    parents = object_id(git(repo, "show", "-s", "--format=%P", merge)).split()
    tree = object_id(git(repo, "rev-parse", merge + "^{tree}"))
    if parents != [base, head] or object_id(git(repo, "merge-tree", "--write-tree", base, head)) != tree:
        raise ValueError("merge commit parents or computed integration tree differ")
    return tree


@contextmanager
def checkout(repo, revision, path):
    git(repo, "worktree", "add", "--quiet", "--detach", str(path), revision)
    try:
        yield path
    finally:
        git(repo, "worktree", "remove", "--force", str(path))


def inventory(repo, rev):
    paths = set(git(repo, "ls-tree", "-r", "--name-only", rev, "--", "checks", "kernel").decode().splitlines())
    parent = "checks" if "checks/cases.json" in paths else "kernel"
    path = parent + "/cases.json"
    items = json.loads(git(repo, "show", f"{rev}:{path}")) if path in paths else {}
    entries = {key: (spec, parent + "/probes.py") for key, spec in items.items()}
    for name in sorted(p for p in paths if p.startswith("checks/cases/") and p.endswith(".json")):
        case = Path(name).stem
        if case in entries or not re.fullmatch("[a-z0-9-]+", case):
            raise ValueError("invalid or duplicate case")
        probe = name[:-5] + ".py"
        if probe not in paths:
            raise ValueError("case has no probe")
        entries[case] = json.loads(git(repo, "show", f"{rev}:{name}")), probe
    return entries


def documentation_only(repo, base, head, paths):
    """Allow only the changed Markdown blobs and their exact old/new checksum rows."""
    docs = {p for p in paths if p.endswith('.md')}
    for path in paths - docs - {'kernel/receipts.json'}:
        if not docs or not re.fullmatch(r'checks/pins/[^/]+\.sha256', path):
            return False
        def rows(rev):
            if not git(repo, 'ls-tree', rev, '--', path):
                return set()
            return set(git(repo, 'show', f'{rev}:{path}').decode().splitlines())
        before, after = rows(base), rows(head)
        if before == after:
            return False
        for rev, delta in ((base, before - after), (head, after - before)):
            for line in delta:
                digest, _, name = line.partition('  ')
                if name not in docs or digest != sha(git(repo, 'show', f'{rev}:{name}')):
                    return False
    return True


def lookup_cases(repo, base, head):
    current = inventory(repo, head)
    previous = inventory(repo, base)
    paths = set(git(repo, 'diff', '--no-renames', '--name-only', '-z', base, head).decode().split('\0')[:-1])
    changed = {k: spec for k, (spec, probe) in current.items()
               if k not in previous or previous[k][0] != spec or
               (probe.startswith('checks/cases/') and probe in paths)}
    if not changed:
        if not documentation_only(repo, base, head, paths):
            raise ValueError("code changes need a new or revised case; a previous fix is not evidence for this change")
    return changed


def selected(repo, base, head, merge):
    cases = lookup_cases(repo, base, merge)
    entries = inventory(repo, head)
    merged = inventory(repo, merge)
    probes = {}
    for key in cases:
        if entries.get(key) != merged[key]:
            raise ValueError("merged case differs from candidate")
        path = entries[key][1]
        probes[key] = git(repo, "show", f"{head}:{path}")
        if probes[key] != git(repo, "show", f"{merge}:{path}"):
            raise ValueError("merged probe differs from the candidate")
    if not git(repo, "ls-tree", "--name-only", head, "checks/cases.json") and not any(
            entries[k][1].startswith("checks/") for k in cases):
        return cases, probes, sha(git(repo, "show", f"{head}:kernel/probes.py"))
    digest = sha(json.dumps({key: sha(data) for key, data in probes.items()}, sort_keys=True).encode())
    return cases, probes, digest


def capture(repo, base, head, merge, out):
    tree = binding(repo, base, head, merge)
    cases, probes, digest = selected(repo, base, head, merge)
    out.mkdir(parents=True, exist_ok=True)
    evidence = {"schema": 1, "base": base, "candidate": head, "merge": merge, "merge_tree": tree,
                "probe_sha256": digest, "cases": {}}
    (out / "merge.commit").write_bytes(git(repo, "cat-file", "commit", merge))
    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp)
        probe = tmp / "probe.py"
        with checkout(repo, base, tmp / "base") as before, checkout(repo, merge, tmp / "merge") as after:
            for case, spec in cases.items():
                if not re.fullmatch(r"[a-z0-9-]+", case):
                    raise ValueError("invalid case name")
                path = spec["source"]
                payload = git(repo, "show", f"{merge}:{path}")
                evidence["cases"][case] = dict(spec, source_sha256=sha(payload), stages={})
            for stage, (expect, mode) in STAGES.items():
                target = before if stage == "base" else after
                if stage == "withdrawn":
                    git(after, "revert", "--no-commit", "-m", "1", merge)
                    if object_id(git(after, "write-tree")) != object_id(git(repo, "rev-parse", base + "^{tree}")):
                        raise ValueError("withdrawing the candidate did not restore the base tree")
                for case, data in evidence["cases"].items():
                    probe.write_bytes(probes[case])
                    result = subprocess.run([sys.executable, "-I", str(probe), str(target), case, mode],
                                            capture_output=True, timeout=90)
                    # A missing module, collection error or unrelated process failure is not a red control.
                    observation = json.loads(result.stdout)
                    if (observation != {"case": case, "mode": mode, "passed": expect}
                            or result.returncode != int(not expect) or result.stderr):
                        raise ValueError(f"{case}/{stage}: invalid observation, rc={result.returncode}")
                    log = out / f"{case}-{stage}.json"
                    log.write_bytes(result.stdout)
                    data["stages"][stage] = {"file": log.name, "sha256": sha(result.stdout), "exit": result.returncode}
    (out / "receipt.json").write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n")
    return evidence


def verify(repo, folder, replay=True):
    doc = json.loads((folder / "receipt.json").read_bytes())
    raw_merge = (folder / "merge.commit").read_bytes()
    merge_oid = subprocess.check_output(["git", "-C", str(repo), "hash-object", "-t", "commit", "-w", "--stdin"], input=raw_merge)
    if object_id(merge_oid) != doc["merge"] or binding(repo, doc["base"], doc["candidate"], doc["merge"]) != doc["merge_tree"]:
        raise ValueError("incorrect merge receipt binding")
    cases, _, digest = selected(repo, doc["base"], doc["candidate"], doc["merge"])
    if digest != doc["probe_sha256"]:
        raise ValueError("probe binding mismatch")
    if set(cases) != set(doc["cases"]):
        raise ValueError("case inventory mismatch")
    for case, row in doc["cases"].items():
        spec = cases[case]
        if any(row.get(k) != v for k, v in spec.items()) or set(row["stages"]) != set(STAGES):
            raise ValueError("case identity or stages mismatch")
        if sha(git(repo, "show", f"{doc['merge']}:{spec['source']}")) != row["source_sha256"]:
            raise ValueError("implementation binding mismatch")
        for stage, (expected, mode) in STAGES.items():
            signal = row["stages"][stage]
            path = folder / f"{case}-{stage}.json"
            raw = path.read_bytes()
            if (signal != {"file": path.name, "exit": int(not expected), "sha256": sha(raw)}
                    or json.loads(raw) != {"case": case, "mode": mode, "passed": expected}):
                raise ValueError("invalid observation")
    if replay:
        with tempfile.TemporaryDirectory() as temp:
            replayed = capture(repo, doc["base"], doc["candidate"], doc["merge"], Path(temp))
            if replayed != doc:
                raise ValueError("replay differed from deposited evidence")
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=".", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--verify", action="store_true")
    for arg in ("base", "candidate", "merge"):
        parser.add_argument("--" + arg)
    a = parser.parse_args()
    if a.verify:
        verify(a.repo.resolve(), a.out.resolve())
    else:
        capture(a.repo.resolve(), a.base, a.candidate, a.merge, a.out.resolve())
