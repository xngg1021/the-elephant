#!/bin/bash
# Rebuild the historical argument from one immutable ledger commit.
set -euo pipefail
ROOT=$(git rev-parse --show-toplevel)
ref=$1
out=$2
[[ $ref =~ ^[0-9a-f]{40}$ ]] && git cat-file -e "$ref^{commit}" || { echo "expected an available full ledger commit" >&2; exit 2; }
mkdir -p "$out"
work=$(mktemp -d "$out/.history-XXXXXXXX")
trap 'rm -rf "$work"' EXIT
DIR="$work"
ARK=${ARK:-academic-research-kernel}
ark() { "$ARK" ledger --db "$work/history.db" "$@"; }
NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ)
resolve() { printf '%s:%s' "$ref" "$1"; }
sha() { git cat-file blob "$1" | sha256sum | cut -d' ' -f1; }
# Complete preflight before recording any verified claim.
while IFS= read -r path; do
  git cat-file -e "$ref:$path"
  [[ $(git cat-file -t "$ref:$path") == blob ]]
  value=$(sha "$(resolve "$path")")
  [[ $value =~ ^[0-9a-f]{64}$ ]]
  printf '%s\t%s\n' "$path" "$value" >> "$work/source-digests.tsv"
done <<'INPUTS'
kernel/read-kit-receipt.json
kernel/evidence/section-2.md
kernel/evidence/hermes_upstream_entropy_and_backlog_20261205.png
STRATEGY.md
STACK.md
RIG.md
PLAN.md
TRACK-B-KVNLOO.md
CHAIN-LESSONS.md
LIFECYCLE.md
bot/backlog_watch.py
bot/record_digest.py
bot/README.md
bot/state.json
bot/outbox/latest.json
bot/outbox/latest.md
bot/receipts/latest-card.json
.github/workflows/backlog-watch.yml
ANSWER.md
README.md
NAVIGATION.md
index.html
run-record.md
capture.md
workers/worker-1/artifact.md
workers/worker-1/summary.md
analysis/spine-and-governance.md
analysis/red-team.md
analysis/instruments-and-generation.md
analysis/holds.md
render_site.py
validation.txt
proto/README.md
proto/fams/authority.py
proto/fams/index.py
proto/fams/retrieval.py
proto/fams/guard.py
proto/fams/host.py
proto/fams/derived.py
proto/fams/concurrency.py
proto/test_proto.py
proto/bench_index.py
verification/proto-tests.log
verification/index-benchmark.json
verification/plugin-tests.log
verification/plugin-validate.json
verification/plugin-install.log
verification/plugin-install-enable.log
verification/plugin-doctor-patched.log
verification/e8-battery-receipts.json
verification/e8-fix-receipts-canonical.json
verification/read-restore-envelope.log
verification/read-restore-instrument.log
verification/k-recency-gate.log
verification/wasi-wasmedge.log
verification/wasi-node.log
verification/wasi-hello.log
verification/kernel-doctor.json
verification/pin-34-reverify.json
verification/fleet-battery-20261203.md
verification/wasi-bench-20261205.md
verification/kernel-tests.log
verification/compression-eval-tests.log
verification/mechanism-whole-lab-validate.log
verification/mechanism-validate-repository.log
verification/native-windows/kit-native-windows-wsl.log
verification/native-windows/attack-battery.log
verification/native-windows/run.json
verification/native-windows/run-47618115020.log
evidence/xngg-1204-strategy.md
evidence/xngg-1205-stack.md
evidence/xngg-axiomatic.md
evidence/xngg-finale-7442867660.md
INPUTS
# --- evidence receipts (thread ingredients) ---
ark --action register-artifact --artifact-id "xngg-1204-strategy" --artifact-kind "evidence_receipt" \
  --locator "https://github.com/NousResearch/hermes-agent/issues/143379#issuecomment-7421343736" \
  --payload-json "{\"schema_version\":\"1.0\",\"query\":\"What is the practical recommendation for the bigger vision?\",\"identifiers\":{\"doi\":null,\"arxiv_id\":null,\"openalex_id\":null,\"pmid\":null},\"sources\":[{\"source\":\"xngg1021 comment 7421343736\",\"queried_at\":\"$NOW\",\"status\":\"ok\",\"coverage\":\"full body\"}],\"claims\":[{\"claim\":\"Close #143379 small and open a dedicated harness-neutral repo for Failure-as-Memory + Governed State\",\"evidence_type\":\"full_text\",\"source\":\"7421343736\",\"locator\":\"section 3\",\"support_status\":\"supported\"},{\"claim\":\"Flat MEMORY.md cannot carry cross-card ledgers, failure-time reflection, origin authority, or revocation tombstones\",\"evidence_type\":\"full_text\",\"source\":\"7421343736\",\"locator\":\"sections 2 and 4\",\"support_status\":\"supported\"},{\"claim\":\"Failure records are written but not read: 6.4% lookup, ~41.5% silent move-on; post-hoc-only reflection is insufficient\",\"evidence_type\":\"full_text\",\"source\":\"7421343736\",\"locator\":\"section 4\",\"support_status\":\"supported\"}],\"generated_at\":\"$NOW\"}"

