# Running the full suite

Use a clean checkout of the PR head. Activate a fresh virtual environment. Run commands from the engine root in Bash
(Git Bash on Windows), with Git 2.38+ and Python 3.12. CI also covers 3.11, 3.13 and 3.14. The example uses a new directory outside
the checkout for the dependencies. The initial setup needs network access.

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

For a saved JUnit report, pass `--out "$DEPS/results.xml"` to the last command.
Look for `FULL_SUITE` and check the tree and count. The runner verifies both
external revisions, checks pins before and after pytest, and rejects skips,
duplicate case IDs and unexpected per-module counts. A targeted pytest run is
useful for debugging but does not replace the full run.

Each component owns a sheet under `checks/pins/`. For a new file, add a row
with `-`, two spaces and the repository-relative name to the owning sheet.
Run `sh kernel/run.sh` and review the changed digests. If tests change, review
`checks/expected.json` too. Commit the file and its sheet together. Validate the
committed tree with the commands above. Do not refresh pins to hide an unexplained
mismatch. The optional historical reconstruction is separate from pin refresh.

## Reviewing the series

Foundation is the shared base. ARK supplies the validators for Publish and
Edition. Native separates the external chain test. Apply the receipt engine
before evaluating Watch and Guard together. Publish the ledger checksum before
accepting Edition. Preserve parent commits during integration; after a squash,
reapply only each component's delta and repeat the checks. Do not merge a child
into a temporary review base as a substitute for integration.
