"""Pin the repository the bot tests run against, so a fork's CI exercises the same fixtures."""
import os

import pytest

os.environ["GITHUB_REPOSITORY"] = "c0wb0yp0tat0/the-elephant"
os.environ.pop("ELEPHANT_REPOSITORY", None)


@pytest.fixture
def gate_process_env(monkeypatch, tmp_path_factory):
    # A user's hooksPath or commit signing must not replace the fixture hooks.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path_factory.getbasetemp() / "empty.gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("PYTHONIOENCODING", "utf-8")
