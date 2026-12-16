"""Exercise a committed artifact with no claim yet, without installing ARK in replay."""
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

root, case, mode = sys.argv[1:]
sys.path.insert(0, root)
from bot import record_digest as recorder

with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
    recorder.ROOT = repo = Path(temp).resolve()
    (repo / 'bot').mkdir()
    source = repo / 'digest.json'
    source.write_bytes(b'{}')
    actions = []

    def run(cmd, **kwargs):
        actions.append(cmd[cmd.index('--action') + 1])
        if actions[-1] == 'register-artifact' and not (repo / 'bot/ledger.db').exists():
            payload = json.loads(cmd[cmd.index('--payload-json') + 1])
            raw = json.dumps(payload, sort_keys=True, separators=(',', ':'))
            db = sqlite3.connect(repo / 'bot/ledger.db')
            db.executescript('''
                CREATE TABLE artifacts(artifact_id,kind,payload_json,payload_sha256);
                CREATE TABLE claims(claim_id,claim_text,claim_digest,status,metadata_json);
                CREATE TABLE claim_evidence(claim_id,artifact_id,stance,locator);
                CREATE TABLE decisions(decision_id,entry_kind,action,title,verdict,basis_decision_id,artifact_id,metadata_json);
                CREATE TABLE decision_events(decision_id,new_state,reason,superseded_by_id,verdict_override);
                CREATE TABLE decision_corrections(decision_id);
            ''')
            db.execute('INSERT INTO artifacts VALUES (?,?,?,?)',
                       (cmd[cmd.index('--artifact-id') + 1], 'computation_artifact', raw,
                        hashlib.sha256(raw.encode()).hexdigest()))
            db.commit()
            db.close()
        return SimpleNamespace(returncode=0, stdout='')

    sys.argv = ['record_digest.py', str(source), str(repo / 'receipts')]
    with patch.object(recorder.subprocess, 'run', run), patch.object(recorder, 'publish_pair', return_value={}):
        assert recorder.main() == 0
        assert actions == ['register-artifact', 'add-claim', 'record-decision']
        actions.clear()
        assert recorder.main() == 0
passed = mode == 'allow' or actions == ['add-claim', 'record-decision']
print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
raise SystemExit(int(not passed))