ark --action register-artifact --artifact-id "xngg-1205-stack" --artifact-kind "evidence_receipt" \
  --locator "https://github.com/NousResearch/hermes-agent/issues/143379#issuecomment-7428983637" \
  --payload-json "{\"schema_version\":\"1.0\",\"query\":\"What is the concrete pin/patch stack and the true harness-neutral layout?\",\"identifiers\":{\"doi\":null,\"arxiv_id\":null,\"openalex_id\":null,\"pmid\":null},\"sources\":[{\"source\":\"xngg1021 comment 7428983637\",\"queried_at\":\"$NOW\",\"status\":\"ok\",\"coverage\":\"full body\"}],\"claims\":[{\"claim\":\"Pure-stdlib core with host services injected; ~62-line minimal seam; plugin stays in the user sandbox\",\"evidence_type\":\"full_text\",\"source\":\"7428983637\",\"locator\":\"sections I-II\",\"support_status\":\"supported\"},{\"claim\":\"Five catches: UNSCANNED_NOOP, on_compaction_stub, anchor inventory, chain-doc telemetry, host feature/write-approval services\",\"evidence_type\":\"full_text\",\"source\":\"7428983637\",\"locator\":\"section II\",\"support_status\":\"supported\"},{\"claim\":\"xngg1021's thread contributions are public-domain/open community input with zero proprietary claim\",\"evidence_type\":\"full_text\",\"source\":\"7428983637\",\"locator\":\"section III\",\"support_status\":\"supported\"}],\"generated_at\":\"$NOW\"}"

ark --action register-artifact --artifact-id "xngg-axiomatic" --artifact-kind "evidence_receipt" \
  --locator "https://github.com/NousResearch/hermes-agent/issues/143379#issuecomment-7381137630" \
  --payload-json "{\"schema_version\":\"1.0\",\"query\":\"How should the core and plugin be cut?\",\"identifiers\":{\"doi\":null,\"arxiv_id\":null,\"openalex_id\":null,\"pmid\":null},\"sources\":[{\"source\":\"xngg1021 comment 7381137630\",\"queried_at\":\"$NOW\",\"status\":\"ok\",\"coverage\":\"full body\"}],\"claims\":[{\"claim\":\"Lower-triangular DP1-DP5 cut: DP1-DP3 pure stdlib with zero runtime imports; DP4-DP5 thin host wiring\",\"evidence_type\":\"full_text\",\"source\":\"7381137630\",\"locator\":\"matrix and rationale\",\"support_status\":\"supported\"},{\"claim\":\"Dual-track landing: surgical core PRs plus plugin-catalog for heavier planes\",\"evidence_type\":\"full_text\",\"source\":\"7381137630\",\"locator\":\"rationale 1\",\"support_status\":\"supported\"}],\"generated_at\":\"$NOW\"}"

ark --action register-artifact --artifact-id "xngg-finale-section-2" --artifact-kind "evidence_receipt" \
  --locator "https://github.com/NousResearch/hermes-agent/issues/143379#issuecomment-7442867660" \
  --payload-json "{\"schema_version\":\"1.0\",\"query\":\"What does section 2 say, from its heading through the closing wish?\",\"identifiers\":{\"doi\":null,\"arxiv_id\":null,\"openalex_id\":null,\"pmid\":null},\"sources\":[{\"source\":\"xngg1021 finale comment 7442867660 section 2\",\"queried_at\":\"$NOW\",\"status\":\"ok\",\"coverage\":\"section 2 verbatim; section 1 and preamble excluded\"}],\"claims\":[{\"claim\":\"Drop the illusion and take full ownership of your own stack; Q1 no, Q2 plugin-first, Q3 stop; closing wish is production relief for real people\",\"evidence_type\":\"full_text\",\"source\":\"7442867660\",\"locator\":\"section 2\",\"support_status\":\"supported\"}],\"generated_at\":\"$NOW\"}"

