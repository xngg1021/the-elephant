"""Exercise the rendered artifact and dirty revisions in isolated Git checkouts."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

import render_site as site


def commit_fixture(folder):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(folder), "-c", "core.autocrlf=false",
                                        "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
                                        *args]).decode().strip()

    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "fixture")
    return git("rev-parse", "HEAD")


@pytest.fixture
def build(tmp_path, monkeypatch):
    engine, ledger, out = [tmp_path / part for part in ("engine", "_ops_state", "_site")]
    engine.mkdir()
    ledger.mkdir()
    shutil.copyfile(site.__file__, engine / "render_site.py")
    (ledger / "index.html").write_bytes(b'Private repository. <a href="ANSWER.html">Answer</a>')
    (ledger / "STRATEGY.md").write_bytes(b"# 40/40 fired\n\n[Draft](ANSWER.md)\n")
    (ledger / "ANSWER.md").write_bytes(b"WITHHELD")
    (ledger / "ANSWER.html").write_bytes(b"STALE")
    (ledger / "bot").mkdir()
    (ledger / "bot/state.json").write_bytes(b'{"text":"OPERATIONAL"}')
    (ledger / "bot/outbox").mkdir()
    (ledger / "bot/outbox/latest.md").write_bytes(b"# Watch\n\nUnmeasured\n")
    a, b = commit_fixture(engine), commit_fixture(ledger)
    monkeypatch.setattr(site, "ROOT", engine)
    argv = ["render_site.py", "--ledger", str(ledger), "--out", str(out),
            "--engine-sha", a, "--ledger-sha", b]
    monkeypatch.setattr(sys, "argv", argv)
    assert site.main() == 0
    return ledger, out, argv


def test_real_pages_distinguish_archives_and_preserve_inputs(build, monkeypatch):
    ledger, out, argv = build
    engine, ops = argv[-3], argv[-1]
    manifest = json.loads((out / site.MANIFEST).read_bytes())
    assert manifest["engine_sha"] == engine and manifest["ledger_sha"] == ops
    assert (out / "tip.txt").read_bytes() == f"site-{engine}-{ops}".encode()
    assert manifest["html_sha256"] == {
        path.relative_to(out).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in out.rglob("*.html")
    }
    home = (out / "index.html").read_text(encoding="utf-8")
    assert engine in home and ops in home and 'href="bot/outbox/latest.html"' in home
    assert "Private repository" not in home
    assert "Historical record" in (out / "STRATEGY.html").read_text(encoding="utf-8")
    assert "Unmeasured" in (out / "bot/outbox/latest.html").read_text(encoding="utf-8")
    for path in out.rglob("*.html"):
        data = path.read_bytes()
        assert all(s not in data for s in (b"40/40", b"WITHHELD", b"ANSWER.html", b"STALE", b"OPERATIONAL"))
    assert (ledger / "ANSWER.md").read_bytes() == b"WITHHELD"
    assert b"40/40" in (ledger / "STRATEGY.md").read_bytes()
    monkeypatch.setattr(sys, "argv", argv[:5] + ["--verify-only"])
    assert site.main() == 0


@pytest.mark.parametrize("change", ["modified", "missing", "extra", "tip", "forged-manifest"])
def test_verify_only_rejects_changed_output(build, monkeypatch, change):
    _, out, argv = build
    page = out / "STRATEGY.html"
    if change == "modified":
        page.write_bytes(page.read_bytes() + b" edited")
    elif change == "missing":
        page.unlink()
    elif change == "extra":
        (out / "ANSWER.html").write_bytes(b"draft")
    elif change == "tip":
        (out / "tip.txt").write_bytes(b"wrong")
    else:
        (out / site.MANIFEST).write_bytes(b"{}")
    monkeypatch.setattr(sys, "argv", argv + ["--verify-only"])
    with pytest.raises(ValueError):
        site.main()


@pytest.mark.parametrize("change", ["engine", "ops", "dirty", "untracked", "missing-sha"])
def test_mismatched_inputs_cannot_replace_build(build, monkeypatch, change):
    ledger, out, argv = build
    before = (out / site.MANIFEST).read_bytes()
    if change == "dirty":
        (ledger / "STRATEGY.md").write_bytes(b"dirty")
    elif change == "untracked":
        (ledger / "new.txt").write_bytes(b"new")
    elif change == "missing-sha":
        monkeypatch.setattr(sys, "argv", argv[:-2])
    else:
        argv[-3 if change == "engine" else -1] = "0" * 40
    with pytest.raises(ValueError):
        site.main()
    assert (out / site.MANIFEST).read_bytes() == before


def test_rebuild_detects_changed_page_even_with_recomputed_manifest(build, monkeypatch):
    _, out, argv = build
    page = out / "STRATEGY.html"
    page.write_bytes(page.read_bytes() + b" unrelated")
    manifest = json.loads((out / site.MANIFEST).read_bytes())
    manifest["html_sha256"]["STRATEGY.html"] = hashlib.sha256(page.read_bytes()).hexdigest()
    (out / site.MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", argv + ["--verify-only"])
    with pytest.raises(ValueError, match="fresh render"):
        site.main()


@pytest.mark.parametrize("destination", ["ledger", "engine", "other", "foreign-html"])
def test_projection_cannot_replace_an_input_or_unowned_directory(build, monkeypatch, destination):
    ledger, out, argv = build
    target = {"ledger": ledger / "_site", "engine": site.ROOT / "sources" / "_site",
              "other": ledger.parent / "other" / "_site", "foreign-html": out}[destination]
    target.mkdir(parents=True, exist_ok=True)
    sentinel = target / "notes.html"
    sentinel.write_bytes(b"keep this")
    monkeypatch.setattr(sys, "argv", [*argv[:4], str(target), *argv[5:]])
    with pytest.raises((ValueError, SystemExit)):
        site.main()
    assert sentinel.read_bytes() == b"keep this"


def test_failure_and_input_drift_leave_previous_build_intact(build, monkeypatch):
    ledger, out, argv = build
    original = site.build_site
    before = (out / site.MANIFEST).read_bytes()
    assert site.main() == 0
    assert (out / site.MANIFEST).read_bytes() == before

    def mutate(*args):
        status = original(*args)
        (ledger / "STRATEGY.md").write_bytes(b"changed")
        return status

    monkeypatch.setattr(site, "build_site", mutate)
    with pytest.raises(ValueError, match="ledger differs"):
        site.main()
    assert (out / site.MANIFEST).read_bytes() == before
    assert not list(out.parent.glob(".site-build-*"))


def test_failed_promotion_restores_last_verified_build(build, monkeypatch):
    _, out, _ = build
    before = (out / site.MANIFEST).read_bytes()
    rename = Path.rename

    def reject(source, dest):
        if source.name == "pages":
            raise OSError("promotion failed")
        return rename(source, dest)

    monkeypatch.setattr(Path, "rename", reject)
    with pytest.raises(OSError, match="promotion failed"):
        site.main()
    assert (out / site.MANIFEST).read_bytes() == before


def test_public_build_keeps_authored_sections_and_live_links(build, monkeypatch):
    ledger, out, argv = build
    original = (b'<html><main><h1>Author title</h1><p>Private repository.</p>'
                b'<div><h2>Track one</h2><p>Historical claim 40/40</p></div><ul>'
                b'<li><a href="STRATEGY.html">Read strategy</a></li>'
                b'<li><a href="missing.html">Moved</a></li>'
                b'<li><a href="ANSWER.html">Withheld</a> (word-gated)</li></ul></main></html>')
    (ledger / "index.html").write_bytes(original)
    case = ledger / "conversions" / "sample & case"
    case.mkdir(parents=True)
    (case / "PACKET.md").write_text("# Public conversion", encoding="utf-8")
    (case / "record.json").write_text("{}", encoding="utf-8")
    argv[-1] = commit_fixture(ledger)
    assert site.main() == 0
    home = (out / "index.html").read_text(encoding="utf-8")
    assert "Author title" in home and "Track one" in home and "Historical claim" in home
    assert '<a href="STRATEGY.html">Read strategy</a>' in home and "Moved" in home
    assert not any(s in home for s in ("Private", "Withheld", "word-gated", "ANSWER", "missing.html", "40/40"))
    assert (out / case.relative_to(ledger) / "PACKET.html").is_file()
    assert 'href="conversions/sample%20%26%20case/PACKET.html"' in home
    assert "sample &amp; case" in home and "record.json" not in home
    assert 'href="conversions/sample%20%26%20case/index.html"' not in home
    assert (ledger / "index.html").read_bytes() == original
    monkeypatch.setattr(sys, "argv", argv + ["--verify-only"])
    assert site.main() == 0


def test_ambiguous_restricted_home_uses_metadata_only():
    assert site.published_sections("<main><p>Private repository <br>WITHHELD</main>") == ""
