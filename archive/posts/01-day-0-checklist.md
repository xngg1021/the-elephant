@c0wb0yp0tat0 — congratulations on standing up `the-elephant` and getting the standalone workflow moving. Since you asked in `NousResearch/hermes-agent#143379` (`#139`) to flag shape or wiring issues early rather than build on a shaky foundation, I ran a cold read-only pass across `main` (`78cfbf33bd`), the open branch, and the test suites.

I bundled everything into a single **Day-0 checklist** ordered by dependency so you can work top-to-bottom without having to re-pin hashes twice. In particular, **Section 0** is worth handling first (ideally before anyone forks the repo), because a clean-slate commit will naturally supersede several downstream hash mismatches.

*(Note: to avoid amplifying anything you intended to keep private in a permanent GitHub issue, Section 0 points only to commit SHAs, branch names, and file:line coordinates rather than repeating the underlying strings.)*

---

### 0. Self-Sanitization, Clean-Slate History & Repo Hygiene (Do First)

- [ ] **Git history & secondary branch still expose pre-scrub state (`26eada28af`, `f9d22bd611`):**
  - Commit `26eada28af` scrubbed strings on `main`, and `f9d22bd611` removed `11` SQLite `.db` / `-wal` / `-shm` files from the `HEAD` tree, but all `46` prior commits remain reachable. Anyone inspecting `git show 26eada28af` immediately sees the exact diff between the original private repo names, personal relationship terms (`analysis/holds.md:19`), and handle mappings (`STACK.md:92`, `STRATEGY.md:88`, `bot/state.json`, `evidence/*.md`) and their replacements.
  - Meanwhile, the open remote branch `copilot/c0wb0yp0tat0-backlog-watch-human-review` (`d4eec0431b`, Draft `PR #2`) still points to pre-scrub tree `e9f672824392` (`37ea2f84ab`), with all original `.db` files and unredacted text intact.
- [ ] **Residual self-identifiers on `HEAD` worth reviewing before freezing history:**
  - `analysis/spine-and-governance.md:71` and `run-record.md:20` still name a withdrawn repo inline in the very sentence stating no reference to it exists here.
  - `RIG.md:33-59`, `STRATEGY.md:42`, `kernel/elephant-ceg.json:85`, and `kernel/elephant-decisions.json:99` list home-lab / fleet hostnames, specific hardware nodes, and local WSL2 instance/drive details. Worth a conscious pass on which hostnames you are comfortable keeping public vs. aliasing (`seat-linux-x64`, `seat-win-wsl2`, `seat-riscv64`, etc.).
  - Early commits in `git log` carry a local `localhost` author identity, and `HEAD` still contains `220` occurrences of `/root/workspace/...` paths (including sibling workspace directory names in `bot/backlog_watch.py:161-162`, `kernel/40-8-findings-ceg.json:451+`, `kernel/reply-full-run.sh:42-43`, and `verification/mechanism-validate-repository.log:1`).
- [ ] **Collateral damage from the global search-and-replace in `26eada28af`:**
  - **Binary DB corruption in history:** `26eada28af` ran text substitution across binary `kernel/elephant-ledger.db` (`176,128` -> `176,170` bytes), corrupting SQLite page offsets (`database disk image is malformed`) right before `f9d22bd611` removed it.
  - **Broken CLI commands & altered verbatim quotes:** `kvnloo/hermes-memory-chain` is already a public MIT repo (and named directly in `#143379`), but `26eada28af` replaced it with `the partner's memory-chain plugin`. That broke shell quoting in `RIG.md:16` and `TRACK-B-KVNLOO.md:38`, broke GitHub URLs and verbatim archived quotes in `evidence/xngg-1204-strategy.md:15`, `evidence/xngg-1205-stack.md:1,27,57`, and `evidence/xngg-finale-7442867660.md:3`, and rewrote raw terminal output in `verification/plugin-install.log:1,8`.
- [ ] **Tracked files ignored by `.gitignore` + missing `LICENSE`:**
  - `git ls-files -ci --exclude-per-directory=.gitignore` flags **`18` files** under `kernel/*.json` (`*-ceg.json`, `*-decisions.json`, `*-evidence.json`) that `.gitignore:12-15` marks "never public" but were never `git rm --cached` from `HEAD`.
  - Neither branch has a `LICENSE` file yet (under GitHub defaults, no license = all rights reserved, which blocks downstream reuse of conversions and adapters).
  - **Cleanest fix:** restore verbatim quotes/public `kvnloo/hermes-memory-chain` links, scrub or alias any local paths/hostnames you don't want public, untrack ignored artifacts, add `LICENSE` (e.g., MIT), delete the stale `copilot/...` branch, and push a fresh single-commit orphan `main` so pre-scrub blobs are purged cleanly.

---

