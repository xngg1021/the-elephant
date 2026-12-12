# Checking a patch against its task workspace

Use [the pinned Hermes setup](foundation.md). Run the pure matching tests and
the actual host tests separately, then run the full gate:

```bash
python -m pytest -q conversions/54572-fuzzy-guard/test_fuzzy_guard.py
python -m pytest -q conversions/54572-fuzzy-guard/test_hermes_host.py
python -I checks/full_suite.py
```

The host suite needs `HERMES_AGENT_ROOT`. On Windows use native Python and a
Git for Windows installation with Bash. Missing host coverage is a failed full
run. The fixtures exercise task-relative paths, overlapping matches and actual
BOM/CRLF bytes after an edit.

Load the conversion as a package through the Hermes plugin loader. Its
`register` function binds the `pre_tool_call` hook. The adapter resolves the
task workspace before comparing the local file. If the hook rejects an
ambiguous edit, read the intended file again and supply an exact, unique region.
The check observes a snapshot and does not lock the subsequent write.

`guard_matching.py` contains the host-free algorithm. The historical
`fuzzy_guard_core.guard_matches` entry and `SIMILARITY_STRATEGIES` remain
available for existing callers. A similarity score by itself does not authorize
an edit.
