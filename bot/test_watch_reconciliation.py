"""Offline reconciliation checks for legacy ledgers and conditional polls."""
import datetime as dt
import json
from types import SimpleNamespace

import pytest

from bot import backlog_watch as watch


def item(number, **changes):
    row = dict(number=number, state="open", labels=[], comments=0, title="example",
               last_comment_id=None, last_comment_user=None, last_comment_preview="",
               last_comment_at=None, updated_at="2026-01-01T00:00:00Z")
    return {**row, **changes}


@pytest.fixture
def poll(tmp_path, monkeypatch):
    clock = [dt.datetime(2026, 12, 15, 1, 7, tzinfo=dt.timezone.utc)]

    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0].astimezone(tz)

    state = tmp_path / "state.json"
    watch.save_state(state, dict(items={"1": item(1), "2": item(2)}, watch_numbers=[1],
                                 issue_number=123, etag='"original"', seen_event_ids=["100"],
                                 baseline_at="2026-01-01", last_event_poll_day="2026-12-15"))
    batch = tmp_path / "bot/batch-state.json"
    watch.write_json(batch, {"processed": {"9": {"status": "prepared"}}})
    args = ["--state", str(state), "--out", str(tmp_path)]
    fetched = []
    remote = {1: item(1), 2: item(2)}
    posts = []

    def fetch(number):
        fetched.append(number)
        return dict(remote[number])

    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    monkeypatch.setattr(watch.datetime, "datetime", Clock)
    monkeypatch.setattr(watch, "ROOT", tmp_path)
    monkeypatch.setattr(watch, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(watch, "TRACKED", [1])
    monkeypatch.setattr(watch, "SEARCHES", [])
    monkeypatch.setattr(watch, "conditional_events", lambda etag, *_: (304, etag, []))
    monkeypatch.setattr(watch, "snapshot_issue", fetch)
    monkeypatch.setattr(watch, "_newest_bot_post", lambda number: posts[-1] if posts else "")
    monkeypatch.setattr(watch, "comment_issue", lambda number, body: posts.append(body))
    monkeypatch.setattr(watch, "_run", lambda *_: pytest.fail("unexpected GitHub request"))
    return SimpleNamespace(state=state, batch=batch, clock=clock, remote=remote, fetched=fetched,
                           posts=posts, digest=tmp_path / "latest.json",
                           run=lambda *extra: watch.main([*args, *extra]))


def test_upgrade_304_restores_historical_items_once_without_importing_packets(poll):
    batch = poll.batch.read_bytes()
    poll.remote[2] = item(2, state="closed", comments=1, last_comment_id=12)
    assert poll.run() == 0
    saved = watch.load_state(poll.state)
    assert saved["items"]["2"] == poll.remote[2] and saved["watch_numbers"] == [1, 2]
    assert [c["type"] for c in json.loads(poll.digest.read_bytes())["changes"]] == ["state", "comments"]
    before = poll.state.read_bytes()
    assert poll.run() == 0
    assert poll.fetched == [1, 2] and len(poll.posts) == 1
    assert poll.state.read_bytes() == before and poll.batch.read_bytes() == batch


def test_daily_refresh_on_304_does_not_depend_on_event_token(poll):
    assert poll.run() == 0 and not poll.posts
    poll.remote[1] = item(1, comments=42, last_comment_id=73)
    poll.clock[0] += dt.timedelta(days=1)
    assert poll.run() == 0
    assert poll.fetched == [1, 2, 1, 2] and len(poll.posts) == 1
    assert watch.load_state(poll.state)["items"]["1"]["comments"] == 42


def test_failed_read_advances_neither_events_nor_sweep_and_recovers(poll, monkeypatch):
    before = poll.state.read_bytes()
    poll.remote[1] = item(1, state="closed")
    del poll.remote[2]
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    monkeypatch.setattr(watch, "conditional_events", lambda *_: (200, '"new"', [{"id": "101"}]))
    with pytest.raises(KeyError):
        poll.run()
    assert poll.state.read_bytes() == before and not poll.posts and not poll.digest.exists()
    with monkeypatch.context() as m:
        def fail(query, cursor):
            cursor.update(complete=False, page=2)
            raise RuntimeError("partial search")
        m.setattr(watch, "SEARCHES", ["is:open"])
        m.setattr(watch, "search_numbers", fail)
        poll.state.with_name("events.json").write_text("[]", encoding="utf-8")
        with pytest.raises(RuntimeError, match="partial search"):
            poll.run("--replay-events", str(poll.state.with_name("events.json")))
        assert poll.state.read_bytes() == before
    poll.remote[2] = item(2)
    assert poll.run() == 0
    saved = watch.load_state(poll.state)
    assert saved["etag"] == '"new"' and saved["seen_event_ids"] == ["100", "101"]
    assert len(poll.posts) == 1 and saved["items"]["1"]["state"] == "closed"


def test_lost_commit_reuses_published_snapshot_fingerprint(poll):
    original = poll.state.read_bytes()
    poll.remote[2] = item(2, state="closed")
    assert poll.run() == 0 and len(poll.posts) == 1
    poll.state.write_bytes(original)
    assert poll.run() == 0 and len(poll.posts) == 1
    assert watch.load_state(poll.state)["items"]["2"]["state"] == "closed"
    poll.state.write_bytes(original)
    poll.remote[1] = item(1, state="closed")
    assert poll.run() == 0 and len(poll.posts) == 2
    poll.state.write_bytes(original)
    assert poll.run() == 0 and len(poll.posts) == 2


def test_schedule_delay_warns_once_without_writing_on_idle_polls(poll, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    assert poll.run() == 0
    before = poll.state.read_bytes()
    poll.clock[0] += dt.timedelta(minutes=30)
    assert poll.run() == 0 and poll.state.read_bytes() == before
    poll.clock[0] += dt.timedelta(hours=12)
    runs = poll.state.with_name("actions.json")
    watch.write_json(runs, {"workflow_runs": [
        {"run_number": 3, "event": "schedule", "created_at": "2026-12-15T13:36:00Z"},
        {"run_number": 2, "event": "workflow_dispatch", "created_at": "2026-12-15T13:07:00Z"},
        {"run_number": 1, "event": "schedule", "created_at": "2026-12-15T01:36:00Z"},
    ]})
    assert poll.run("--runs", str(runs)) == 0 and poll.fetched == [1, 2, 1, 2]
    assert "::warning::[schedule] 43200.0s" in capsys.readouterr().out
    assert not poll.posts and not poll.digest.exists()
    before = poll.state.read_bytes()
    poll.clock[0] += dt.timedelta(minutes=30)
    assert poll.run("--runs", str(runs)) == 0 and "::warning::" not in capsys.readouterr().out
    assert poll.fetched == [1, 2, 1, 2] and poll.state.read_bytes() == before


def test_replay_cannot_certify_a_live_snapshot_or_reset_schedule(poll, monkeypatch):
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    replay = poll.state.with_name("replay.json")
    replay.write_text("[]", encoding="utf-8")
    before = poll.state.read_bytes()
    calls = []
    def events(*_):
        calls.append(1)
        return 200, '"new"', []
    monkeypatch.setattr(watch, "conditional_events", events)
    assert poll.run("--replay-events", str(replay)) == 0
    assert not calls and poll.state.read_bytes() == before
    saved = watch.load_state(poll.state)
    assert "last_snapshot_at" not in saved
    assert not poll.fetched
    event = {"id": "101", "type": "IssuesEvent", "payload": {"issue": {"number": 1}}}
    replay.write_text(json.dumps([event, event]), encoding="utf-8")
    poll.remote[1] = item(1, state="closed")
    assert poll.run("--replay-events", str(replay)) == 0
    changes = json.loads(poll.digest.read_bytes())["changes"]
    assert [row["type"] for row in changes] == ["state", "activity"]
    assert poll.digest.with_suffix(".md").is_file() and list(watch.REPORTS_DIR.glob("watch-*.md"))
    assert not calls and not poll.posts and poll.state.read_bytes() == before
    assert poll.run() == 0 and poll.fetched == [1, 1, 2]


def test_new_item_with_multiple_events_and_sweep_is_read_once(poll, monkeypatch):
    poll.remote[3] = item(3)
    monkeypatch.setattr(watch, "SEARCHES", ["is:open"])
    monkeypatch.setattr(watch, "search_numbers", lambda *_: [3])
    events = [{"id": str(n), "type": "IssuesEvent", "payload": {"issue": {"number": 3}}}
              for n in (102, 101, 102)]
    monkeypatch.setattr(watch, "conditional_events", lambda *_: (200, '"v"', events))
    assert poll.run() == 0 and poll.fetched == [1, 2, 3]
    changes = json.loads(poll.digest.read_bytes())["changes"]
    assert [c["type"] for c in changes] == ["new", "activity", "activity"]
    assert [c["event_id"] for c in changes[1:]] == ["101", "102"]
    assert poll.run() == 0 and len(poll.posts) == 1 and poll.fetched == [1, 2, 3]
    original = poll.state.read_bytes()
    events[:] = [dict(events[0], id=str(i)) for i in range(103, 1103)]
    assert poll.run() == 0 and len(poll.posts) == 2
    poll.state.write_bytes(original)
    assert poll.run() == 0 and len(poll.posts) == 2
    assert "1102" in watch.load_state(poll.state)["seen_event_ids"]
    events.clear()
    poll.clock[0] += dt.timedelta(days=1)
    poll.remote[2] = item(2, state="closed")
    assert poll.run() == 0 and len(poll.posts) == 3 and len(watch.posted_event_ids(123)) == 1000


@pytest.fixture
def scheduled(poll, monkeypatch):
    repo = "example/the-elephant"
    event = poll.state.with_name("event.json")
    watch.write_json(event, dict(repository=dict(private=False, full_name=repo)))
    for key, value in dict(ACTIONS="true", EVENT_NAME="schedule", REPOSITORY=repo,
                           SERVER_URL="https://github.com", EVENT_PATH=str(event), RUN_ID="25").items():
        monkeypatch.setenv("GITHUB_" + key, value)
    def row(n, time):
        return dict(id=n, run_number=n, name="backlog-watch", workflow_id=3,
                    event="schedule", created_at="2026-12-15T" + time + "Z")
    data = [row(26, "15:37:00"), row(25, "13:07:00"), row(24, "01:06:00")]
    calls = []

    class Response:
        status = 200

        def __init__(self, host, timeout):
            assert host == "api.github.com" and 0 < timeout <= 10

        def request(self, method, path, headers):
            assert method == "GET" and set(headers) == {"User-Agent"}
            assert path == "/repos/example/the-elephant/actions/workflows/backlog-watch.yml/runs?event=schedule&per_page=10"
            calls.append(method)

        def getresponse(self):
            return self

        def read(self, limit):
            assert 0 < limit <= 1048576
            return json.dumps(dict(workflow_runs=data)).encode()

        def close(self):
            calls.append("close")

    monkeypatch.setattr(watch.watch_poll.http.client, "HTTPSConnection", Response)
    return SimpleNamespace(calls=calls, event=event, rows=data, response=Response)


def test_scheduled_history_auto_refreshes_once_on_304(poll, scheduled, capsys):
    assert poll.run() == 0 and poll.fetched == [1, 2]
    poll.clock[0] += dt.timedelta(hours=12)
    assert poll.run() == 0 and poll.fetched == [1, 2, 1, 2]
    assert "43260.0s between observations at run #25" in capsys.readouterr().out
    before = poll.state.read_bytes()
    poll.clock[0] += dt.timedelta(minutes=30)
    assert poll.run() == 0 and poll.state.read_bytes() == before
    assert not poll.posts and not poll.digest.exists() and poll.fetched == [1, 2, 1, 2]
    assert scheduled.calls == ["GET", "close"] * 3


@pytest.mark.parametrize("failure", ["private", "absent", "rate-limit"])
def test_missing_schedule_history_preserves_daily_sweep(poll, scheduled, capsys, failure):
    if failure == "private":
        watch.write_json(scheduled.event, dict(repository=dict(private=True, full_name="example/the-elephant")))
    elif failure == "absent":
        scheduled.rows.clear()
    else:
        scheduled.response.status = 403
    assert poll.run() == 0 and poll.fetched == [1, 2]
    assert "run history unavailable" in capsys.readouterr().out
    assert scheduled.calls == ([] if failure == "private" else ["GET", "close"])


def test_saved_runs_and_replays_do_not_request_history(poll, scheduled):
    path = poll.state.with_name("saved.json")
    watch.write_json(path, [])
    assert poll.run("--runs", str(path)) == poll.run("--replay-events", str(path)) == 0
    assert scheduled.calls == []
