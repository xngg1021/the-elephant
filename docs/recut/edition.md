# Verifying a published ledger edition

Use [the setup guide](foundation.md) with [ARK](ark.md) and a full Git checkout.
`LEDGER_REPO` below is the upstream repository URL. The command creates a temporary directory.
Use a disposable clone because
the command creates two detached worktrees.

```bash
python -m pytest -q checks/test_edition.py
LEDGER_REPO=https://github.com/c0wb0yp0tat0/the-elephant.git
git fetch --no-tags "$LEDGER_REPO" refs/heads/ops-state
WORK=$(mktemp -d)
TIP=$(git rev-parse FETCH_HEAD)
python -m checks.delivery "$TIP" "$WORK"
```

Stop if the command fails. In particular, `no matching edition on ledger branch`
means the required checksum has not been published on that history. For a
pre-merge rehearsal only, replace the fetch above with
`git fetch --no-tags "$LEDGER_REPO" refs/pull/18/head` and label that
result as a preview. The production check must use `ops-state`.

`ledger` holds the first matching edition. `ledger-tip` holds the fetched tip.
The tool checks both with automatic line-ending conversion off. When Publish is
present it also validates the delivered bundles. Render the checked tip and
rebuild the historical copy only in the disposable worktree:

```bash
python render_site.py --ledger "$WORK/ledger-tip" --out "$WORK/site"
python kernel/exports.py "$WORK/ledger" --build-edition
(cd "$WORK/ledger/archive" && sha256sum -c ark-3.1.0-edition-1.sha256.txt)
```

Use `shasum -a 256 -c` if `sha256sum` is unavailable. Rebuilding refuses to
replace an existing edition. The original observations stay intact. Pages
must render the same verified tip and recheck freshness before deployment.
