"""Replay an activity-only poll. The final check must still precede the post."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

root, case, mode = sys.argv[1:]
sys.path.insert(0, str(Path(root) / 'bot'))
import backlog_watch as watch
import batch_prep as batch

item = dict(number=1, title='Example', labels=[], state='open', created_at='today',
            updated_at='today', html_url='example', comments=0, last_comment_id=None)
with patch.object(batch, 'gh_json', return_value=item), patch.object(batch, '_comments_all', return_value=[]) as comments:
    assert batch.fetch_issue(1)['title'] == item['title']

with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
    folder = Path(temp)
    state = folder / 'state.json'
    state.write_text(json.dumps(dict(issue_number=2, items={'1': item}, seen_event_ids=[])))
    event = dict(id='5', type='IssuesEvent', payload=dict(issue=item, action='edited'))
    calls = []
    watch.ROOT = folder
    watch.REPORTS_DIR = folder / 'reports'
    watch.TRACKED, watch.SEARCHES = [1], []
    watch.conditional_events = lambda *args: (200, 'etag', [event])
    watch.snapshot_issue = lambda n: item.copy()
    watch._newest_bot_post = lambda n: calls.append('read') or ''
    watch.comment_issue = lambda n, body: calls.append('post')
    with patch.object(watch.subprocess, 'run', side_effect=AssertionError('unexpected external call')):
        assert watch.main(['--state', str(state), '--out', str(folder / 'out')]) == 0
    assert calls[-2:] == ['read', 'post'] and calls.count('post') == 1
passed = mode == 'allow' or (not comments.called and calls == ['read', 'read', 'post'])
print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
raise SystemExit(int(not passed))
