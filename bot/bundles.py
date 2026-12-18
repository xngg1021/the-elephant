"""Bot publication adapter: seal validated ARK pairs and bind their cards."""
import json
from pathlib import Path
import subprocess
import tempfile
from kernel.ark import DECISIONS, GRAPH, ark_version, bundle_name, pairs, validate_pair


def decision_claim_type(cli):
    """Match the writer to the byte validator before the first ledger action."""
    installed = ark_version()
    writer = subprocess.check_output([cli, '--version'], text=True, timeout=30).strip()
    if writer != installed:
        raise ValueError(f'ARK CLI {writer!r} does not match installed academic-research-kernel {installed!r}')
    # 3.1 retained 'decision' in metadata but exported it as a generic claim.
    return 'decision' if installed == '3.1.0' else 'generic_claim'


def publish_pair(run, directory, prefix):
    """Rename a fully validated directory once. Never replace an earlier edition."""
    directory.mkdir(parents=True, exist_ok=True)
    # Keep staging outside the receipts tree copied by the ledger sync.
    with tempfile.TemporaryDirectory(dir=directory.parent, prefix='.ark-') as tmp:
        bundle = Path(tmp) / 'bundle'
        bundle.mkdir()
        graph, decisions = (bundle / (prefix + suffix) for suffix in (GRAPH, DECISIONS))
        run('--action', 'export-ceg', '--output', str(graph))
        run('--action', 'export-decisions', '--output', str(decisions))
        # DB checks bind references to registered artifacts; the independent
        # byte checks below catch failures introduced during export/transport.
        for action, suffix in (('validate-ceg', '-validation.json'),
                               ('validate-decisions', '-decisions-validation.json')):
            report = bundle / (prefix + suffix)
            raw_report = run('--action', action)
            report.write_bytes(raw_report.encode('utf-8'))
            if json.loads(raw_report).get('valid') is not True:
                raise ValueError(f'{action}: authoritative database failed validation')
        bindings = validate_pair(graph, decisions)
        name = bundle_name(prefix, bindings)
        target = directory / name
        try:
            if not target.exists():
                bundle.rename(target)
                return dict(bindings, directory=name)
        except OSError:
            if not target.is_dir():  # A concurrent publisher may have won the rename.
                raise
        if (target.is_symlink() or not target.is_dir() or
                {p.name for p in target.iterdir()} != {p.name for p in bundle.iterdir()} or
                any(not (target / p.name).is_file() or (target / p.name).is_symlink() or
                    (target / p.name).read_bytes() != p.read_bytes() for p in bundle.iterdir())):
            raise ValueError(f'existing bundle differs from validated export: {target}')
        return dict(bindings, directory=name)


def file_names(root):
    return [p.relative_to(root).as_posix() for suffix in (GRAPH, DECISIONS) for p in root.rglob('*' + suffix)]


def check_cards(receipts, bundles):
    prefixes = {directory.rsplit('-', 1)[0] for directory in bundles}
    for path in receipts.glob('*-card.json'):
        card = json.loads(path.read_bytes())
        kernel = card.get('kernel', {})
        prefix = path.name.removesuffix('-card.json')
        if prefix in ('latest', 'latest-batch'):
            prefix = 'digest-' + card.get('digest_sha256', '')[:12]
        if (prefix not in prefixes and
                not any(key in kernel for key in ('directory', 'graph_sha256', 'decisions_sha256'))):
            continue  # Historical flat cards predate bundle bindings.
        directory = kernel.get('directory')
        expected = bundles.get(directory)
        if (expected is None or directory != bundle_name(prefix, expected) or
                any(kernel.get(k) != v for k, v in expected.items())):
            raise ValueError(f'{path}: card binding does not match delivered bundle')


def verify_bundles(receipts):
    bundles = {}
    names = file_names(receipts)
    if names:
        for key in pairs(names):
            graph = receipts / (key + GRAPH)
            if graph.parent == receipts:
                continue  # Historical flat files are checked against their source by the edition audit.
            bindings = validate_pair(graph, receipts / (key + DECISIONS))
            if graph.parent.parent != receipts or graph.parent.name != bundle_name(Path(key).name, bindings):
                raise ValueError('bundle directory does not match delivered bytes')
            for suffix in ('-validation.json', '-decisions-validation.json'):
                report = receipts / (key + suffix)
                if report.is_symlink() or not report.is_file():
                    raise ValueError(f'missing validation report: {report}')
                verdict = json.loads(report.read_bytes())
                if not isinstance(verdict, dict) or verdict.get('valid') is not True:
                    raise ValueError(f'invalid validation report: {report}')
            expected = {Path(key).name + suffix for suffix in
                        (GRAPH, DECISIONS, '-validation.json', '-decisions-validation.json')}
            if {p.name for p in graph.parent.iterdir()} != expected:
                raise ValueError(f'unexpected bundle contents: {graph.parent}')
            bundles[graph.parent.name] = bindings
    check_cards(receipts, bundles)


if __name__ == '__main__':
    import sys
    verify_bundles(Path(sys.argv[1]).resolve(strict=True))
