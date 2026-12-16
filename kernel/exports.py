"""Check a ledger worktree or rebuild an immutable edition with --build-edition."""
import argparse
from io import BytesIO
import json
from pathlib import Path
import subprocess
import tempfile

if __package__:
    from . import ark
else:
    import ark

SOURCE = 'b34eed2717e17fbf51e87968af1ac65c4b917c0e'
EDITION = Path('archive/ark-3.1.0-edition-1')
PIN = Path(f'{EDITION}.sha256.txt')
EDITION_HASH = '2d7ca4fe72d88148de7e584a41ea1c064993fd51ad683e2f7ae58bfd12491e4e'
CORE = ('protocol', 'claims', 'evidence_anchors', 'support_edges', 'claim_relations', 'uncertainties')


def corrected(raw):
    """Only repair observed anchor paths; prove the known redaction explains the digest."""
    db = ark.ark_api()
    doc = json.loads(raw)
    errors = ark.graph_errors(doc)
    if errors:
        if (len(errors) != 1 or not errors[0].startswith('graph_digest mismatch') or
                ark.graph_errors(json.loads(raw.replace(b'<workspace>/', b'/root/workspace/')))):
            raise ValueError(f'unexplained source failure: {errors}')
    changes = []
    for anchor in doc['evidence_anchors']:
        loc = anchor.get('locator', '')
        if not ark.local_locator(loc):
            continue
        roots = ('<workspace>/repos/the-elephant/', '/home/runner/work/the-elephant/the-elephant/')
        prefix = next((p for p in roots if loc.startswith(p)), None)
        if prefix:
            new = loc.removeprefix(prefix)
        elif loc == '/tmp/bw-card-out/latest.json':
            # Hash of the old locator string, NOT a hash of missing file contents.
            new = 'urn:elephant:locator-sha256:' + ark.sha(loc.encode())
        else:
            raise ValueError(f'unrecognized historical locator {loc!r}')
        changes.append({'anchor': anchor['id'], 'old_sha256': ark.sha(loc.encode()), 'new': new})
        anchor['locator'] = new
    if changes:
        doc['graph_digest'] = db.sha256_hex(db.canonical_json({k: doc[k] for k in CORE}))
        doc['graph_id'] = 'ceg-' + doc['graph_digest'][:16]
    result = (json.dumps(doc, indent=2, ensure_ascii=False) + '\n').encode() if changes else raw
    return result, errors, changes


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args])


def expected_pin():
    return f'{EDITION_HASH}  {EDITION.name}/supersessions.json\n'.encode()


def locate(root, revision):
    """Bind to the edition published on the target, including squash histories."""
    path = PIN.as_posix()
    tip = git(root, 'rev-parse', '--verify', '--end-of-options', revision + '^{commit}').decode().strip()
    def matches(commit):
        return git(root, 'ls-tree', commit, '--', path) and git(root, 'show', commit + ':' + path) == expected_pin()

    if matches(tip):
        changes = git(root, 'log', '--first-parent', '--reverse', '--format=%H', tip, '--', path)
        for commit in changes.decode().splitlines():
            if matches(commit):
                return commit
    raise ValueError('no matching edition on ledger branch')


def source_tree(root, commit):
    tree = {}
    for entry in git(root, 'ls-tree', '-rz', commit).split(b'\0'):
        if entry:
            meta, path = entry.split(b'\t', 1)
            tree[path.decode()] = meta.split()[-1].decode()
    return tree


def pair_blobs(root, tree, entries):
    """Read the ordered pairs in one process, checking each binary frame."""
    paths = [key + suffix for key in entries for suffix in (ark.GRAPH, ark.DECISIONS)]
    request = ''.join(tree[p] + '\n' for p in paths).encode('ascii')
    stream = BytesIO(subprocess.check_output(['git', '-C', str(root), 'cat-file', '--batch'], input=request))
    result = {}
    for path in paths:
        header = stream.readline().split()
        if len(header) != 3 or header[:2] != [tree[path].encode('ascii'), b'blob'] or not header[2].isdigit():
            raise ValueError(f'unexpected historical blob: {path}')
        size = int(header[2])
        data = stream.read(size)
        if len(data) != size or stream.read(1) != b'\n':
            raise ValueError(f'truncated historical blob: {path}')
        result[path] = data
    if stream.read(1):
        raise ValueError('extra historical blob data')
    return result


