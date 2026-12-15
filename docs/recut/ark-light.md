# Optional offline ARK checks

Use this diagnostic on a machine without the scientific Python wheels. It checks
only the ARK graph and decision exports, bundle publication and edition fixtures.
The [standard six-target suite](foundation.md) still requires all dependencies,
a clean `python -m pip check` and `python -I checks/full_suite.py`.

Use a fresh virtual environment with pip and Git on the machine. Prepare a
wheelhouse for the target Python and platform, including transitive dependencies
of jsonschema, pytest and PyYAML. From the repository root, with that environment
active and `WHEELS` pointing to the local directory, run the following commands.

```bash
python -m pip install --no-index --find-links "$WHEELS" --only-binary=:all: 'jsonschema>=4.23,<5' 'pytest>=8' 'PyYAML>=6'
python -m pip install --no-index --find-links "$WHEELS" --only-binary=:all: --no-deps academic-research-kernel==3.1.0
python -IB checks/ark_light.py
```

The diagnostic checks that NumPy, SciPy and statsmodels are absent. ARK 3.1.0
declares all three, so pip check must exit 1 with exactly those three missing
dependencies. An unexpected message or another missing dependency stops the run.
The runner uses the environment's ARK executable and temporary test data.
The final `ARK_LIGHT` record reports platform, versions and counts only after all
18 cases pass without skips or duplicates.

| Module | Cases | Scope |
| --- | ---: | --- |
| `bot.test_ark` | 5 | Public locators and matching graph/decision paths |
| `bot.test_exports` | 6 | Real CLI export, altered bytes, retries and incomplete bundles |
| `checks.test_edition` | 7 | Edition selection, workflow order and two local Git snapshots |

The edition tests use small fixtures. A pass leaves live ledger delivery,
scientific computations, the Hermes host, partner integration and other machine
architectures unverified. Keep this environment separate from the release suite.