ark --action register-artifact --artifact-id "ack-7443644943" --artifact-kind "evidence_receipt" \
  --locator "https://github.com/NousResearch/hermes-agent/issues/143379#issuecomment-7443644943" \
  --payload-json "{\"schema_version\":\"1.0\",\"query\":\"What did we promise in reply?\",\"identifiers\":{\"doi\":null,\"arxiv_id\":null,\"openalex_id\":null,\"pmid\":null},\"sources\":[{\"source\":\"our acknowledgment comment 7443644943\",\"queried_at\":\"$NOW\",\"status\":\"ok\",\"coverage\":\"full body\"}],\"claims\":[{\"claim\":\"the measured answer comes back after family time\",\"evidence_type\":\"full_text\",\"source\":\"7443644943\",\"locator\":\"body\",\"support_status\":\"supported\"}],\"generated_at\":\"$NOW\"}"

ark --action register-artifact --artifact-id "read-kit-receipt" --artifact-kind "computation_artifact" \
  --locator "$(resolve kernel/read-kit-receipt.json)" \
  --payload-json "{\"expression\":\"sha256 of the read kit's four-variant envelope receipt\",\"result\":\"$(sha "$(resolve kernel/read-kit-receipt.json)")\",\"verified\":true,\"backend\":\"sha256sum\",\"inputs\":{\"envelope\":\"GREEN-GREEN-GREEN-RED CONFIRMED\"}}"

ark --action register-artifact --artifact-id "section-2-source" --artifact-kind "computation_artifact" \
  --locator "$(resolve kernel/evidence/section-2.md)" \
  --payload-json "{\"expression\":\"sha256 of section 2 verbatim\",\"result\":\"$(sha "$(resolve kernel/evidence/section-2.md)")\",\"verified\":true,\"backend\":\"sha256sum\",\"inputs\":{\"scope\":\"section 2 only\"}}"

ark --action register-artifact --artifact-id "entropy-chart" --artifact-kind "computation_artifact" \
  --locator "$(resolve kernel/evidence/hermes_upstream_entropy_and_backlog_20261205.png)" \
  --payload-json "{\"expression\":\"sha256 of the captured growth/backlog/churn chart\",\"result\":\"$(sha "$(resolve kernel/evidence/hermes_upstream_entropy_and_backlog_20261205.png)")\",\"verified\":true,\"backend\":\"sha256sum\",\"inputs\":{\"dimensions\":\"1720x2280\"}}"

