@c0wb0yp0tat0 @kvnloo — Thank you for the trust and the invite. I just accepted the collaborator invitation so friction stays low when we review or co-maintain branches, though I will still keep every change strictly on PR branches behind gates rather than pushing straight to `main`.

Watching how fast you and your local agent rig drove the five Day-0 sections to green and stood up the Day-1 pipeline this morning, I think this new repo is worth pushing hard right now. If you are still online and have bandwidth today, **every structural cut and bug fix below is compact enough to land on Day 1**. Once the contracts, lower-triangular boundaries, and regression gates are genuinely tight, this stops being a passive observer and turns into a **compounding positive-feedback flywheel**—where tightened rules and verified patch stacks drive real automated/gated convergence. And looking one step further ahead: once this engine is decoupled from Hermes-specific literals, you could spin up a dedicated experimental **"Fork-Bench" lab**, fork several high-backlog, high-entropy mainstream open-source agent repos, let this cross-agent triage + patch-stack bot run **gated self-iteration** on those forks continuously, and measure over time how wide the stability and defect-density gap grows compared with the official upstream mainlines.

Before diving into the full Day-1 audit, one quick operational unlock on your re-pin note above: **re-pinning `kernel/receipts.json` does not actually require your rig-local `drop/` reply files**. We tested `kernel/run.sh` in a clean environment without `drop/` or sibling repos—once `academic-research-kernel==3.1.0` is installed (`ARK=academic-research-kernel sh kernel/run.sh`), it runs cleanly to `RECEIPTS WRITTEN 74` (only `kernel/reply-full-run.sh` and the `40-8` reply scripts read `drop/`). The reason re-pinning *feels* coupled to your local rig is structural: `receipts.json` currently locks prose docs and `index.html` alongside code on `main` while leaving `26/39` executable scripts unpinned.

Below is our complete read-only Day-1 audit at pinned snapshot `e65ad3d075` (and live-reconciled against your latest commits through `a1f254135d` + `BATCH-QA-20261207.md`), organized across **code correctness (§1–§4)**, **Occam's Razor inventory (§5)**, **Axiomatic Design & 5×5 lower-triangular DSM (§6)**, **cross-ecosystem agent portability across 8 mainstream repos (§7)**, and **the Day-1 flywheel + Fork-Bench roadmap (§8)**.

---

### Visual Overview

