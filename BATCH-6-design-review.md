# Batch 6: independent design review

Working draft for asynchronous review · 2026-12-12 UTC · 25 upstream issues

## Where to start

1. **Review existing code before commissioning new work.** Start with the staged-write API (#158426); the voice and CLI requests (#160867 and #160869) need the same decision operation but different client tests. The provenance fork (#162479) and Runs API commit (#163104) also give reviewers concrete implementations to inspect.
2. **Give the host only the decisions a plugin cannot make.** A provider can choose how to use a turn’s origin (#163929), but only the producer can attest to it. A plugin can reject a proposed compression (#165091), but only the host can do so before changing native state.
3. **Keep uncertain defaults reversible.** Compact notation (#157065) needs a semantic recall comparison. Verbatim history (#162999) needs a test where abandoning an earlier plan is correct. Neither experiment warrants a default change yet.

## Scope and evidence

The [corrected batch](https://github.com/c0wb0yp0tat0/the-elephant/issues/6#issuecomment-7471387688) contains 203 packets. The design-gate IDs in [issue #6](https://github.com/c0wb0yp0tat0/the-elephant/issues/6) match the [dated packet](https://github.com/c0wb0yp0tat0/the-elephant/blob/b34eed2717e17fbf51e87968af1ac65c4b917c0e/bot/batches/batch-20261207T040326Z.md) in order. All 25 resolved to upstream issues, all open at retrieval. This is the design queue, not the separate engineering checklist. Each issue title links to its original contributor and proposal. The recommendations below are independent of the batch classification.

This pass checked issue bodies, discussion comments and selected implementation links. Reports, measurements and tests cited by contributors are attributed evidence, not results reproduced here. “Next validation” names work still to do. No issue state, approval or implementation decision follows from this draft.

**Disposition counts:** Experiment: 4 · Review existing work: 3 · Provider first: 1 · Narrow core contract: 7 · Client first: 2 · Defer: 3 · Split: 5.

## Candidate decisions

### 01. [#157065 — [Feature]: default memory write style to compact machine-readable notation (lossless encoding of facts)](https://github.com/NousResearch/hermes-agent/issues/157065)

**Experiment.** Test compact notation as a profile option; keep prose as the default.

**Basis.** The proposed change is to writing guidance, not the store. Its example saves characters, but dropping subjects can change who a preference belongs to, especially when clauses contain exceptions.

**Next validation.** Blind-score compact and prose versions of the same multilingual facts for subject, negation and exception recovery. Compare tokens as well as characters; do not change the default if either accuracy or human editability falls.

**Limit.** The claimed space saving comes from examples, not a paired recall benchmark.

### 02. [#158426 — [Feature]: Public API for the write-approval queue (Desktop review plugin)](https://github.com/NousResearch/hermes-agent/issues/158426)

**Review existing work.** Review the public queue operations in PR #158550 before designing a Desktop-specific API; leave the visual diff in the plugin.

**Basis.** The plugin author names private imports for claiming and applying writes. The field report adds stale and malformed records: displaying a diff is not sufficient if its target changed before approval. [Thread update 1](https://github.com/NousResearch/hermes-agent/issues/158426#issuecomment-7065225697) · [feat(write-approval): one decision path and a public review API for staged writes](https://github.com/NousResearch/hermes-agent/pull/158550)

**Next validation.** Compare CLI and plugin decisions on the same disposable queue: one stale item, one malformed item and one valid item. Require a visible conflict or diagnostic for the first two, and exactly one application of the third.

**Limit.** The historical backlog is not a current-build test, and an open API PR does not establish coverage of partial approvals.

### 03. [#158921 — [Feature]: let OpenViking memory peers be scoped per person instead of per channel (peer_scope / peer_aliases)](https://github.com/NousResearch/hermes-agent/issues/158921)

**Provider first.** Keep sender isolation by default. Pilot explicit, operator-managed aliases inside OpenViking, without migrating existing records.

**Basis.** The provider chooses the peer at write time. Widening its read scope makes more peers searchable but does not reunite a single person's future writes.

**Next validation.** Map two verified channel identities to one test peer; leave a third unmapped. Check both read and write destinations, then revoke one alias. Old records must not silently move or become visible to the third identity.

**Limit.** The report concerns one multi-channel operator. A fixed peer safe for that deployment may mix different people on a shared gateway.

### 04. [#159435 — feat(webhook): per-route external memory provider mode (off|tools|full)](https://github.com/NousResearch/hermes-agent/issues/159435)

**Narrow core contract.** Carry an operator-set external-memory mode on the webhook route. Reuse the existing mode rather than making each provider recognize alerts.

**Basis.** The report distinguishes running an agent from retaining its traffic: deliver-only skips the investigation too. A route can supply that distinction before the agent is built.

**Next validation.** Send identical fixtures down two routes sharing one provider. In off mode require a normal agent response with no external recall or writes; in tools mode check explicit tool access but no automatic sync; compare the unchanged default.

**Limit.** The alert-to-chat imbalance is one deployment's observation. It does not establish an appropriate default for all routes.

### 05. [#160124 — Public per-turn scope for plugins (owner vs guest, reader audience)](https://github.com/NousResearch/hermes-agent/issues/160124)

**Narrow core contract.** Expose host-authenticated turn scope read-only. Defer guest-callable tools to a separate authorization review.

**Basis.** A gateway-wide flag cannot distinguish two simultaneous audiences. A catalog entry or plugin's own owner guess is not an authority for releasing private memory.

**Next validation.** Interleave an owner DM and a group turn in one process, then run a background callback with no binding. Check the audience at each read and write; an unbound callback must not inherit the owner.

**Limit.** The author cites downstream deployments. A boolean owner flag alone does not describe every group audience or delegated caller.

### 06. [#160867 — Approve staged skill and memory writes during live voice conversations](https://github.com/NousResearch/hermes-agent/issues/160867)

**Client first.** Pilot an in-call approval card on the shared queue API; treat spoken confirmation as optional until the client can identify the pending item and the operator.

**Basis.** The skill case was observed in voice; memory is an acceptance case only. Reusing the queue does not itself solve reviewing two similar changes without leaving a call. [feat(write-approval): one decision path and a public review API for staged writes](https://github.com/NousResearch/hermes-agent/pull/158550)

**Next validation.** Stage two similar writes in a disposable profile. Select one during a call, change its contents before confirmation, then reconnect. Require a fresh review and no double application; repeat with a memory write.

**Limit.** The report does not establish voice authentication or demonstrate an end-to-end memory approval.

### 07. [#160869 — [Feature]: Approve staged skill/memory writes without leaving the conversation (CLI subcommand + in-turn owner prompt)](https://github.com/NousResearch/hermes-agent/issues/160869)

**Client first.** Start with profile-scoped CLI inspection and a decision by explicit ID. Build any in-turn owner prompt on the same operation as #158426, not an agent-callable approval tool.

**Basis.** Unlike the voice case, a second shell can resolve a pending item while a TUI turn continues. This solves a useful part of the request without deciding speech UX. [feat(write-approval): one decision path and a public review API for staged writes](https://github.com/NousResearch/hermes-agent/pull/158550)

**Next validation.** Run two shells on different disposable profiles. Inspect a staged diff while a turn is active, resolve it from the correct shell and repeat the decision. Expect one receipt, no cross-profile effect and no model-granted approval.

**Limit.** The reported backlog and private wrapper show demand; they do not establish a supported CLI contract.

### 08. [#160957 — Structured improvement memory for harness edits — predicted-versus-observed outcomes under a stable root cause](https://github.com/NousResearch/hermes-agent/issues/160957)

**Experiment.** Keep the edit-attempt ledger in the optimizer, outside user memory. Record the prediction before evaluation and retain misses as well as wins.

**Basis.** The proposal separates the model proposing edits from the policy being evaluated. That makes a past result interpretable when either changes; it does not by itself improve future edits.

**Next validation.** Freeze a benign benchmark and compare later rounds with and without the ledger under an equal token budget. Check whether rejected edits recur less often on held-out tasks, not just whether the records are complete.

**Limit.** The author says the work is staged locally and unapplied. No optimizer gain in Hermes was demonstrated.

### 09. [#162479 — Expose trusted per-span provenance for compaction carriers in session.transcript](https://github.com/NousResearch/hermes-agent/issues/162479)

**Review existing work.** Review the rebased fork PR #6 rather than starting a second format. Require producer-owned span attribution before a consumer treats a mixed row as synthetic.

**Basis.** A carrier can hold a real user request alongside a summary. A whole-row flag loses the distinction precisely when a downstream reader must honor a human stop. [Thread update 1](https://github.com/NousResearch/hermes-agent/issues/162479#issuecomment-7359411359) · [Thread update 2](https://github.com/NousResearch/hermes-agent/issues/162479#issuecomment-7408962159) · [feat(transcript): producer-owned per-span provenance for compaction carriers](https://github.com/mwatz122/hermes-agent/pull/6)

**Next validation.** Round-trip a mixed carrier through persistence, resume and paginated transcript reads. Check that the human stop retains its source and an incomplete ledger yields unknown, never permission to continue.

**Limit.** The public fork identifies a candidate, not upstream adoption. Its reported checks were not rerun here.

### 10. [#162624 — Erasing a message should also rebuild the compression summary that absorbed it](https://github.com/NousResearch/hermes-agent/issues/162624)

**Narrow core contract.** Make affected summaries ineligible for prompt reuse as soon as a forget request is accepted. Batch regeneration at the next prompt build.

**Basis.** The provider cannot invalidate a host-owned summary. The follow-up explains that separate rebuilds can repeatedly invalidate the same prompt prefix; batching helps only if stale text is withheld meanwhile. [Thread update 1](https://github.com/NousResearch/hermes-agent/issues/162624#issuecomment-7554049936)

**Next validation.** Use distinct synthetic markers across two generations of summaries. Forget both before the next turn, force rebuild failure once, then resume. No emitted prompt may contain the erased markers; inspect how many rebuilds ran.

**Limit.** This would bound future host prompts, not establish deletion from backups, remote services or every paraphrase.

### 11. [#162762 — [Feature]: Cross-Device Memory Sync (Work/Home Continuity)](https://github.com/NousResearch/hermes-agent/issues/162762)

**Defer.** Do not design full work/home sync yet. Ask for an opt-in transfer of one named memory collection before syncing sessions or private workspaces.

**Basis.** The request combines memory continuity with resuming tasks, but offers controls only at a high level. These require different data and different permissions.

**Next validation.** Using two dummy devices, agree on the shared fields and exercise concurrent edits, offline deletion and revocation. Only proceed if a returning device cannot resurrect deleted data or send an excluded work record.

**Limit.** No protocol, storage owner or conflict rule is specified. The product comparison supplies no compatibility evidence.

### 12. [#162999 — Compaction: keep the agent's own prose verbatim so decided plans survive (opt-in context engine + continuity eval)](https://github.com/NousResearch/hermes-agent/issues/162999)

**Experiment.** A/B the verbatim assistant-history engine as an opt-in plugin. Score correct changes of plan as well as continuity.

**Basis.** The cited result concerns another harness. Preserving earlier prose may save a settled plan, but it can also preserve a conclusion after the tool evidence behind it was dropped.

**Next validation.** Replay matched Hermes sessions with both engines and equal budgets. Include tasks where the original plan is right and tasks where later evidence invalidates it; blind-score completion, stale-plan persistence and cost.

**Limit.** The external study and its figures are reported in the issue; neither a paper replication nor a Hermes benchmark was run here.

### 13. [#163104 — /v1/runs: answer a single-line /compress with the session's native compress mutation](https://github.com/NousResearch/hermes-agent/issues/163104)

**Review existing work.** Review the linked fork commit as a bounded API change. Keep native dispatch limited to the documented single-line command form.

**Basis.** The issue proposes using the existing revision-fenced session mutation rather than teaching the model to interpret commands. That preserves the session authority's refusal path. [Fork implementation commit](https://github.com/enckequity/hermes-agent/commit/8e4f6f8934bf6315ef14163a523ccd617fe71c3e)

**Next validation.** On a disposable Runs session test the exact command and alias, a multiline quotation and a stale revision. Only valid commands should skip model admission; refusal must leave the session unchanged.

**Limit.** The fork commit resolves, but its tests and compatibility with the current upstream head were not verified.

### 14. [#163212 — [Feature]: Plugin hooks needed to package a local-model integration as a plugin](https://github.com/NousResearch/hermes-agent/issues/163212)

**Split.** Keep controller and picker UX in the plugin. Evaluate a session-scoped model switch separately from context floors, turn preparation and error wording.

**Basis.** The five requests operate at different times. A late request hook cannot lower the budget already spent preparing tools, while a display-text override should not change recovery decisions.

**Next validation.** Prototype a plugin command that selects a ready model through the normal session switch. Check that a busy session refuses the switch. Measure the remaining preparation gap separately on a small-window model before requesting another hook.

**Limit.** One split-machine setup motivates all five hooks; it does not show that each needs a new public API.

### 15. [#163824 — [Feature]: post-build (memory-provider / context-engine) tools should follow the default deferral policy, and ignored `defer` names should warn](https://github.com/NousResearch/hermes-agent/issues/163824)

**Split.** Review named-tool deferral in PR #124055 first. Add a diagnostic for ineffective names before changing the default policy.

**Basis.** The reported token delta toggles the whole memory toolset, not just schema deferral. It establishes a cost worth investigating but not the savings from a new default. [fix(tools): defer memory-provider and context-engine tools named in tool_search.defer](https://github.com/NousResearch/hermes-agent/pull/124055)

**Next validation.** With the same provider and prompt, compare named deferral, default deferral and always-direct tools after final assembly. Count input tokens, warnings and successful discovery and execution of a rarely used tool.

**Limit.** One provider's call history cannot set the right direct-tool threshold for other providers.

### 16. [#163929 — [Feature]: Pass an explicit turn_origin to memory providers](https://github.com/NousResearch/hermes-agent/issues/163929)

**Narrow core contract.** Pass producer-owned origin through recall and ingestion hooks; preserve legacy signatures. Do not infer human authorship from missing metadata.

**Basis.** A thread participant reports identical hook payloads for a typed turn and an internal notice with the same text. A turn-wide label also cannot describe each entry in a mixed pre-compression batch. [Thread update 1](https://github.com/NousResearch/hermes-agent/issues/163929#issuecomment-7441082339)

**Next validation.** Replay that identical-text pair through recall, sync and pre-compression with an opted-in recording provider and a legacy one. Require distinct origins for the former and unchanged calls for the latter.

**Limit.** The linked reproduction is third-party evidence on specified revisions; provider retention behavior is still provider-specific.

### 17. [#164124 — Context compression: a content-policy-blocked summary should retry on the configured aux fallback chain, not silently degrade](https://github.com/NousResearch/hermes-agent/issues/164124)

**Split.** Expose degraded-summary status now. Do not treat a policy refusal as a transient stall or automatically forward the transcript to another provider.

**Basis.** The report says classification and logging already work. The user-facing failure is silent loss of summary quality; a fallback would also change who receives the conversation.

**Next validation.** Stub a policy refusal and a separate timeout. Verify the first produces a visible degraded result with no cross-provider transfer; verify the timeout follows only the operator's authorized recovery policy.

**Limit.** Provider logs from one profile do not establish the reason for each refusal or consent to a different processor.

### 18. [#164261 — [Feature]: Supported graceful local Gateway shutdown from a Desktop plugin](https://github.com/NousResearch/hermes-agent/issues/164261)

**Defer.** Request a native-host shutdown contract before exposing a Desktop plugin button. Completion must be observed outside the gateway that exits.

**Basis.** Disconnecting the renderer proves neither that buffered memory was handed off nor that another client stopped using the gateway.

**Next validation.** Use two local clients and one synthetic sub-threshold memory write. Require a named blocker or a durable handoff, no automatic restart after success, then a clean restart on the next ordinary launch.

**Limit.** The report targets a local Windows setup. Remote or shared gateway shutdown needs a separate ownership model.

### 19. [#164392 — [Feature]: Track when a session has read outside content, keep it through compression, and expose it to plugins and memory](https://github.com/NousResearch/hermes-agent/issues/164392)

**Experiment.** Pilot read-only, content-free exposure metadata. Treat missing coverage as unknown; leave approval policy to plugins.

**Basis.** Knowing a session read outside material is different from knowing who initiated a turn or whether a later write used that material. A session flag should not claim causation.

**Next validation.** Compare untouched and externally informed sessions through resume, compression and delegation. Inspect write metadata and retention: a child should retain the exposure signal without copying source text or sensitive addresses.

**Limit.** The proposed tool list is extensible, so an unmarked session cannot certify that every input was trusted.

### 20. [#164570 — [Feature]: let shell hooks and plugins start a fresh session with a handoff (context threshold / phase end), incl. Desktop/TUI](https://github.com/NousResearch/hermes-agent/issues/164570)

**Defer.** Prototype an owner-confirmed handoff first. Defer autonomous shell-hook rollover until client attachment and in-flight work have a single transfer rule.

**Basis.** A text injection stays in the original session. Opening a new session also changes where the next client input and outstanding work belong; a generated handoff note cannot make that decision.

**Next validation.** Trigger the same handoff twice with a pending tool result and a connected client. Require one successor, one delivery of the pending result and an explicit client switch; on failure the old session must remain usable.

**Limit.** The proposed shell, plugin and Desktop surfaces are separate changes. No cross-surface handoff was exercised here.

### 21. [#164748 — Local runtime: desktop reserve too small on a workstation laptop, and no way to request a smaller context window](https://github.com/NousResearch/hermes-agent/issues/164748)

**Split.** Honor a persistent per-model context ceiling in the server launch plan first. Calibrate desktop reserve as a separate hardware policy.

**Basis.** The reporter distinguishes reducing the agent's compressor window from shrinking the server's allocated cache. The latter is the change that could free GPU memory for the desktop.

**Next validation.** Verify the effective server window after restart and idle refit; compare free GPU memory and basic desktop responsiveness at two ceilings with the same resident applications.

**Limit.** The symptoms and memory samples come from one Windows ARM64 laptop. They do not establish a safe reserve for all GPUs or prove a single cause of the hangs.

### 22. [#164786 — feat(gateway): a working folder for hosted Group Chats (groups.context workspace)](https://github.com/NousResearch/hermes-agent/issues/164786)

**Narrow core contract.** Allow an owner-approved room workspace at a turn boundary; reuse the session move operation and recheck each member's access before loading project context.

**Basis.** A shell-only change of directory would leave context files, skills and provider scope behind. A room event records intent but should not grant rights on a second host.

**Next validation.** Change, omit and clear a workspace while a turn is active; compare cwd, trusted skills and provider scope on the current and next turn. A member lacking access should refuse the move without silently using another workspace.

**Limit.** The author describes local tests and use. This review did not run the multi-profile transport or validate path portability.

### 23. [#165090 — [Feature]: Raise or configure the four-job compression limit for concurrent sessions](https://github.com/NousResearch/hermes-agent/issues/165090)

**Split.** Keep saturation retryable and capacity bounded. Evaluate a configurable limit separately from PR #163713; do not adopt 50 as the default from the synthetic test.

**Basis.** Raising the cap moves the point of refusal; it cannot release a stuck worker. The related PR addresses recovery after refusal rather than increasing capacity. [fix(compression): treat pool_saturated admission refusal as a transient defer](https://github.com/NousResearch/hermes-agent/pull/163713)

**Next validation.** Sweep small caps with slow and healthy synthetic routes; track refusal, latency, cancellation and late commits. Before increasing a default, repeat against an authorized provider with known quotas.

**Limit.** The reported worker regression tests admission, not sustainable live-provider concurrency.

### 24. [#165091 — [Feature]: Public validation before a built-in compression candidate commits](https://github.com/NousResearch/hermes-agent/issues/165091)

**Narrow core contract.** Review one optional predicate before the native commit. Keep supersession checks ahead of it; document exactly which side effects refusal restores.

**Basis.** A thread participant reports that returning the old message list left the compression counter and previous summary changed. The author's follow-up accepts the narrower predicate and treats archive cleanup separately. [Thread update 1](https://github.com/NousResearch/hermes-agent/issues/165091#issuecomment-7461831745) · [Thread update 2](https://github.com/NousResearch/hermes-agent/issues/165091#issuecomment-7461882261) · [feat(context): add post_compress hook to ContextEngine](https://github.com/NousResearch/hermes-agent/pull/57461)

**Next validation.** Compare accepting, rejecting and superseded candidates. Check history identity, native counters and previous summary before and after; count archive files separately rather than promising a full disk rollback.

**Limit.** The probe in the thread stubbed the summary model. A post-compress transform is not evidence of pre-commit rollback.

### 25. [#165180 — [Feature]: Public config schema API for memory provider plugins](https://github.com/NousResearch/hermes-agent/issues/165180)

**Narrow core contract.** Publish a versioned, declarative provider-settings schema consumed by setup and Dashboard; keep setup internals private.

**Basis.** The issue names two private imports used to describe the same settings. A data contract can give both clients consistent defaults and validation without exporting their implementation.

**Next validation.** Register a minimal provider with a required field, a secret and an invalid default. Compare setup and Dashboard validation and redaction, then load a legacy provider that declares no schema.

**Limit.** The issue supplies no example plugin or compatibility matrix; the supported field types and migration policy still need agreement.