# --- byte-pinned strategy, stack, rig, and verification artifacts ---
for spec in \
  "strategy-md:STRATEGY.md" "stack-md:STACK.md" "rig-md:RIG.md" "plan-md:PLAN.md" \
  "track-b-doc:TRACK-B-KVNLOO.md" \
  "chain-lessons:CHAIN-LESSONS.md" "lifecycle-md:LIFECYCLE.md" \
  "bot-watch:bot/backlog_watch.py" "bot-record:bot/record_digest.py" \
  "bot-readme:bot/README.md" "bot-state:bot/state.json" \
  "bot-digest:bot/outbox/latest.json" "bot-digest-md:bot/outbox/latest.md" \
  "bot-card:bot/receipts/latest-card.json" \
  "bot-workflow:.github/workflows/backlog-watch.yml" \
  "answer-md:ANSWER.md" "readme-md:README.md" "navigation-md:NAVIGATION.md" \
  "index-html:index.html" "run-record-md:run-record.md" "capture-md:capture.md" \
  "worker-artifact:workers/worker-1/artifact.md" "worker-summary:workers/worker-1/summary.md" \
  "analysis-spine:analysis/spine-and-governance.md" "analysis-red-team:analysis/red-team.md" \
  "analysis-instruments:analysis/instruments-and-generation.md" "analysis-holds:analysis/holds.md" \
  "render-site:render_site.py" "validation-txt:validation.txt" \
  "proto-readme:proto/README.md" "proto-authority:proto/fams/authority.py" \
  "proto-index:proto/fams/index.py" "proto-retrieval:proto/fams/retrieval.py" \
  "proto-guard:proto/fams/guard.py" \
  "proto-host:proto/fams/host.py" \
  "proto-derived:proto/fams/derived.py" \
  "proto-concurrency:proto/fams/concurrency.py" \
  "proto-test:proto/test_proto.py" "proto-bench:proto/bench_index.py" \
  "verify-proto-tests:verification/proto-tests.log" \
  "verify-index-bench:verification/index-benchmark.json" \
  "verify-plugin-tests:verification/plugin-tests.log" \
  "verify-plugin-validate:verification/plugin-validate.json" \
  "verify-plugin-install:verification/plugin-install.log" \
  "verify-plugin-enable:verification/plugin-install-enable.log" \
  "verify-plugin-doctor:verification/plugin-doctor-patched.log" \
  "verify-e8-battery:verification/e8-battery-receipts.json" \
  "verify-e8-canonical:verification/e8-fix-receipts-canonical.json" \
  "verify-read-envelope:verification/read-restore-envelope.log" \
  "verify-read-instrument:verification/read-restore-instrument.log" \
  "verify-kgate:verification/k-recency-gate.log" \
  "verify-wasi-wasmedge:verification/wasi-wasmedge.log" \
  "verify-wasi-node:verification/wasi-node.log" \
  "verify-wasi-hello:verification/wasi-hello.log" \
  "verify-kernel-doctor:verification/kernel-doctor.json" \
  "verify-pin34:verification/pin-34-reverify.json" \
  "verify-fleet:verification/fleet-battery-20261203.md" \
  "verify-wasi-bench:verification/wasi-bench-20261205.md" \
  "verify-kernel-tests:verification/kernel-tests.log" \
  "verify-compression-tests:verification/compression-eval-tests.log" \
  "verify-mech-whole:verification/mechanism-whole-lab-validate.log" \
  "verify-mech-repo:verification/mechanism-validate-repository.log" \
  "verify-native-kit:verification/native-windows/kit-native-windows-wsl.log" \
  "verify-native-battery:verification/native-windows/attack-battery.log" \
  "verify-native-run:verification/native-windows/run.json" \
  "verify-native-log:verification/native-windows/run-47618115020.log" \
  "evidence-1204:evidence/xngg-1204-strategy.md" \
  "evidence-1205:evidence/xngg-1205-stack.md" \
  "evidence-axiomatic:evidence/xngg-axiomatic.md" \
  "evidence-finale:evidence/xngg-finale-7442867660.md" \
  ; do
  aid="${spec%%:*}"; file="${spec#*:}"
  loc="$(resolve "$file")"
  ark --action register-artifact --artifact-id "$aid" --artifact-kind "computation_artifact" \
    --locator "$loc" \
    --payload-json "{\"expression\":\"sha256 of $file\",\"result\":\"$(sha "$loc")\",\"verified\":true,\"backend\":\"sha256sum\",\"inputs\":{}}"
done

# --- claims ---
ark --action add-claim --claim-id "S1" --claim-type "empirical" --locator "https://github.com/NousResearch/hermes-agent/issues/143379#issuecomment-7421343736" --stance supports \
  --text "Queue physics and the flat-file ceiling require a small core ask and a separate harness-neutral substrate." \
  --artifact-id "xngg-1204-strategy"
ark --action add-claim --claim-id "S2" --claim-type "empirical" --locator "https://github.com/NousResearch/hermes-agent/issues/143379#issuecomment-7381137630" --stance supports \
  --text "DP1-DP3 must be pure stdlib with zero runtime imports; DP4-DP5 are thin host wiring; the same bytes run cold and under WASI." \
  --artifact-id "xngg-axiomatic"
ark --action add-claim --claim-id "S3" --claim-type "empirical" --locator "https://github.com/NousResearch/hermes-agent/issues/143379#issuecomment-7421343736" --stance supports \
  --text "Failure memory needs indexed retrieval, failure-time pre-action enforcement, origin authority, and durable revocation; post-hoc-only reflection fails." \
  --artifact-id "xngg-1204-strategy"
ark --action add-claim --claim-id "S4" --claim-type "empirical" --locator "$(resolve verification/plugin-tests.log)" --stance supports \
  --text "The rig's instruments ran: plugin 47/47, validate 0 warnings, E8 0/8 + 82 tests, read-restore 9e45b168/4fa0d60a, K-gate FAIL f4b47c10, WASI 7/7 under WasmEdge and Node, pin 34/34, kernel doctor ready." \
  --artifact-id "verify-plugin-tests"
ark --action add-claim --claim-id "S5" --claim-type "decision" --locator "$(resolve STRATEGY.md)" --stance supports \
  --text "Adopt the dual-track + fresh-repo strategy: core floor, plugin bridge, Failure-as-Memory + Governed State, field/bench; the comment is downstream." \
  --artifact-id "strategy-md"