![Figure 1 — Occam's Razor Tracked Inventory & 5x5 DSM Triangularity Audit](https://raw.githubusercontent.com/c0wb0yp0tat0/the-elephant/caa73bef8fad74af9eb1204a00d62044342ab6c5/fig1-dsm-and-razor.png)

![Figure 2 — Target 5-Layer Lower-Triangular Stack, 3-Plane Cross-Agent Blueprint & Fork-Bench Loop](https://raw.githubusercontent.com/c0wb0yp0tat0/the-elephant/caa73bef8fad74af9eb1204a00d62044342ab6c5/fig2-triangular-flywheel-and-forkbench.png)

*(Diagrams are pinned to an isolated 2-file asset commit `caa73bef8f` on `assets/issue-3-audit-20261207` so `main` stays untouched.)*

---

## 1. `conversions/54572-fuzzy-guard`: Real-Host Loader Failure, Hook No-Op & Scorer Counterexamples

Repo tests (`9/9`) pass when invoked from inside the subfolder, but exercising the package against a real Hermes host installation exposes three blockers:

1. **Unmodified package fails Hermes plugin validation and loading (`conversions/54572-fuzzy-guard/hermes_adapter.py:10`, `__init__.py:15-18`)**
   - `hermes_adapter.py:10` uses a top-level import (`from fuzzy_guard_core import guard_matches`). Hermes's directory loader (`hermes_cli/plugins_loader.py`) loads standalone plugins under the `hermes_plugins.fuzzy_guard` package namespace via `submodule_search_locations` **without** inserting the plugin folder onto `sys.path`.
   - `__init__.py:15` (`from .hermes_adapter import apply_guard`) hits `ModuleNotFoundError: No module named 'fuzzy_guard_core'`, which is swallowed by the broad `except ImportError:` at line 16 and falls back to `from hermes_adapter import apply_guard`, failing `validate_plugin_dir` and runtime loading with `No module named 'hermes_adapter'`.
2. **`pre_tool_call` is a structural no-op on real `patch` calls (`__init__.py:21-35`)**
   - After changing `hermes_adapter.py:10` to `from .fuzzy_guard_core import guard_matches`, the hook registers and fires on real `patch` calls, but Hermes passes only the raw tool arguments `{"path", "old_string", "new_string"}` (or V4A `{"patch"}`). Internal fields `content`, `strategy`, and `matches` do not exist at `pre_tool_call` time—they are computed later inside `tools/fuzzy_match.py`. The callback therefore always exits early with `None`.
   - Even when synthetic `strategy`/`matches`/`content` keys are injected into `args`, returning `{**args, "matches": []}` contains no `"action"` key (`"block" | "approve" | "modify"`), so `hermes_cli/plugins.py:1276-1328` ignores the return value completely.
3. **0.90 character similarity passes inverted code semantics, and `.strip()` erases first-line indentation (`fuzzy_guard_core.py:28-55`)**
   - Line 55 ends with `"\n".join(out).strip()`, which strips leading horizontal whitespace from the **first non-empty line**: `"\n    tick()\nreset()\n\n"` vs `"tick()\nreset()"` still scores **`1.0`** and is retained under `block_anchor`.
   - Measured counterexamples that all pass `>= 0.90` and are retained:
     - 6-line block differing only in `if not ok:` vs `if ok:` &rarr; **`0.9861`**
     - 6-line block differing only in `if ok != 2:` vs `if ok == 2:` &rarr; **`0.9932`**
     - Inner block dedent `if ok:\n    log()\n    transfer()` vs `if ok:\n    log()\ntransfer()` &rarr; **`0.9310`** (down from `1.0`, still `>= 0.90` so still retained!)
     - String literals `"x²"` vs `"x2"` and `"Ａ１"` vs `"A1"` under `NFKC` &rarr; **`1.0000`**
     - String literal inner whitespace `"a  b"` vs `"a b"` &rarr; **`1.0000`**
   - **Zero-core-patch fix**: Use relative package imports; stop using `SequenceMatcher` character ratios as write authorization for code; register an explicit transactional `guarded_patch` tool (or opt-in `override=True`) that performs atomic read &rarr; exact/token-aware unique span check &rarr; write, while using `pre_tool_call` (`{"action": "block", "message": "..."}`) strictly for exact-unique preflight blocks.

---

## 2. `bot/` Pipeline & CI Workflows: Decision Erasure, Split-State Replay & Supply-Chain Exposure

1. **`"approve"` vs `"approved"` status mismatch wipes human decisions (`bot/backlog_watch.py:584` vs `bot/batch_prep.py:255`) — *caught at `e65ad3d075`, and independently hit & patched by you just now in `a1f254135d`***
   - At `e65ad3d075`, `backlog_watch.py:584` wrote `"status": "approve"` while `batch_prep.py:255` skipped only `("approved", "hold")`, so re-cutting Issue #6 wiped `#54572` back to `"prepared"`. Glad to see your `BATCH-QA` pass (`690e5ddb8a` + `a1f254135d`) split PRs vs. issues and widened `batch_prep`'s skip-set to restore `#54572`—normalizing both writers onto a single canonical status enum (`"approved" | "hold" | "stack"`) will prevent future enum drift.
2. **Split-brain idempotency (`actions/cache` `bot/state.json` vs Git `bot/batch-state.json`) & `403` head-of-line blocking**
   - `consumed_approval_ids` is persisted only in evictable GitHub Actions cache (`bot/state.json`, excluded from Git via `:!bot/state.json`), whereas `batch-state.json` is committed to Git. When the Actions cache misses or rolls back to the tracked seed `bot/state.json`, `scan_packets` does not consult `packet_comment_id` in `batch-state.json` and re-posts duplicate confirmation comments on Issue #6.
   - `.github/workflows/backlog-watch.yml:55` runs `--approve` using the repo-scoped `GITHUB_TOKEN`, which has zero write access to `NousResearch/hermes-agent`. If a single valid `/approve` appears on Issue #1, the upstream POST hits `HTTP 403`, raises `RuntimeError`, and aborts the entire job **before** `scan_packets` and `save_state` execute.
3. **Markdown parser & Git push race gaps (`bot/backlog_watch.py:324-370`, `backlog-watch.yml:72-80`)**
   - Neither `parse_approvals` nor `parse_packet_comments` strips fenced code blocks (```` ``` ````) or rejects trailing tokens after the verb—quoting an example `/approve` or `/packet` inside a fenced block triggers consumption.
   - Commits pushed by `GITHUB_TOKEN` do not trigger `pin-check.yml` or `tests.yml`, and `git push` without fetch/rebase fails with `fetch first` whenever a human merges to `main` during the 20-minute window.
4. **Floating `curl | bash` in a write-privileged workflow (`.github/workflows/backlog-watch.yml:39-42`)**
   - Executing `curl -sSf https://raw.githubusercontent.com/WasmEdge/WasmEdge/master/utils/install.sh | bash` every 30 minutes inside a job granted `contents: write` and `issues: write` trusts an unpinned `master` branch script with write credentials. Pin an immutable release archive + SHA-256 checksum, and split read-only probe execution from state-writing steps.

---

## 3. `kernel/` Gates, Unpinned Verifier Blind Spots, Broken CEG Digest & `40/8` False Positives

1. **`26 / 39` executable code & workflow files are unpinned (`kernel/receipts.json`, `.github/workflows/pin-check.yml:13-35`)**
   - Independent blob verification confirms `74/74` listed SHA-256 digests match `HEAD`. However, `pin-check.yml` iterates only over keys already present in `receipts.json`.
   - Out of `39` executable `.py`/`.sh`/`.yml`/`.yaml` files at `e65ad3d075`, **`26` are completely unpinned** (`27/40` at `a1f254135d` after adding `bot/gate_post.py`), including **all `15` scripts under `kernel/`**, `pin-check.yml`, `tests.yml`, `bot/batch_prep.py`, `bot/gate_post.py`, `bot/test_bot_gate.py`, and **all `6` files under `conversions/54572-fuzzy-guard/`**. Modifying a verifier or `fuzzy_guard_core.py` passes `pin-check` 74/74, while fixing a typo in `README.md` fails CI. (Note also that the new `bot/gate_post.py` adds another `L4 -> L5` reverse dependency from `bot/` into `kernel/40-8-*` and hardcodes `../../drop/rfc143379-.../PROCESS-MAP-20261206.md`.)
2. **Exit-code swallowing, greedy `sed` truncation & corrupted `conversion-54572-ceg.json` (`conversions/54572-fuzzy-guard/kernel-run.sh:20-27, 65-84`)**
   - **Empty SHA still accepted in ARK 3.1.0**: `$(sha "$CONV/fuzzy_guard_core.py")` sits inside `--payload-json "..."`. Under POSIX `/bin/sh`, `set -e` does not abort the outer command when a command substitution inside an argument fails; against pinned `academic-research-kernel==3.1.0`, removing the target file still registers `"result": "", "verified": true` and prints `CONVERSION 54572 KERNEL PROCESSING: PASS` (`rc 0`).
   - **Failed tests & two-digit test counts**: `python3 -m pytest -q 2>&1 | tail -1` discards pytest's exit code (adding `assert False` yields `1 failed, 9 passed`, which still registers `"9 passed"` and exits `0`), and greedy `.*` in `sed -n 's/.*\([0-9][0-9]* passed\).*/\1/p'` eats leading digits (`12 passed` is recorded as **`2 passed`**).
   - **Broken `graph_digest` in committed CEG**: Lines 71–81 export `conversion-54572-ceg.json`, run `s.replace(root, "<workspace>/repos/the-elephant")` on the file, and then call `validate-ceg` against `--db` (the pre-scrubbed SQLite DB) rather than the scrubbed JSON file. Because `evidence_anchors[*].locator` feeds `graph_digest`, the committed `conversion-54572-ceg.json` fails standalone digest verification and cannot be re-imported (`expected c5f71303c7e3..., got aea91235512b...`).
3. **`40/8` & `LP-loop` self-referential false positives (`kernel/40-8-reply-strict.py:128-145`, `40-8-findings.py:109-177`)**
   - In `40-8-reply-strict.py:143`, `anchored = all(a.lower() in low for a in anchors) if anchors else positive` unconditionally fires **`15/40` mechanisms on a 0-byte empty file** (any positive row whose hardcoded verdict lacks a `>=5`-char single-quoted substring).
   - `40-8-findings.py` and `40-8-within-kernel.py` exit `0` with `PASS — 15/40` on an empty file, and exit `0` with `PASS — ?/40` even when `40-8-reply-strict.py` returns `DENIED (rc 2)`.
   - Negated prose that avoids the exact `_DENIAL` regex (e.g., `"We skipped all 40 mechanisms and verified nothing."` followed by a list of unperformed terms) still scores **`40/40 PASS`** in `40-8-reply-check.py` and **`14/14 PASS`** in `lp-loop-check.py`.

---

## 4. `proto/fams` Concurrency / FTS5 & Clean-Room / Static-Site Residuals

1. **`proto/fams` multi-thread & recall edge cases**
   - `FailureIndex` (`proto/fams/index.py:25`) opens `sqlite3.connect(":memory:")` on the creator thread without a worker queue or per-thread connection; concurrent `guard.check()` / `index.add()` across two worker threads immediately raises `sqlite3.ProgrammingError`.
   - `fts5_phrase_query` (`index.py:7-19`) tokenizes only ASCII `[A-Za-z_][A-Za-z0-9_.]*|[0-9]+` and joins every token with `AND`: non-ASCII/CJK error strings degrade to empty queries (`0` FTS hits), `123abc` splits into `"123" AND "abc"` (`0` hits against SQLite's `unicode61` token `123abc`), and changing a single line number (`line 42` &rarr; `line 43`) or temp directory in a multi-line stack trace drops recall to `0`.
   - `Tombstones.revoke` (`authority.py:19-47`) appends directly onto a newline-less torn tail, silently losing the new revocation while returning a success dict; `assert_writable` and `write_doc` lack a shared transaction; and `ToolRegistry.snapshot()` (`concurrency.py:66-109`) shallow-copies nested mutable schemas so an exception mid-mutator still mutates generation 0.
2. **Clean-room & static-site residuals (no local strings echoed here)**
   - `git ls-remote https://github.com/c0wb0yp0tat0/the-elephant 'refs/pull/*'` still advertises `refs/pull/2/head` (`d4eec0431b`, pre-scrub tree).
   - `bot/record_digest.py` does not normalize file locators before `export-ceg`, so commit `4bba4b5` re-introduced `7` absolute machine paths in `evidence_anchors[*].locator` across `bot/receipts/digest-1ef867c407ce-ceg.json` and `digest-d5f98c7317ed-ceg.json` (and their `.html` twins).
   - `NAVIGATION.md:18` / `NAVIGATION.html:45` contain `2` broken links pointing to removed `kernel/elephant-ceg.json` and `kernel/elephant-decisions.json`.
   - `render_site.py:114` runs `html.escape(text, quote=False)` **before** `markdown.markdown(...)`, producing `35` double-escaped `&amp;gt;` sequences inside fenced code blocks (e.g., `STACK.html`) and breaking every `>` blockquote (`0` `<blockquote>` tags across 118 rendered pages).

---

## 5. Occam's Razor Audit: `2.48%` Core Code Carrying `97.5%` Ceremony & Committed Snapshots

Programmatic inventory of all `276` tracked files at `e65ad3d075`:

| Bucket | Tracked Files | Physical Lines | Line Share | Bytes | Contents |
|---|---:|---:|---:|---:|---|
| **A. Core Runtime & Prototypes** | `13` | `1,453` | **`2.48%`** | `55,021` | `proto/fams/*.py` (8), `54572` runtime (3), `backlog_watch.py`, `batch_prep.py` |
| **B. Automated Tests** | `3` | `576` | **`0.98%`** | `23,310` | `test_proto.py`, `test_fuzzy_guard.py`, `test_bot_gate.py` |
| **C. Meta-Ceremony & Site Scripts** | `19` | `1,996` | `3.41%` | `99,708` | `kernel/*` (16), `record_digest.py`, `render_site.py`, `pin-check.yml` |
| **D. Committed HTML & Snapshots** | `174` | `51,228` | **`87.54%`** | `2,846,005` | `118` `*.html` twins, `bot/batches/*`, `bot/receipts/*`, `verification/*` |
| **E. Strategy Prose & Archive Docs** | `67` | `3,269` | `5.59%` | `167,598` | Top-level `*.md`, `analysis/*`, `evidence/*`, `workers/*` |
| **Total (`e65ad3d075`)** | **`276`** | **`58,522`** | **`100.00%`** | **`3,191,642`** | **Core + Tests combined = `16` files / `2,029` lines (`3.47%`)** |

- **Curated discussion archive vs. duplicated batch snapshots**: To be clear, your curated community quotes and design notes are **not** what drives the line volume—`evidence/*` is only `185` lines of Markdown (`499` lines total including its `5` `.html` pages, i.e., `0.85%` of the repo). The bulk comes from `bot/batches/*` (`19` files, **`33,909` lines = `57.9%` of the entire repo**, and `17,087 / 26,334` = `64.9%` of all HTML lines), where the same `203` upstream ticket excerpts are duplicated across multiple timestamped + `latest` copies in four parallel formats (`.json`, `.md`, `.json.html`, `.html`).
- **Git object growth & author's call on keeping prose / HTML**: Every cron cycle that observes upstream movement commits new JSON/MD digests plus re-rendered HTML twins onto `main` (`~31,680` Git objects/month ceiling at 30-min cadence). Whether to keep your curated `evidence/*` archive, strategy prose, and a zero-clone browsable HTML view is **100% your call as the repo's author**—an isolated Razor candidate (`21` files / `1,946` lines / `78.6 KB`, **`44/44` tests passing**) simply establishes the lower-bound footprint of the runtime engine underneath. If you like the browsable HTML projection, moving HTML generation to a `gh-pages` deploy artifact (or simply deduplicating the repeated batch snapshots) preserves the full reading experience without coupling `main` to cron commits.

---

## 6. Axiomatic Design (`FR–DP`) & 5×5 Lower-Triangular `DSM` Audit (`205` Reverse Pairs)

### 6.1 `FR–DP` Coupling Matrix on `main`

| Functional Requirement (FR) \ Current Design Parameter (DP) | `DP1`: `main` holds code + prose + `74` global pins | `DP2`: Cron job commits digests & batch state to `main` | `DP3`: In-tree `render_site.py` + `118` tracked `*.html` |
|---|---|---|---|
| **`FR1` Source Integrity** (code evolves cleanly via reviewed PRs) | **X** | **X** (bot pushes race human PRs on `main`) | **X** (`git add -A` sweeps whole-tree HTML into commits) |
| **`FR2` Continuous Triage** (uninterrupted polling & human decisions) | **X** (`record_digest.py` gates on prose `run-record.md`) | **X** | **X** (renderer failure aborts cron state persistence) |
| **`FR3` Public Projection** (accurate browsable status view) | **X** (prose edits break `pin-check` unless re-pinned) | **X** (HTML freshness depends on cron commits) | **X** |

### 6.2 Measured 5×5 `DSM` vs. Target Strict Lower-Triangle

Ordering layers from foundational primitives (`L1`) up to presentation/narrative (`L5`), where `Row = Consumer/Operator` and `Col = Dependency Target` (counting unique directed object pairs across `762` normalized edges; strict lower-triangularity requires every cell **above** the diagonal to be `.`):

```text
MEASURED @ e65ad3d075 (205 Reverse = !N)     TARGET LOWER-TRIANGLE (0 Reverse)
Consumer \ Target   L1   L2   L3   L4    L5   Consumer \ Target  L1  L2  L3  L4  L5
-----------------  ---  ---  ---  ---  ----   -----------------  --  --  --  --  --
L1 Core            [9]    .   !3    .     .   L1 Core           [L1]  .   .   .   .
L2 Verify           26 [13]   !4  !21  !174   L2 Verify           X [L2]  .   .   .
L3 Adapters          1    .  [5]    .     .   L3 Adapters         X   X [L3]  .   .
L4 Triage Ops        1    1    1 [24*]   !3   L4 Triage Ops       X   X   X [L4]  .
L5 Site & Prose      3   14    2   53 [105]   L5 Site & Prose     X   X   X   X [L5]
```

**Where the `205` reverse pairs live—and the 3 surgical cuts to clear all of them:**
1. **Cut `L4 -> L5` (`!3`, most acute runtime hazard)**: `bot/record_digest.py:60-66` reads top-level historical prose `run-record.md`, regex-counts rows containing `| FIRED |`, and exits `1` unless `fired == 40`. Editing or archiving a single line of Day-0 narrative prose breaks live cron triage. *Fix*: Delete the `run-record.md` check from `record_digest.py`; remove `render_site.py` from `backlog-watch.yml`.
2. **Cut `L2 -> L3/L4/L5` (`!4 + !21 + !174 = !199`)**: `kernel/run.sh` and `kernel/receipts.json` hardcode `README.md`, `STRATEGY.md`, `index.html`, and mutable bot artifacts into `L2` verification while missing `kernel/*` and `conversions/*`. *Fix*: Let Git tree SHAs + branch protection guard `main`, or scope manifest verification strictly to `L1–L3` code manifests.
3. **Cut `L1 -> L3` (`!3`) & split `L4` self-writes (`24*`) across isolated Git refs**: Move `chain_core` / host integration tests out of `L1` unit tests, strip private Hermes strategy names out of `fuzzy_guard_core.py` into `L3`, and split the single `main` branch into three isolated refs:

```text
[L5] Site & Prose     --(CI build artifact only)--> ref: gh-pages  (0 HTML in main)
       |
       v
[L4] Triage & Gates   --(bot write authority)-----> ref: ops-state (unified ledger)
       |
       v
[L3] Thin Adapters    \
       |               \
       v                +--(reviewed PRs + CI)----> ref: main (~21 clean files)
[L2] Hash/Schema Core  /
       |              /
       v             /
[L1] Host-Free Core (fams + token/AST guard)
```

---

## 7. Beyond Hermes: Extending This Engine Across Frontier Open-Source Agent Ecosystems

To test whether `the-elephant` can serve today's active frontier open-source AI agent repositories rather than just Hermes, we surveyed **`8` flagship open-source agent codebases** via live GitHub GraphQL + source-tree inspection on `2026-12-07`:

| Upstream Repository | Stars (`★`) | Primary Stack | Open Issues | Open PRs | Hermes 9-Label Overlap | MCP Client | Pre-Tool Veto Seam Verified in Source |
|---|---:|---|---:|---:|---:|---|---|
| `openclaw/openclaw` | `395.7k` | TypeScript + Rust | `5,525` | `4,041` | `0 / 9` | Yes | **`before_tool_call`** (`docs/plugins/hooks/tool-policy.md`: `{block: true, blockReason}` / `params` rewrite) |
| `NousResearch/hermes-agent` | `268.8k` | Python | `20,187` | `34,330` | `9 / 9` | Yes | **`pre_tool_call`** (`hermes_cli/plugins.py`: `{"action": "block" \| "approve" \| "modify"}`) |
| `anomalyco/opencode` | `231.5k` | TypeScript | `2,998` | `1,259` | `4 / 9` | Yes (`core/src/mcp`) | **`ctx.tool.hook("execute.before")`** & `permission.hook` (`packages/plugin/src/effect/tool.ts`: `Tool.Error` vetoes call) |
| `openai/codex` | `137.5k` | Rust (`codex-rs`) | `29,504` | `158` | `0 / 9` | Yes (`codex-mcp`) | **`PreToolUse`** (`codex-rs/protocol/src/hooks.rs` & `hooks/src/engine/output_parser.rs`: `block_reason` / `updated_input`) |
| `google-gemini/gemini-cli` | `109.7k` | TypeScript | `523` | `287` | `2 / 9` | Yes (`core/src/mcp`) | **`BeforeTool`** (`packages/core/src/hooks/types.ts`: `Command` external process & `Runtime` hooks) |
| `OpenHands/OpenHands` | `95.0k` | Python + TS | `689` | `641` | `0 / 9` | Yes | **`PreToolUse`** (`exit 2` or `decision: "block"` halts action) |
| `cline/cline` | `72.1k` | TypeScript | `938` | `925` | `0 / 9` | Yes | **`PreToolUse`** (JSON `cancel: true` blocks tool execution) |
| `aaif-goose/goose` | `57.4k` | Rust + TS | `458` | `171` | `0 / 9` | Native core | **`SecurityManager`** pre-execution inspection gate |

*(Additional active point of reference: `QwenLM/qwen-code` at `★31.2k` with `2,037` open issues / `578` open PRs also ships `MCP` + `HookEventName.PreToolUse` in `packages/core/src/hooks/types.ts`. By contrast, `anthropics/claude-code` at `★158.4k` / `14,113` open issues popularized `PreToolUse` hooks, but its repo tracks plugins/issues without open-sourcing the core CLI runtime, so it cannot be forked into a patch-stack lab.)*

### Two Empirical Takeaways & the 3-Plane Universal Blueprint

1. **`8/8` frontier agents now expose MCP + pre-tool veto hooks, yet direct code reuse today is still zero—and a hard seam boundary remains**:
   - `the-elephant` currently hardcodes `NousResearch/hermes-agent` (`27` source lines) and `9` Hermes `area/*` labels (`0/9` matches on `openclaw`, `codex`, `OpenHands`, `cline`, `goose`, `qwen-code`; `4/9` on `opencode`; `2/9` on `gemini-cli`), and Python in-process callbacks cannot load inside TypeScript or Rust runtimes (`openclaw`, `opencode`, `codex`, `gemini-cli`, `cline`, `goose`).
   - Converging onto an external daemon immediately unlocks **`8/8` frontier hosts** for **tool-boundary governance** (command vetoes, path policies, exact-match preflight, failure-memory lookups). At the same time, **core-internal defects**—such as unexposed fuzzy-matcher candidate spans (`#54572`), streaming parser truncation, TUI/Webview deadlocks, and compaction state corruption—are never passed to `PreToolUse` / `execute.before` in *any* of the 8 hosts.
2. **A 3-Plane Universal Architecture covers both sides cleanly**:

```text
+--------------------------------------------------------------------------+
| PLANE 1 (Control Plane): Declarative Multi-Repo Triage                   |
|   profiles/<org>-<repo>.yaml -> label map, title regexes, risk weights   |
+------------------------------------+-------------------------------------+
                                     |
                                     v
+--------------------------------------------------------------------------+
| PLANE 2 (Data Plane): Language-Agnostic Dual-Mode Guard Daemon           |
|   - MCP Server (8/8 hosts) -> FAMS failure lookup & tombstone ledger     |
|   - Pre-Tool Veto Shim (OpenClaw, Hermes, OpenCode, Codex, Gemini CLI,   |
|     OpenHands, Cline, Goose) -> exact-unique preflight & guarded_patch   |
+------------------------------------+-------------------------------------+
                                     | (core bugs without external seams)
                                     v
+--------------------------------------------------------------------------+
| PLANE 3 (Delivery Plane): Verifiable Baseline Patch Stack                |
|   patch-stack.yaml -> base_commit + ordered *.patch + SHA256 + pytest    |
|   Applies deterministically on forks; retires cleanly on upstream merge  |
+--------------------------------------------------------------------------+
```

---

## 8. Day-1 Tightening Order & The Long-Horizon "Fork-Bench" Experiment

If you want to run the table on **Day 1** while momentum is hot, this 5-step sequence resolves every finding above without circular rework:

1. **Decouple live cron state & deduplicate batch copies (keeping curated docs & HTML view entirely at your discretion)**: Move mutable bot state/digests to an orphan `ops-state` branch and cut `bot/record_digest.py -> run-record.md` so editing narrative prose can never halt live triage. Keeping `evidence/*`, strategy prose, and a browsable HTML site is completely your call—either deploy HTML via `gh-pages` or keep your preferred pages while deduplicating the 12x repeated batch copies under `bot/batches/*`.
2. **Harden `bot/` & workflow security**: Normalize canonical decision enums across `backlog_watch.py` and `batch_prep.py`, strip fenced code blocks before command regexes, disable `--approve` when running under repo-only `GITHUB_TOKEN`, and pin WasmEdge to a release tarball + SHA-256 checksum in a read-only job.
3. **Fix `#54572` for real Hermes hosts**: Switch `hermes_adapter.py` to relative import, fix `.strip()` first-line indent loss, replace 0.90 character-ratio code gating with an explicit `guarded_patch` tool + valid `{"action": "block", "message": "..."}` preflight directive, and test via Hermes's real `validate_plugin_dir` + namespace loader in CI.
4. **Make `proto/fams` & `kernel` honest**: Add thread-safe SQLite access and transactional revoke-before-write in `fams`; fix `kernel-run.sh` exit-code / two-digit `sed` / post-scrub `graph_digest` bugs (and scrub locators in `record_digest.py`); contact GitHub Support or prune `refs/pull/2/head` if full clean-room removal is required.
5. **Extract `profiles/<repo>.yaml` + `patch-stack.yaml` to seed the "Fork-Bench" flywheel**: Once `the-elephant` runs as a clean ~21-file lower-triangular engine on Hermes, fork several high-backlog frontier agent upstreams (`hermes-agent`, `openai/codex`, `openclaw/openclaw`, `anomalyco/opencode`, `cline/cline`) into an experimental lab org, let the bot continuously triage live upstream regressions into gated pre-tool guard rules or verified `patch-stack.yaml` commits on those forks, and track the compounding reliability delta against upstream `main` week over week.

Happy to review or co-author PRs on any slice of this sequence—just say which cut you want to land first.
