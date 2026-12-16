"""Create and independently replay receipts for fixes on the actual PR merge tree."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile

TRANSITION = runpy.run_path(str(Path(__file__).with_name('transition.py')))
POLICY = TRANSITION['POLICY']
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


def inventory_move(repo, base, merged, paths):
    moved = set()
    for name in ('cases.json', 'probes.py'):
        old, new = 'kernel/' + name, 'checks/' + name
        if not {old, new} <= paths:
            return set()
        def entry(rev, path):
            return git(repo, 'ls-tree', rev, '--', path).partition(b'\t')[0]
        before = entry(base, old)
        if (not before.startswith(b'100644 blob ') or before != entry(merged, new)
                or entry(base, new) or entry(merged, old)):
            return set()
        moved.update((old, new))
    return moved


def check_pin_delta(repo, base, merged, sheet, accounted):
    def rows(rev):
        if not git(repo, 'ls-tree', rev, '--', sheet):
            return set()
        lines = git(repo, 'show', f'{rev}:{sheet}').decode().splitlines()
        if len(lines) != len(set(lines)):
            raise ValueError(f'duplicate pin in {sheet}')
        return set(lines)
    before, after = rows(base), rows(merged)
    for path in {r.partition('  ')[2] for r in before} - {r.partition('  ')[2] for r in after}:
        if git(repo, 'ls-tree', merged, '--', path):
            raise ValueError(f'{sheet}: removed pin for retained path {path}')
    for rev, delta in ((base, before - after), (merged, after - before)):
        for line in delta:
            digest, _, name = line.partition('  ')
            if name not in accounted or digest != sha(git(repo, 'show', f'{rev}:{name}')):
                raise ValueError(f'{sheet}: new or revised case or matching pin required for {name!r}')
    if before == after:
        raise ValueError(f'{sheet}: no corresponding content change')


def transition(repo, base, merged):
    tree = object_id(git(repo, 'rev-parse', base + '^{tree}'))
    source = TRANSITION
    if tree not in source['LEGACY']:
        return None
    checkpoint = source['DEVELOPMENT']
    if object_id(git(repo, 'merge-base', checkpoint, merged)) != checkpoint:
        raise ValueError('migration requires the reviewed development ancestor')
    return source


def classify(repo, base, merged):
    migration = transition(repo, base, merged)
    if migration:
        # No subsequent edit inherits a path exception from the initial import.
        classify(repo, migration['DEVELOPMENT'], merged)
        migration['audit'](git, repo, base, merged)
    current = inventory(repo, merged)
    previous = inventory(repo, base)
    paths = set(git(repo, 'diff', '--no-renames', '--name-only', '-z', base, merged).decode().split('\0')[:-1])
    moved = inventory_move(repo, base, merged, paths)
    accounted = set(moved)
    if migration:
        for group in migration['GROUPS'].values():
            accounted.update(group)
        if 'verify-summary' not in current:
            raise ValueError('migration must demonstrate the adopted instrument policy')
    accounted.update(p for p in paths if p.endswith('.md'))
    # Tracked pytest modules are exercised on all native runners. A new test
    # never exempts its corresponding implementation from a four-stage probe.
    tests = {p for p in paths if Path(p).match('test_*.py') and
             git(repo, 'ls-tree', merged, '--', p)}
    accounted.update(tests)
    if previous.keys() - current.keys():
        raise ValueError(f'case removed: {sorted(previous.keys() - current.keys())}')
    cases = {}
    for key, (spec, probe) in current.items():
        if (key not in previous or previous[key][0] != spec or
                (probe in paths and probe not in moved)):
            cases[key] = spec
            manifest = (probe[:-3] + '.json' if probe.startswith('checks/cases/')
                        else probe.replace('/probes.py', '/cases.json'))
            if 'also' in spec and (not isinstance(spec['also'], list) or not spec['also']):
                raise ValueError(f'invalid related sources in {key}')
            sources = [spec['source'], *spec.get('also', [])]
            if len(set(sources)) != len(sources):
                raise ValueError(f'duplicate source in {key}')
            for path in sources:
                if not git(repo, 'ls-tree', merged, '--', path):
                    raise ValueError(f'missing source for {key}: {path}')
            accounted.update(paths & {manifest, probe, *sources})
    sheets = {p for p in paths if re.fullmatch(r'checks/pins/[^/]+\.sha256', p)}
    uncovered = paths - accounted - sheets
    if uncovered:
        raise ValueError(f'code changes need a new or revised case; uncovered paths: {sorted(uncovered)}')
    for sheet in ([] if migration else sorted(sheets)):
        check_pin_delta(repo, base, merged, sheet, accounted)
    kind = 'regression' if cases else 'inventory-move' if moved else 'test-only' if tests else 'documentation' if paths else 'empty-diff'
    return cases, "inventory-transition" if migration else kind


def lookup_cases(repo, base, head):
    return classify(repo, base, head)[0]


def selected(repo, base, head, merge):
    cases, kind = classify(repo, base, merge)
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
        return cases, kind, probes, sha(git(repo, "show", f"{head}:kernel/probes.py"))
    digest = sha(json.dumps({key: sha(data) for key, data in probes.items()}, sort_keys=True).encode())
    return cases, kind, probes, digest


def protocol(repo, base, key, spec, kind, merged=None):
    # A missing implementation has no historical regression result. Only
    # declared introductions get two controls, both on the integrated tree.
    path = spec['source']
    if (POLICY['introduction'].get(key) == [path, *spec.get('also', [])]
            and not git(repo, 'ls-tree', base, '--', path)):
        return 'introduction', {'merged': (True, 'deny'), 'allowed': (True, 'allow')}
    if kind == 'inventory-transition' and POLICY['observe'].get(key) == spec:
        return 'policy-observation', dict(STAGES, merged=(False, 'regression'))
    if merged and POLICY['preserve'].get(key) == spec and kind != 'inventory-transition':
        # Only the reviewed probe port qualifies. Other independent commits
        # may have changed the root tree, but not these inputs or this port.
        paths = ('.github/workflows/backlog-watch.yml', 'checks/cases/batch-retry.py',
                 'checks/cases/verify-summary.py')
        checkpoint = TRANSITION['DEVELOPMENT']
        if (object_id(git(repo, 'merge-base', checkpoint, base)) == checkpoint
                and git(repo, 'ls-tree', base, '--', *paths) == git(repo, 'ls-tree', checkpoint, '--', *paths)
                and sha(git(repo, 'ls-tree', merged, '--', *paths)) == 'b04ab9414013304f8bec9c16abdd0388101b0786fb5832904f3fcb40b97e580d'):
            return 'preservation', dict(STAGES, base=(True, 'regression'), withdrawn=(True, 'regression'))
    return 'regression', STAGES


def capture(repo, base, head, merge, out):
    (out / 'receipt.json').unlink(missing_ok=True)
    tree = binding(repo, base, head, merge)
    cases, kind, probes, digest = selected(repo, base, head, merge)
    out.mkdir(parents=True, exist_ok=True)
    evidence = {"schema": 2, "base": base, "candidate": head, "merge": merge, "merge_tree": tree,
                "classification": kind, "probe_sha256": digest, "cases": {}}
    if kind == 'inventory-transition':
        context = transition(repo, base, head)
        evidence['transition'] = context['audit'](git, repo, base, merge)
    (out / "merge.commit").write_bytes(git(repo, "cat-file", "commit", merge))
    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp)
        probe = tmp / "probe.py"
        with checkout(repo, base, tmp / "base") as before, checkout(repo, merge, tmp / "merge") as after:
            plans = {}
            for case, spec in cases.items():
                if not re.fullmatch(r"[a-z0-9-]+", case):
                    raise ValueError("invalid case name")
                path = spec["source"]
                payload = git(repo, "show", f"{merge}:{path}")
                related = {p:sha(git(repo, 'show', f'{merge}:{p}')) for p in spec.get('also', [])}
                name, plans[case] = protocol(repo, base, case, spec, kind, merge)
                evidence["cases"][case] = dict(spec, protocol=name, source_sha256=sha(payload), related=related, stages={})
            for stage in STAGES:
                target = before if stage == "base" else after
                if stage == "withdrawn":
                    git(after, "revert", "--no-commit", "-m", "1", merge)
                    if object_id(git(after, "write-tree")) != object_id(git(repo, "rev-parse", base + "^{tree}")):
                        raise ValueError("withdrawing the candidate did not restore the base tree")
                for case, data in evidence["cases"].items():
                    if stage not in plans[case]:
                        continue
                    expect, mode = plans[case][stage]
                    probe.write_bytes(probes[case])
                    result = subprocess.run([sys.executable, "-I", str(probe), str(target), case, mode],
                                            capture_output=True, timeout=90)
                    # A missing module, collection error or unrelated process failure is not a red control.
                    try:
                        observation = json.loads(result.stdout)
                    except ValueError as exc:
                        raise ValueError(f"{case}/{stage}: invalid observation, rc={result.returncode}") from exc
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
    if doc.get('schema') != 2:
        raise ValueError('expected schema 2; replay historical receipts with their original verifier')
    raw_merge = (folder / "merge.commit").read_bytes()
    merge_oid = subprocess.check_output(["git", "-C", str(repo), "hash-object", "-t", "commit", "-w", "--stdin"], input=raw_merge)
    if object_id(merge_oid) != doc["merge"] or binding(repo, doc["base"], doc["candidate"], doc["merge"]) != doc["merge_tree"]:
        raise ValueError("incorrect merge receipt binding")
    cases, kind, _, digest = selected(repo, doc["base"], doc["candidate"], doc["merge"])
    if kind != doc['classification']:
        raise ValueError('diff classification mismatch')
    if kind == 'inventory-transition':
        context = transition(repo, doc['base'], doc['candidate'])
        if doc.get('transition') != context['audit'](git, repo, doc['base'], doc['merge']):
            raise ValueError('transition evidence mismatch')
    if digest != doc["probe_sha256"]:
        raise ValueError("probe binding mismatch")
    if set(cases) != set(doc["cases"]):
        raise ValueError("case inventory mismatch")
    for case, row in doc["cases"].items():
        spec = cases[case]
        name, stages = protocol(repo, doc['base'], case, spec, kind, doc['merge'])
        if row.get('protocol') != name or any(row.get(k) != v for k, v in spec.items()) or set(row["stages"]) != set(stages):
            raise ValueError("case identity or stages mismatch")
        if sha(git(repo, "show", f"{doc['merge']}:{spec['source']}")) != row["source_sha256"]:
            raise ValueError("implementation binding mismatch")
        related = {p:sha(git(repo, 'show', f"{doc['merge']}:{p}")) for p in spec.get('also', [])}
        if row.get('related') != related:
            raise ValueError('related source binding mismatch')
        for stage, (expected, mode) in stages.items():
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
        result = verify(a.repo.resolve(), a.out.resolve())
    else:
        result = capture(a.repo.resolve(), a.base, a.candidate, a.merge, a.out.resolve())
    details = ', '.join(f"{k} ({v['protocol']})" for k,v in sorted(result['cases'].items())) or 'no regression cases'
    print(f"{result['classification']}: {details}")