ark --action add-claim --claim-id "S6" --claim-type "decision" --locator "$(resolve STACK.md)" --stance supports \
  --text "Adopt the DP1-DP5 lower-triangular stack: RootLock, Origin+Tombstone, PureStub, CompactionHook/pre-action guard, ThinGlue adapters." \
  --artifact-id "stack-md"
ark --action add-claim --claim-id "S7" --claim-type "identity" --locator "$(resolve run-record.md)" --stance supports \
  --text "The strategy, stack, rig evidence, plan, answer, run record, analysis, renderer, evidence pack and verification logs are byte-identified by the sha256 values registered in this ledger." \
  --artifact-id "run-record-md"
ark --action add-claim --claim-id "S8" --claim-type "question" --locator "$(resolve STRATEGY.md)" --stance supports \
  --text "Open rows stay UNKNOWN: final repo name/license/governance, indexed store choice, 46-session corpus availability, plugin install/CI, atomic-write callback, Windows WASI gaps." \
  --artifact-id "strategy-md"
ark --action add-claim --claim-id "S9" --claim-type "decision" --locator "$(resolve run-record.md)" --stance supports \
  --text "All 40 mechanisms fired on the real strategy/stack work with observable evidence; none optional, none absent." \
  --artifact-id "run-record-md"
ark --action add-claim --claim-id "S10" --claim-type "decision" --locator "$(resolve TRACK-B-KVNLOO.md)" --stance supports \
  --text "Fold kvnloo/hermes-memory-chain@5422589029 port/v0.1 as the Track B reference adapter; no parallel plugin; the fresh repo adds the failure-origin/provenance substrate." \
  --artifact-id "track-b-doc"
ark --action add-claim --claim-id "S11" --claim-type "empirical" --locator "$(resolve verification/proto-tests.log)" --stance supports \
  --text "DP1-DP3 probe: chain_core imported as a dependency from memory-chain/; the probe suite passes for tombstones, FTS5 failure index, budgeted reads, and stubs." \
  --artifact-id "verify-proto-tests"
ark --action add-claim --claim-id "S12" --claim-type "empirical" --locator "$(resolve verification/index-benchmark.json)" --stance supports \
  --text "Indexed-store probe: FTS5 p50 0.036 ms vs flat 0.3215 ms on 5,000 synthetic rows; informs, does not decide." \
  --artifact-id "verify-index-bench"
ark --action add-claim --claim-id "S13" --claim-type "empirical" --locator "$(resolve verification/kernel-tests.log)" --stance supports \
  --text "Kernel suite: 352 passed with the research extras; without them two pdf-readiness tests fail on the missing optional dependency." \
  --artifact-id "verify-kernel-tests"
ark --action add-claim --claim-id "S14" --claim-type "empirical" --locator "$(resolve verification/compression-eval-tests.log)" --stance supports \
  --text "Compression-eval tracked suite: 33 passed; the untracked high-density fixture has a maintainer-handle PII hit and is excluded until scrubbed." \
  --artifact-id "verify-compression-tests"
ark --action add-claim --claim-id "S15" --claim-type "empirical" --locator "$(resolve verification/mechanism-whole-lab-validate.log)" --stance supports \
  --text "Mechanism whole-lab run validator PASS; the repo-wide validator flags background-review-72269-20261205 missing worker files (local run state, not a clean-repo failure)." \
  --artifact-id "verify-mech-whole"
ark --action add-claim --claim-id "S16" --claim-type "empirical" --locator "$(resolve verification/native-windows/kit-native-windows-wsl.log)" --stance supports \
  --text "Native Windows host seat-win-wsl2 via WSL2 seat-win-wsl2: KITTED, 400 files, read-restore 9ae32fde ALL PASS, attack battery 14/14, SEAT_RECEIPT 9bf2a76c; wasirun-node CASE-TABLE-FAIL is the named Windows-stratum gap." \
  --artifact-id "verify-native-kit"
ark --action add-claim --claim-id "S17" --claim-type "empirical" --locator "$(resolve verification/proto-tests.log)" --stance supports \
  --text "Pre-action guard probe: prior failure warns with the fix, tombstoned ref blocks, revocation survives a simulated summary re-insert, cross-card occurrences share one failure; covered in the 18/18 suite." \
  --artifact-id "verify-proto-tests"
