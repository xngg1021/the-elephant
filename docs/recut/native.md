# Testing the external chain separately

Follow [the setup guide](foundation.md) in the engine checkout. The FAMS tests
can run without an external chain checkout. The separate integration test checks
both the imported file and its API, so a similarly named module cannot silently
stand in for the pinned partner.

```bash
python -m pytest -q proto
python -m pytest -q bot/test_chain.py
python -I checks/full_suite.py
```

Keep `KVNLOO_PLUGIN_CORE` pointed at the pinned repository's `memory-chain`
subdirectory for the last two commands. Expect the partner test to run, not
skip. If the module path is wrong, fix the checkout rather than copying the
partner implementation into this project. The full suite also needs the pinned
Hermes checkout. Test relocation does not change production memory writes.
