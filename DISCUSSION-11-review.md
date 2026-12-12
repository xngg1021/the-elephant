Ryan — I’d keep the veto and receipt format shared, and leave each memory in charge of its own writes. The most useful result in [the seven-prototype study](https://github.com/c0wb0yp0tat0/the-elephant/discussions/11#discussioncomment-20252125) is the first failed composition: its checks stayed green even though it never called `chain_core`. That gives us a concrete acceptance test for the next design: removing either real engine must turn a named check red.

**What I could repeat locally.** On macOS arm64, Python 3.12.14 and SQLite 3.53.1, the [FAMS prototype suite](https://github.com/c0wb0yp0tat0/the-elephant/blob/1ea30bfb7baaa93eb759e6866c1107f3a4c550bd/proto/test_proto.py) passed 47/47 with [Kevin’s chain core](https://github.com/kvnloo/hermes-memory-chain/blob/54225890294f35b7a5c9e13372a192929689a9de/memory-chain/chain_core.py) on the import path. My separate controls found:

- **FAMS and doc-chain (v1/v2):** A changed traceback line still produced `warn`. After revocation, the same query returned `allow` with the stale match suppressed; explicitly naming the revoked ref returned `block`. Removing `@doc:note` refused further writes at the chain gate, but the file remained readable and appeared in `orphan_docs`. Losing an anchor and revoking a ref are different operations.
- **Mishap, unified, combined and Kevin’s hybrid (v3–v6):** The [study record](https://gist.github.com/c0wb0yp0tat0/b89bd146f4386fbd236ea65e6ec62296/6fabb8d9af5e1c11da6a940bd1a1c29f346320dd) reports 15/15 after replacing the stub, 10/10 plus the flywheel, 11/11 and 12/12, respectively. I did not replay these runs. On the later FAMS pin, five synthetic `card fired=None/40` lines differing only by a 40-hex digest yielded no stack keys. With payload dedup on, one was admitted; with it off, all five were. That supports the fallback, not a claim that a merged store beats both baselines.
- **Latch (v7 and its fold):** With cap 2, a third eligible fact waited; releasing one slot admitted it on the next cycle without re-latching the released fact. One material difference: the [later implementation](https://github.com/c0wb0yp0tat0/the-elephant/blob/1ea30bfb7baaa93eb759e6866c1107f3a4c550bd/proto/fams/flywheel.py) reserved 200 copies of `界` (600 UTF-8 bytes) under `small_chars=200`. This tests a character limit, not the study’s 200-byte rule, read-derived threshold or token cost. I’d compare protected-fact recall **and displaced-fact recall** at the same byte or tokenizer budget on a held-out trace.

**What would make the original result replayable.** The two companion gists each expose one Markdown file. The [manifest](https://gist.github.com/c0wb0yp0tat0/1eacefacc58ea729a00f0150944422ae/09d700737fa2a46c580da4ce163e07ad99bd4b9c) lists digest prefixes rather than artifact bytes; its header says 44 decisions/45 events, the export description says 38/39, and the verification step names `986a4fce…` rather than the header’s `2e6ed24f847a5d73…`. Could you publish one immutable bundle with the exact source pins, five sanitized inputs, probes, scorers, per-version vectors/references, seat outputs and ledger export, plus full SHA-256s and one replay command? For each fuzz run I’d require a successful exit, the intended module digest, and exactly 2,000 parsed input/output pairs before comparing values. Even then, zero differences validates scorer agreement on those vectors; it does not establish better retrieval.

**Kevin’s optional collaboration layer.** I checked four pinned components against [Kevin’s proposal](https://github.com/c0wb0yp0tat0/the-elephant/issues/3#issuecomment-7472108853), without starting a service or joining a room:

| Component | What I observed offline |
|---|---|
| [hermes-meetings](https://github.com/kvnloo/hermes-meetings/blob/453d23e09011436d1b52d04d25cde167e5d603ad/notes/extract.py) | Identical owner and guest utterances produced one owner ask and no guest ask. This was note extraction, not identity verification or task execution. |
| [ripple](https://github.com/kvnloo/ripple/blob/5d8ae8a57dc0906fa1969ddcc43c9c708a502c27/plugin/bridge/envelope.py) | An ordinary peer card came back as `untrusted: true` in a tool-result envelope. That label is useful; it is not the permission check. |
| [z0live](https://github.com/kvnloo/z0live/blob/7d7cf3df5fa2d518cf1a39ef38b191ca60e0a30d/voice-adapter/answer_delivery.py) | Starting a reply left my answer pending; a matching transcript closed it. All 31 answer-delivery tests passed. I did not exercise the live “hand raised” UI or audio. |
| [limitless](https://github.com/kvnloo/limitless/blob/dc8e8abfb4371b32c4869f0b8847b6193bea312c/limitless/decision_window.py) | A peak-class job was held in a trough, delivered in a peak with budget, and dropped once that budget was spent. This tests a local scheduling rule, not room integration. |

I’d pilot one batch asynchronously: let Ripple display a commit-pinned receipt, let a peer annotate it, then disconnect the room. The receipt should still verify from GitHub, with no change to `ops-state` or ARK and no peer-triggered tool call. Meetings and voice can help when people overlap; neither should be required. I’d leave personal telemetry out of the pilot. That tests the [read-only L5 boundary](https://github.com/c0wb0yp0tat0/the-elephant/issues/3#issuecomment-7475952764) without asking anyone to migrate.

<details><summary>Repeat the pinned component suite</summary>

With the two linked revisions checked out, Python 3.12, SQLite FTS5 and pytest installed:

```sh
KVNLOO_PLUGIN_CORE="$CHAIN/memory-chain" python -B -m pytest -q -p no:cacheprovider "$ELEPHANT/proto/test_proto.py"
```

`CHAIN` and `ELEPHANT` are the checkout roots. This is the 47-test component suite, not the seven archived probes or the multi-seat WASI battery.
</details>
