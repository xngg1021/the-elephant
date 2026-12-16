# Running the full suite

Start in a clean checkout with Git 2.38+, Python 3.12 and Bash (Git Bash on Windows).
Use a fresh virtual environment. Setup requires network access.

```bash
DEPS=$(mktemp -d)
python -m pip install -r requirements.txt
python -m pip check
git clone https://github.com/NousResearch/hermes-agent.git "$DEPS/host"
git -C "$DEPS/host" checkout --detach a97930ecec60363a236a436391b7092df86aee40
git clone https://github.com/kvnloo/hermes-memory-chain.git "$DEPS/chain"
git -C "$DEPS/chain" checkout --detach 54225890294f35b7a5c9e13372a192929689a9de
export HERMES_AGENT_ROOT="$DEPS/host"
export KVNLOO_PLUGIN_CORE="$DEPS/chain/memory-chain"
python -I checks/pins.py
python -I checks/full_suite.py
```

Use `--out "$DEPS/results.xml"` for JUnit. Check `FULL_SUITE` for the tree and count.
In `checks/pins/base.sha256`, `# name` applies until `name.sha256` takes over.
Add `-  path` to the active sheet. Review `sh kernel/run.sh` changes and
`checks/expected.json` before committing. This never rebuilds historical data.

## Reviewing a change

Open each engine change against the integrated development tip. Keep that
base independent of sibling PRs. Bind the review to both commit IDs and the
computed merge tree. An empty refresh of either parent invalidates an old
receipt, even when all file bytes match.

Compare each change to the upstream development tip. Preserve the shared
development history when bringing that line to an older main. Squashing
individual options onto a pre-integration main loses their shared history.
Only tracked test modules activate their declared test counts.

The ledger has its own release history. The [edition check](edition.md)
verifies the historical publication and the selected tip, then renders
the latter. Never use a sibling PR as the source
of a required check. The stored checksum, original Git blobs, and a root
index must be available before a repository can validate delivery.

The layer check follows executable references from consumers to providers.
L1 contains FAMS and matching, L2 checks evidence, L3 adapts hosts, L4
owns triage and L5 produces read-only views. Tests and build tools exercise
these layers without becoming runtime dependencies.
