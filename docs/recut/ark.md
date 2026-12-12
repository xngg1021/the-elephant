# Validating an exported ARK pair

Use [the setup guide](foundation.md) on this checkout. The validator requires
`academic-research-kernel==3.1.0`. Start with the local fixtures:

```bash
python -m pytest -q bot/test_ark.py
```

For a real pair, set `GRAPH` and `DECISIONS` to the two files from the same
export. This check reads the delivered bytes without opening a live bot database.

```bash
python -c 'from pathlib import Path; from kernel.ark import validate_pair; import sys; print(validate_pair(Path(sys.argv[1]), Path(sys.argv[2])))' "$GRAPH" "$DECISIONS"
```

Success prints the two SHA-256 digests and decision/event counts. A mismatch is a
reason to inspect the original export. Preserve the source files rather than
editing locators after export. The publishing and historical reconstruction
commands live in separate components.