### 1. `kernel/` Gates, Empty-SHA Receipt & Byte-Pin Drift

- [ ] **Empty SHA-256 (`""`) stamped `verified: true` in `#54572` conversion (`conversions/54572-fuzzy-guard/kernel-run.sh:6-17`):**
  - `DIR` is `<repo>/conversions/54572-fuzzy-guard`, so `ROOT="$(dirname "$DIR")"` resolves to `<repo>/conversions` (one `dirname` short), and `CONV="$ROOT/conversions/54572-fuzzy-guard"` resolves to nonexistent `.../conversions/conversions/54572-fuzzy-guard` (visible in `conversion-54572-ceg.json:44`).
  - Because `sha() { sha256sum "$1" | cut -d' ' -f1; }` runs under `/bin/sh` without `pipefail`, `sha256sum` fails to stderr while `cut` exits `0` with empty stdout, recording `"result": "", "verified": true` in the `conv-54572` computation artifact alongside a hardcoded `"tests": "6 passed"` string (without executing `pytest` inside `kernel-run.sh`).
- [ ] **Word-mention regex gates & unused reply text in `40/8` / `LP-loop` scripts:**
  - `kernel/40-8-reply-check.py:19-99` and `kernel/lp-loop-check.py:24-91` mark behavioral gates `FIRED` on single-word substring hits (`we`, `open`, `people`, or the literal string `"40/40"`). Feeding a negative checklist that explicitly states *"None of these actions occurred"* still outputs `40/40 PASS` and `14/14 PASS`.
  - `kernel/40-8-reply-strict.py:117-130` reads `text = REPLY.read_text(encoding="utf-8")` and never references `text` again — it scans hardcoded verdict tuples inside its own source file, returning `26/40` even on an empty input file. Also note `kernel/40-8-evidence.json` currently has `25/40` true and `kernel/bot-guidance-evidence.json` has `23/40` true while the decision title remains hardcoded to `26/40`.
- [ ] **`kernel/receipts.json` byte-pin drift (`23/79` mismatched on `HEAD`):**
  - Comparing `kernel/receipts.json` against `git show HEAD:<path>` blobs shows `23` of `79` pinned files no longer match (including `README.md`, `STRATEGY.md`, `STACK.md`, `kernel/elephant-ceg.json`, and `kernel/elephant-decisions.json`), while `elephant-ceg-validation.json` and `elephant-decisions-validation.json` still reflect the pre-scrub digests.
- [ ] **Summary vs. receipt mismatches in `verification/`:**
  - `STRATEGY.md:42` cites `verification/fleet-battery-20261203.md` as *"9 seats, 3 runtimes, 27 seat-runs, zero failures"*, whereas lines `3` and `10` of that receipt record `run conclusion failure` across `8` rows (`7` green, `1` red before kit on Windows).
  - `verification/kernel-doctor.json:1` begins with plain text (`academic-research-kernel 3.1.0: ok`) before the JSON object, so `json.loads()` fails on it.

---

### 2. `bot/` Watchdog & GitHub Actions Wiring

- [ ] **Broken human-in-the-loop command contract (`/packet` has no consumer):**
  - `bot/batch_prep.py:139-151` instructs reviewers to comment `/packet <number> approve` / `stack` / `hold` on batch issues, and `conversions/54572-fuzzy-guard/PACKET.md:34` repeats `/packet 54572 approve`. Nothing in the repo parses `/packet` — `bot/backlog_watch.py:285-320` only scans the single watchdog issue (`Issue #1`) for `/approve <number>`. Re-running `batch_prep.py` also opens duplicate batch issues because `batch-state.json` never records the created batch issue number.
- [ ] **Non-idempotent `--approve` execution & silent error masking (`bot/backlog_watch.py`):**
  - `scan_approvals()` (`:285-320, 452-482`) writes `approval_comment_id` to a one-off receipt file after posting upstream, but never records consumed comment IDs in `state.json` (nor reads prior receipts). Running with `--approve` twice will double-post the same upstream comment.
  - `conditional_events()` (`:106-128`) treats non-200 responses (e.g., HTTP `403` rate-limit) as `([], None)`, causing `main()` to save state and exit `0` as if nothing changed; meanwhile `subprocess.TimeoutExpired` in `_run()` (`:38-47`) raises uncaught on the first attempt without entering the retry loop.
- [ ] **First-page API truncation (`?per_page=100` & `.items[:25]`):**
  - `backlog_watch.py:55,61,293` and `batch_prep.py:66,186` fetch only page 1 of issue comments (`per_page=100`) and slice search results to `.items[:25]`. In `bot/state.json:117-135`, `#143379` is already frozen at `comments: 100`, blinding the bot to comments `101+` (and to `/approve` commands once `Issue #1` exceeds `100` comments).