ark --action add-claim --claim-id "S18" --claim-type "empirical" --locator "$(resolve verification/plugin-doctor-patched.log)" --stance supports \
  --text "Plugin install path works and enables by name; repo-root plugin.yaml warning and doctor id-lookup miss are packaging rows; doctor by path with the seam on PYTHONPATH passes 5 hooks." \
  --artifact-id "verify-plugin-doctor"
ark --action add-claim --claim-id "S19" --claim-type "empirical" --locator "$(resolve verification/proto-tests.log)" --stance supports \
  --text "Atomic-write callback probe: doc writes use the host callback with no host runtime import; threats block, no scanner fails closed, allow_unscanned is explicit; covered in the 18/18 suite." \
  --artifact-id "verify-proto-tests"
ark --action add-claim --claim-id "S20" --claim-type "empirical" --locator "$(resolve CHAIN-LESSONS.md)" --stance supports \
  --text "Chain lessons folded into the stack: pre-action governance, derived-artifact revocation, lifecycle cost account, metamorphic admission, concurrency anomalies, delivery-not-storage, trust ladder, temporal-form evidence." \
  --artifact-id "chain-lessons"
ark --action add-claim --claim-id "S21" --claim-type "empirical" --locator "$(resolve verification/proto-tests.log)" --stance supports \
  --text "Chain probes: 18/18 tests; derived-artifact sweep flags summaries/embeddings/profiles; stale-generation, phantom-tool and reorder guards; FTS5 matches a trusted flat scan under differential, reversed-order, and round-trip admission." \
  --artifact-id "verify-proto-tests"
ark --action add-claim --claim-id "S22" --claim-type "empirical" --locator "$(resolve bot/outbox/latest.json)" --stance supports \
  --text "Backlog watchdog: baseline 59 items, ETag 304 silence in 2.3s, forced event replay 1 change then silent; CI runs 47624039879 + 47624092407 success with no commits and no issue comments; private issue #1 assigned; upstream read-only." \
  --artifact-id "bot-digest"
ark --action add-claim --claim-id "S23" --claim-type "empirical" --locator "$(resolve bot/receipts/latest-card.json)" --stance supports \
  --text "Verification card: 40/40 mechanisms fired, kernel CEG valid, decisions valid; digest d48e6aabcde8 carries the card and instrument receipts." \
  --artifact-id "bot-card"

# --- links (acyclic) ---
ark --action link-claims --claim-id "S5" --target-claim-id "S1" --relation "depends_on"
ark --action link-claims --claim-id "S5" --target-claim-id "S2" --relation "depends_on"
ark --action link-claims --claim-id "S5" --target-claim-id "S3" --relation "depends_on"
ark --action link-claims --claim-id "S5" --target-claim-id "S4" --relation "depends_on"
ark --action link-claims --claim-id "S6" --target-claim-id "S5" --relation "depends_on"
ark --action link-claims --claim-id "S7" --target-claim-id "S6" --relation "depends_on"
ark --action link-claims --claim-id "S8" --target-claim-id "S7" --relation "depends_on"
ark --action link-claims --claim-id "S9" --target-claim-id "S7" --relation "depends_on"
ark --action link-claims --claim-id "S10" --target-claim-id "S6" --relation "depends_on"
ark --action link-claims --claim-id "S11" --target-claim-id "S10" --relation "depends_on"
ark --action link-claims --claim-id "S12" --target-claim-id "S11" --relation "depends_on"
ark --action link-claims --claim-id "S13" --target-claim-id "S4" --relation "depends_on"
ark --action link-claims --claim-id "S14" --target-claim-id "S4" --relation "depends_on"
ark --action link-claims --claim-id "S15" --target-claim-id "S4" --relation "depends_on"
ark --action link-claims --claim-id "S16" --target-claim-id "S4" --relation "depends_on"
ark --action link-claims --claim-id "S17" --target-claim-id "S11" --relation "depends_on"
ark --action link-claims --claim-id "S18" --target-claim-id "S10" --relation "depends_on"
ark --action link-claims --claim-id "S19" --target-claim-id "S11" --relation "depends_on"
ark --action link-claims --claim-id "S20" --target-claim-id "S6" --relation "depends_on"
ark --action link-claims --claim-id "S21" --target-claim-id "S20" --relation "depends_on"
ark --action link-claims --claim-id "S22" --target-claim-id "S5" --relation "depends_on"
ark --action link-claims --claim-id "S23" --target-claim-id "S22" --relation "depends_on"