def audit_originals(root, commit):
    tree = source_tree(root, commit)
    count = failures = 0
    entries = ark.pairs(tree)
    blobs = pair_blobs(root, tree, entries)
    for key in entries:
        raw, ledger = blobs[key + ark.GRAPH], blobs[key + ark.DECISIONS]
        errors = ark.graph_errors(json.loads(raw)) + list(ark.ark_api().validate_decision_ledger_semantics(json.loads(ledger)))
        if errors:
            print(key, *errors, sep=': ')
        failures += bool(errors)
        count += 1
    print(f'{commit}: {count} original pairs, {failures} failed')
    return int(bool(failures))


def source_edition(root, build):
    """Reconstruct from Git, committing only the checksum of the original map."""
    tree = source_tree(root, SOURCE)
    records, files = [], {}
    entries = ark.pairs(tree)
    blobs = pair_blobs(root, tree, entries)
    for key in entries:
        g, d = key + ark.GRAPH, key + ark.DECISIONS
        raw, ledger = blobs[g], blobs[d]
        if any((root / p).read_bytes() != data for p, data in ((g, raw), (d, ledger))):
            raise ValueError(f'historical observation changed: {key}')
        fixed, errors, changes = corrected(raw)
        for change in changes:
            locator = change['new']
            if not locator.startswith('urn:') and locator not in tree:
                raise ValueError(f'unresolved historical locator: {locator}')
        bindings = ark.validate_bytes(fixed, ledger)
        files[g], files[d] = fixed, ledger
        records.append(dict(prefix=key, source_graph_blob=tree[g], source_decisions_blob=tree[d],
                            source_graph_sha256=ark.sha(raw), source_decisions_sha256=ark.sha(ledger),
                            source_graph_errors=errors, anchor_changes=changes, **bindings))
    manifest = {'source_commit': SOURCE, 'ark_version': '3.1.0', 'pairs': records}
    raw = (json.dumps(manifest, indent=2, ensure_ascii=False) + '\n').encode()
    files['supersessions.json'] = raw
    edition = root / EDITION
    pin = root / PIN
    expected = f'{ark.sha(raw)}  {edition.name}/supersessions.json\n'.encode()
    # Earlier ledgers tracked the entire edition instead of its checksum.
    if pin.exists():
        if pin.read_bytes() != expected or ark.sha(raw) != EDITION_HASH:
            raise ValueError('edition checksum mismatch')
    elif build or not git(root, 'ls-tree', 'HEAD', '--', (EDITION / 'supersessions.json').as_posix()):
        raise ValueError('missing edition checksum')

    def verify(folder):
        if ark.pairs(file_names(folder)) != entries or any((folder / f).read_bytes() != b for f, b in files.items()):
            raise ValueError('edition does not reproduce')

    if build:
        if edition.exists():
            raise ValueError('refusing to replace existing edition')
        with tempfile.TemporaryDirectory(dir=edition.parent) as tmp:
            stage = Path(tmp) / 'edition'
            for name, data in files.items():
                path = stage / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            verify(stage)
            stage.rename(edition)
    elif edition.exists() or not pin.exists():
        verify(edition)
    return entries, sum(bool(row['source_graph_errors']) for row in records)


def file_names(root):
    return [p.relative_to(root).as_posix() for suffix in (ark.GRAPH, ark.DECISIONS) for p in root.rglob('*' + suffix)]


def verify_ledger(root, build=False):
    originals = []
    if build or any((root / p).exists() for p in ('.git', EDITION, PIN)):
        originals, bad = source_edition(root, build)
        print(f'originals: {len(originals)} pairs, {bad} graph digest mismatches; all decision ledgers valid')
    verified = set(originals) | {(EDITION / key).as_posix() for key in originals}
    active = sorted(set(ark.pairs(file_names(root))) - verified)
    for key in active:
        ark.validate_pair(root / (key + ark.GRAPH), root / (key + ark.DECISIONS))
    print(f'validated final bytes for {len(originals) + len(active)} CEG/decision pairs')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--build-edition', action='store_true')
    mode.add_argument('--audit-originals', metavar='COMMIT', help='audit original Git blobs; nonzero if any fail')
    mode.add_argument('--locate', metavar='REF', help='resolve the pinned edition on a ledger branch')
    args = parser.parse_args()
    root = args.directory.resolve(strict=True)
    if args.locate:
        print(locate(root, args.locate))
        return
    if args.audit_originals:
        return audit_originals(root, args.audit_originals)
    verify_ledger(root, args.build_edition)


if __name__ == '__main__':
    raise SystemExit(main())