- [ ] **Workflow staging omissions, missing `concurrency:`, and `latest-card.json` collision:**
  - `.github/workflows/backlog-watch.yml:18-38` runs `git add bot/outbox bot/receipts`, omitting `bot/reports/` written by `write_report()` (`backlog_watch.py:275`) as well as HTML regeneration, and lacks a top-level `concurrency:` group to prevent overlapping push races on `main`.
  - Both `backlog_watch.py` and `batch_prep.py` overwrite `bot/receipts/latest-card.json`; on `HEAD`, `bot/outbox/latest.md` (`6ea68b31…`) renders the verification card belonging to `bot/batches/latest.json` (`e4f4403d…`). Also, `bot/record_digest.py:75-82` still exits `0` even if an instrument returns a non-zero exit code.

---

### 3. `proto/fams/` Runtime Crashes & Concurrency Races

- [ ] **Real stack traces crash SQLite `FTS5` with `OperationalError` (`proto/fams/index.py:16-20`, `guard.py:22-28`):**
  - Passing raw error signatures into `WHERE failures MATCH ?` interprets `:` as column filters, `.` as syntax errors, and `--` / quotes as operators. E.g., `guard.check("FileNotFoundError: [Errno 2] No such file")` raises `sqlite3.OperationalError: no such column: FileNotFoundError`, and `json.decoder.JSONDecodeError: ...` raises `fts5: syntax error near "."`. Tokenize/escape terms as double-quoted FTS5 phrase literals (`'"' + tok.replace('"', '""') + '"'`) before `MATCH`.
- [ ] **Lock-free `VersionedStore` / `ToolRegistry` & leaked mutable state (`proto/fams/concurrency.py:30-110`):**
  - There is no `threading.Lock` around generation check + mutation: two threads calling `write(..., expected_generation=0)` concurrently both succeed and drop an update. `VersionedStore.read()` (`:35-37`) also returns a direct reference to `self._value`, allowing callers to mutate the backing dict in place without bumping `generation`.
- [ ] **Brittle `Tombstones` tail read, single-hop `sweep()`, and env-var doc mismatch:**
  - `proto/fams/authority.py:23-26` parses every JSONL line without per-line error isolation or write locking, so a single truncated tail line bricks all prior revocations; `proto/fams/derived.py:30-37` only sweeps direct children (`1` hop) rather than transitively walking downstream derived artifacts and isn't wired to `Tombstones.revoke()`; and `proto/README.md:42` documents `KVNLOO_PLUGIN=...` while `proto/test_proto.py:8` reads `KVNLOO_PLUGIN_CORE` (`pytest` runs `17 passed, 1 skipped` on a clean checkout).

---

### 4. `#54572` Fuzzy-Guard Semantics & Static Site Sync

- [ ] **Whitespace folding erases Python block semantics + `SequenceMatcher` `autojunk` trap (`conversions/54572-fuzzy-guard/fuzzy_guard_core.py:39-43`):**
  - `re.sub(r"\s+", " ", ...)` collapses all newlines and leading indentation to a single space, scoring **`1.0`** similarity when a statement is dedented out of an `if ok:` block (`if ok:\n    log()\n    transfer()` vs. `if ok:\n    log()\ntransfer()`), and **`0.9907`** when flipping `if not user.is_authenticated` to `if user.is_authenticated` in a 4-line function.
  - Conversely, `SequenceMatcher(None, na, nb)` leaves `autojunk=True` (Python 3.2+ default for `len >= 200`): two `1,001`-char strings differing only in the first character (`"x" + "a"*1000` vs. `"y" + "a"*1000`) score **`0.0`** instead of `0.999` and get falsely rejected. Pass `autojunk=False` and preserve line-leading indentation structure on indentation-significant files.
- [ ] **Missing Hermes plugin manifest & hook entry point (`conversions/54572-fuzzy-guard/`):**
  - `hermes_adapter.py` currently exposes only a standalone `apply_guard()` helper without `plugin.yaml` or `__init__.py` `register(ctx)` wiring, so `hermes plugins install` / `validate` cannot load it yet.
- [ ] **Unsanitized HTML pass-through & stale `.html` pages (`render_site.py:110`):**
  - `backlog_watch.py:193-203` writes upstream issue titles and comment previews directly into Markdown, and `render_site.py:110` runs `markdown.markdown(...)` without escaping raw HTML tags before publishing `.html` artifacts. Escaping untrusted upstream strings before embedding them in Markdown closes that vector cleanly. Also, `11` of `67` `.html` files on `HEAD` are currently out of sync with their newer `.md`/`.json` sources (`bot/outbox/latest.html` is at `07:35Z` vs. `15:35Z` in `latest.md`), and `50` renderable sources (including `PACKET.md`) lack `.html` twins.

---

Hope this saves you a few cycles while the foundation is still wet cement. No rush on any of it — take it at whatever pace fits your schedule.