# --- decision ledger (pre-registered) ---
ark --action record-decision --decision-id "d0" --title "Explore the rig-grounded strategy" \
  --rationale "The thread supplies the ingredients; the rig supplies the receipts; the comment is downstream." \
  --status "active" --verdict "positive"
ark --action record-decision --decision-id "d1" --basis-decision-id "d0" \
  --title "Track A: core safety floor + minimal seam" \
  --rationale "#141876 + #121 + #118 keep the core ask small; local pin + git am until merge." \
  --status "active" --verdict "positive"
ark --action record-decision --decision-id "d2" --basis-decision-id "d0" \
  --title "Track B: harden the plugin route" \
  --rationale "kvnloo/hermes-memory-chain port/v0.1 is the reference adapter; CI, install, atomic-write callback next." \
  --status "active" --verdict "positive"
ark --action record-decision --decision-id "d3" --basis-decision-id "d0" \
  --title "Track C: fresh Failure-as-Memory + Governed State repo" \
  --rationale "Indexed schema, failure-origin ledger, origin authority, tombstones, pre-action guards; harness-neutral." \
  --status "active" --verdict "positive"
ark --action record-decision --decision-id "d4" --basis-decision-id "d0" \
  --title "Comment-first strategy" \
  --rationale "Drafting the reply before the strategy and receipts produced four rejected attempts; the comment is a readout." \
  --is-negative-result --artifact-id "run-record-md" --status "active" --verdict "negative"
ark --action record-decision --decision-id "d5" --basis-decision-id "d0" \
  --title "Rig-grounded strategy + stack plan with real verification" \
  --rationale "Load the thread's ingredients and the rig's records; run the instruments; every claim carries a receipt." \
  --status "active" --verdict "positive"
ark --action transition-decision --decision-id "d4" --status "pruned" --reason "superseded" --superseded-by "d5"
ark --action record-decision --decision-id "d7" --basis-decision-id "d0" \
  --title "A separate bigger elephant as the deliverable" \
  --rationale "The operator's correction: there is no second, bigger elephant; the called-out elephant is the big one." \
  --is-negative-result --artifact-id "run-record-md" --status "active" --verdict "negative"
ark --action transition-decision --decision-id "d7" --status "pruned" --reason "superseded" --superseded-by "d5"
ark --action record-decision --decision-id "d8" --basis-decision-id "d0" \
  --title "A fixed K=10 recency gate" \
  --rationale "Measured FAIL (f4b47c10, 13,200 rows); the fixed-K line is retired." \
  --is-negative-result --artifact-id "verify-kgate" --status "active" --verdict "negative"
ark --action transition-decision --decision-id "d8" --status "pruned" --reason "superseded" --superseded-by "d5"
ark --action record-decision --decision-id "d6" --basis-decision-id "d5" \
  --title "Write the comment only after the receipts, on the pair's word" \
  --rationale "The comment is a readout of the strategy and verification, not a substitute." \
  --status "active" --verdict "positive"
ark --action record-decision --decision-id "d9" --basis-decision-id "d5" \
  --title "Fold kvnloo/hermes-memory-chain@5422589029 port/v0.1 as the Track B reference adapter" \
  --rationale "xngg1021's kudos names this repo; 47 tests and 0 validate warnings on this host; no parallel plugin; the fresh repo adds the substrate." \
  --status "active" --verdict "positive"
ark --action record-decision --decision-id "d10" --basis-decision-id "d5" \
  --title "DP1-DP3 dependency probe passed" \
  --rationale "chain_core imported from memory-chain/; the probe suite passes for tombstones, FTS5 failure index, budgeted reads, and stubs (see verification/proto-tests.log)." \
  --status "active" --verdict "positive"
ark --action record-decision --decision-id "d11" --basis-decision-id "d5" \
  --title "Indexed-store probe: FTS5 leads on the synthetic benchmark" \
  --rationale "FTS5 p50 0.036 ms vs flat 0.3215 ms on 5,000 rows; informs, does not decide; SQLite WAL + FTS5 remains the candidate." \
  --status "active" --verdict "positive"
ark --action record-decision --decision-id "d12" --basis-decision-id "d0" \
  --title "Untracked fixtures as public-safe evidence" \
  --rationale "The untracked high-density fixture contains a maintainer-handle PII hit; it is excluded until scrubbed." \
  --is-negative-result --artifact-id "verify-compression-tests" --status "active" --verdict "negative"
