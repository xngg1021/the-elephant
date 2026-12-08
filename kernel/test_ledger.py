"""Integration tests for the engine against the checked-out, public operations ledger."""
from __future__ import annotations

from html.parser import HTMLParser
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import unquote, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bot import batch_prep, gate_post


def git(directory, *args):
    return subprocess.check_output(["git", "-C", str(directory), *args], text=True).strip()


@pytest.fixture
def ledger():
    directory = os.environ.get("ELEPHANT_TEST_LEDGER")
    if not directory:
        pytest.skip("set ELEPHANT_TEST_LEDGER to an ops-state checkout for the integration suite")
    return Path(directory).resolve()


def commit(directory):
    git(directory, "add", "-A")
    git(directory, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "commit", "-m", "Ledger observation")
    return git(directory, "rev-parse", "HEAD")


class Document(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.text, self.cells = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links.append(dict(attrs).get("href", ""))
        if tag == "td":
            self.cells += 1

    def handle_data(self, data):
        self.text.append(data)


def test_only_ledger_change_rebuilds_site_with_exact_text_and_working_links(tmp_path, ledger):
    root, site = tmp_path / "ledger", tmp_path / "site"
    # Copy only tracked public content. A Git worktree's administrative file is local.
    shutil.copytree(ledger, root, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    git(root, "init", "--initial-branch=ops-state")
    before, engine = commit(root), git(ROOT, "rev-parse", "HEAD")
    def render():
        subprocess.run([sys.executable, str(ROOT / "render_site.py"), "--ledger", str(root), "--out", str(site)],
                       check=True)
    render()
    assert (site / "index.html").is_file() and not (site / "batch.html").exists()
    title = 'Range <A> | "B" & C'
    packet = {"number": 9, "title": title, "author": "reviewer", "recommendation": "human read required"}
    (root / "batch.md").write_text(batch_prep.render_issue_body([packet], "today", "bot/batches/example.md"))
    after = commit(root)
    render()
    assert before != after and git(ROOT, "rev-parse", "HEAD") == engine
    report = Document()
    report.feed((site / "batch.html").read_text())
    assert title in "".join(report.text) and report.cells == 5
    assert "Verified deliveries: 0" in "".join(report.text)
    for page in site.rglob("*.html"):
        doc = Document()
        doc.feed(page.read_text())
        for link in doc.links:
            url = urlsplit(link)
            if url.scheme or url.netloc or not url.path:
                continue
            target = (page.parent / unquote(url.path)).resolve()
            assert target.is_relative_to(site) and target.is_file(), (page.relative_to(site), link)


def test_clean_draft_measures_low_and_refuses_missing_or_misassigned_map(tmp_path, ledger, monkeypatch):
    repo = tmp_path / "ledger"
    (repo / "kernel").mkdir(parents=True)
    for name in [*gate_post.DEPENDENCIES, *gate_post.CHECKS]:
        shutil.copy2(ledger / "kernel" / name, repo / "kernel" / name)
    git(repo, "init", "--initial-branch=ops-state")
    revision = commit(repo)
    draft = tmp_path / "note.md"
    draft.write_text("The meeting moved to Tuesday.\n")
    result = gate_post.measure(draft, revision, repo=repo)
    assert result["ops_commit"] == revision and result["body_sha256"] == hashlib.sha256(draft.read_bytes()).hexdigest()
    assert result["measurements"]["40-8-reply-strict.py"]["fired"] < 40
    assert all(row["total"] in {14, 40} for row in result["measurements"].values())
    assert set(result["inputs"]) == set(gate_post.DEPENDENCIES) | set(gate_post.CHECKS)
    def measure(path, ref, process_map):
        return result
    monkeypatch.setattr(gate_post, "ROOT", tmp_path)
    monkeypatch.setattr(gate_post, "measure", measure)
    monkeypatch.setattr(sys, "argv", ["gate_post", str(draft), "--issue", "77", "--repo", "sample/ledger"])
    assert gate_post.main() == 0 and not (tmp_path / "bot/receipts").exists()
    monkeypatch.undo()
    mapping = repo / "kernel/map_40_8.py"
    mapping.write_text(mapping.read_text().replace("'Value of Information (VOI/EVPI/EVSI)': 'spine'",
                                                   "'Value of Information (VOI/EVPI/EVSI)': 'generation'"))
    drifted = commit(repo)
    with pytest.raises(subprocess.CalledProcessError):
        gate_post.measure(draft, drifted, repo=repo)
    mapping.unlink()
    missing = commit(repo)
    with pytest.raises(subprocess.CalledProcessError):
        gate_post.measure(draft, missing, repo=repo)


def test_engine_pins_in_single_branch_and_preflight_missing_archival_input(tmp_path):
    engine = tmp_path / "engine"
    engine.mkdir()
    git(engine, "init", "--initial-branch=engine")
    revision = git(ROOT, "rev-parse", "HEAD")
    git(engine, "fetch", "--depth=1", str(ROOT), revision)
    git(engine, "checkout", "--detach", "FETCH_HEAD")
    assert not git(engine, "for-each-ref", "refs/remotes", "refs/heads")
    originals = json.loads((engine / "kernel/receipts.json").read_text())["files"]
    subprocess.run(["sh", "kernel/run.sh"], cwd=engine, check=True)
    assert json.loads((engine / "kernel/receipts.json").read_text())["files"] == originals
    out = tmp_path / "historical"
    attempt = subprocess.run(["sh", "kernel/run.sh", "--history", revision, str(out)], cwd=engine, capture_output=True)
    assert attempt.returncode != 0 and not list(out.glob("*.json"))


@pytest.mark.parametrize("prefix", ["40-8-findings", "40-8-within-kernel"])
def test_composition_reports_measure_low_and_refuse_unknown(tmp_path, ledger, prefix):
    from kernel.exports import validate_pair
    directory = tmp_path / "kernel"
    shutil.copytree(ledger / "kernel", directory)
    draft, out = tmp_path / "draft.md", tmp_path / "output"
    draft.write_text("The meeting moved to Tuesday.\n")
    env = dict(os.environ, ELEPHANT_REPLY=str(draft), ELEPHANT_COMPOSITION_OUT=str(out))
    def run():
        return subprocess.run([sys.executable, str(directory / (prefix + ".py"))], env=env, capture_output=True)
    valid = run()
    assert valid.returncode == 0, valid.stderr.decode()
    measurement = json.loads((out / (prefix + "-measurement.json")).read_bytes())
    assert measurement["strict_fired"] == 0 and measurement["strict_total"] == 40
    assert measurement["body_sha256"] == hashlib.sha256(draft.read_bytes()).hexdigest()
    graph, decisions = out / (prefix + "-ceg.json"), out / (prefix + "-decisions.json")
    assert validate_pair(graph, decisions) == {"graph_sha256": measurement[graph.name],
                                               "decisions_sha256": measurement[decisions.name]}
    strict = directory / "40-8-reply-strict.py"
    assert measurement["input_sha256"][strict.name] == hashlib.sha256(strict.read_bytes()).hexdigest()
    strict.write_text('print("measurement unavailable")\n')
    shutil.rmtree(out)
    unknown = run()
    assert unknown.returncode != 0 and not out.exists()
