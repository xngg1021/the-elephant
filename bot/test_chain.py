"""Integration contract: the partner plugin is not a FAMS core dependency."""
import os
from pathlib import Path

import pytest


def test_kvnloo_chain_core_is_a_dependency_not_a_fork(monkeypatch):
    fallback = Path(__file__).resolve().parents[2] / 'hermes-memory-chain/memory-chain'
    plugin = Path(os.environ.get('KVNLOO_PLUGIN_CORE', fallback))
    if not plugin.exists() and 'KVNLOO_PLUGIN_CORE' not in os.environ:
        pytest.skip('external plugin not configured')
    monkeypatch.syspath_prepend(str(plugin))
    import chain_core
    assert Path(chain_core.__file__).resolve() == (plugin / 'chain_core.py').resolve()
    assert chain_core.ENTRY_DELIMITER == "\n§\n"
    assert callable(chain_core.read_doc)