ark --action transition-decision --decision-id "d12" --status "pruned" --reason "superseded" --superseded-by "d5"
ark --action record-decision --decision-id "d13" --basis-decision-id "d5" \
  --title "Toolchain findings logged and bounded" \
  --rationale "Kernel 352 passed with research extras; compression tracked 33/33; mechanism whole-lab PASS; local-state gaps named, not hidden." \
  --status "active" --verdict "positive"
ark --action record-decision --decision-id "d14" --basis-decision-id "d5" \
  --title "Native Windows seat verified via WSL2 on seat-win-wsl2" \
  --rationale "KITTED, 400 files, read-restore 9ae32fde ALL PASS, attack battery 14/14, SEAT_RECEIPT 9bf2a76c; wasirun-node CASE-TABLE-FAIL stays a named gap." \
  --status "active" --verdict "positive"
ark --action record-decision --decision-id "d15" --basis-decision-id "d5" \
  --title "Pre-action guard probe passed" \
  --rationale "Prior failure warns with the fix, tombstoned ref blocks, revocation survives a simulated summary re-insert, cross-card occurrences share one failure; covered in the 18/18 suite." \
  --status "active" --verdict "positive"
ark --action record-decision --decision-id "d16" --basis-decision-id "d5" \
  --title "Plugin install verified; packaging rows named" \
  --rationale "Install + enable work; repo-root manifest warning and doctor id-lookup miss are kvnloo-repo rows; doctor by path passes with the seam on PYTHONPATH." \
  --status "active" --verdict "positive"
ark --action record-decision --decision-id "d17" --basis-decision-id "d5" \
  --title "Atomic-write callback probe passed" \
  --rationale "Doc writes use a host callback with no host runtime import; threats block; no scanner fails closed; allow_unscanned is explicit; covered in the 18/18 suite." \
  --status "active" --verdict "positive"
ark --action record-decision --decision-id "d18" --basis-decision-id "d5" \
  --title "Chain lessons folded into the stack and probes" \
  --rationale "Derived-artifact revocation, lifecycle cost account, metamorphic admission, concurrency anomalies, and pre-action governance now have artifacts and tests." \
  --status "active" --verdict "positive"
ark --action record-decision --decision-id "d19" --basis-decision-id "d5" \
  --title "Chain probes passed" \
  --rationale "18/18 tests: derived sweep, stale-generation, phantom-tool, reorder, and differential/metamorphic/round-trip admission." \
  --status "active" --verdict "positive"
ark --action record-decision --decision-id "d20" --basis-decision-id "d5" \
  --title "Human-gated backlog watchdog live" \
  --rationale "ETag events poll upstream read-only; rig instruments and kernel receipts on change; private issue #1 is the human gate; full seat battery dispatch is human-approved; two CI runs completed with no commits and no issue noise." \
  --status "active" --verdict "positive"
ark --action record-decision --decision-id "d21" --basis-decision-id "d5" \
  --title "Verification card wired into the watchdog" \
  --rationale "Each digest carries 40/40 composition, kernel CEG/decision verdicts, and instrument receipts; the human gate sees the evidence with the change." \
  --status "active" --verdict "positive"

# --- export + validate ---
ark --action export-ceg --output "$DIR/elephant-ceg.json"
ark --action validate-ceg > "$DIR/elephant-ceg-validation.json"
ark --action export-decisions --output "$DIR/elephant-decisions.json"
ark --action validate-decisions > "$DIR/elephant-decisions-validation.json"

python3 - "$work" "$ref" <<'PYTHON'
import json, pathlib, sys
work, revision = pathlib.Path(sys.argv[1]), sys.argv[2]
sources = dict(line.split("\t", 1) for line in (work / "source-digests.tsv").read_text().splitlines())
graph = json.loads((work / "elephant-ceg.json").read_bytes())
for anchor in graph["evidence_anchors"]:
    locator = anchor["locator"]
    if locator.startswith("https://github.com/"):
        continue
    commit, sep, path = locator.partition(":")
    if not sep or commit != revision or path not in sources:
        raise ValueError(f"unbound historical anchor: {locator}")
(work / "elephant-sources.json").write_text(json.dumps({"ops_commit": revision, "sha256": sources},
                                                       sort_keys=True, indent=2) + "\n")
PYTHON
python3 "$ROOT/kernel/exports.py" "$work"
for file in elephant-ceg.json elephant-decisions.json elephant-ceg-validation.json elephant-decisions-validation.json elephant-sources.json; do
  mv "$work/$file" "$out/$file"
done
