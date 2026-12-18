"""Pure ARK byte checks. No knowledge of the watcher, its paths or the site."""
import hashlib
from importlib.metadata import version
import json
from pathlib import PureWindowsPath

GRAPH, DECISIONS = '-ceg.json', '-decisions.json'
CORE = ('protocol', 'claims', 'evidence_anchors', 'support_edges', 'claim_relations', 'uncertainties')


def ark_version():
    installed = version('academic-research-kernel')
    if installed not in ('3.1.0', '3.2.0'):
        raise ValueError(f'unsupported academic-research-kernel {installed!r}; expected 3.1.0 or 3.2.0')
    return installed


def ark_api():
    ark_version()
    from academic_research_kernel import state_db
    return state_db


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def graph_errors(doc):
    ark = ark_api()
    errors = list(ark.validate_schema(doc, 'claim-evidence-graph.schema.json'))
    if not errors:
        facts = ark.validate_ceg_semantics(doc)
        errors.extend(facts['semantic_errors'])
        if facts['dangling_edges']:
            errors.append('dangling evidence edges')
    return errors


def validate_bytes(graph, decisions):
    doc, ledger = json.loads(graph), json.loads(decisions)
    errors = graph_errors(doc) + list(ark_api().validate_decision_ledger_semantics(ledger))
    if errors:
        raise ValueError('; '.join(map(str, errors)))
    check_public(doc)
    check_public(ledger)
    return {'graph_sha256': sha(graph), 'decisions_sha256': sha(decisions),
            'decision_count': len(ledger['decisions']), 'event_count': len(ledger['state_events'])}


def validate_pair(graph, decisions):
    return validate_bytes(graph.read_bytes(), decisions.read_bytes())


def local_locator(loc):
    return loc.startswith(('/', '<workspace>/', '~/', '\\')) or bool(PureWindowsPath(loc).drive)


def check_public(doc):
    if isinstance(doc, dict):
        if isinstance(doc.get('locator'), str) and local_locator(doc['locator']):
            raise ValueError('machine-local locator in public export')
        for value in doc.values():
            check_public(value)
    elif isinstance(doc, list):
        for value in doc:
            check_public(value)


def bundle_name(prefix, bindings):
    return prefix + '-' + sha((bindings['graph_sha256'] + bindings['decisions_sha256']).encode())


def pairs(names):
    graphs = {s[:-len(GRAPH)] for s in names if s.endswith(GRAPH)}
    decisions = {s[:-len(DECISIONS)] for s in names if s.endswith(DECISIONS)}
    if not graphs or graphs != decisions:
        raise ValueError(f'empty export set or unpaired exports: {sorted(graphs ^ decisions)}')
    return sorted(graphs)
