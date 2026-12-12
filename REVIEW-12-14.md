# Independent macOS review, 2026-12-12

Ryan, I reproduced the [#14 request](https://github.com/c0wb0yp0tat0/the-elephant/issues/3#issuecomment-7615513673) on Apple Silicon, Python 3.12.14. I used detached trees, a temporary home, and offline test processes. I kept the reviewed source unchanged.

| Revision | Bash 5.3 passed / skipped | macOS Bash 3.2 | Matching receipt hashes |
|---|---:|---|---:|
| #12 `9608083` | not run with Bash 5 | 132 passed, 5 skipped | 34 |
| #14 request `ae20d35` | 160 / 5 | 1 failed, 159 passed, 5 skipped | 35 |
| #14 final `596dde5` | 175 / 5 | 1 failed, 174 passed, 5 skipped | 35 |
| main `91d3cf5` | 177 / 5 | 1 failed, 176 passed, 5 skipped | 35 |
| FAMS port `c44c008` | 186 / 0 | not run | 36 |
| development `1ea30bf` | 292 / 0 | 3 failed, 289 passed | 45 |

The five skips were from an intentionally unpopulated external seat. For the last two rows I supplied `HERMES_AGENT_ROOT` at `a97930ecec60363a236a436391b7092df86aee40` and `KVNLOO_PLUGIN_CORE` at `54225890294f35b7a5c9e13372a192929689a9de` (memory-chain subdirectory). I ran `python -m pytest proto conversions/54572-fuzzy-guard bot -q -rs -p no:cacheprovider`. Bash 3.2 rejects `${repo,,}`. Only changing PATH for Bash 5.3 made the failing gate tests pass. I would document Bash 4+ for these tests.

## What the site and recovery tests establish

- `9608083` rendered 154 HTML files from ledger `280c30e`. The merged main site [deployed](https://github.com/c0wb0yp0tat0/the-elephant/actions/runs/48860229318). [tip.txt](https://c0wb0yp0tat0.github.io/the-elephant/tip.txt) returned `site-91d3cf5603efa70da1ac7f7e0da5203e8a4c3ed6-b34eed2717e17fbf51e87968af1ac65c4b917c0e` at inspection time.
- A same-tip poll skips locally. Manual dispatch, changed tips and failure to fetch the public tip request deployment. On `91d3cf5` a failed branch lookup falls back to the built SHA. An obsolete build can therefore pass that check. `1ea30bf` reads the tip inside the deploy lock, checks both refs afterwards and rejects failed or malformed lookups. I prefer that ordering. No live overlapping deploys were induced.
- I replayed an owner-only issue list built from the real [#1](https://github.com/c0wb0yp0tat0/the-elephant/issues/1) and its 198 unique comments through the repository functions. Both #14 heads, main and the development branch recovered #1, read both populated pages, found the latest watcher key and rejected a repeat of that key. Separate fixtures cover lookalikes and foreign bots. No comment was sent.

## Field evidence and overlap

The transferable part of the [RFC discipline](https://github.com/c0wb0yp0tat0/the-elephant/issues/3#issuecomment-7606802703) is registering the failure condition first and separating each observable side effect. For [#12](https://github.com/c0wb0yp0tat0/the-elephant/issues/3#issuecomment-7603701552) I count zero scheduled runs since 2026-12-11 19:05:06 UTC at this snapshot. [48859915764](https://github.com/c0wb0yp0tat0/the-elephant/actions/runs/48859915764) was manual. Two scheduled commit-and-push successes and silence on an unchanged poll remain unobserved. A no-op ledger step is inconclusive.

[PR #13](https://github.com/c0wb0yp0tat0/the-elephant/pull/13) conflicts only in `kernel/receipts.json` against `91d3cf5`. [c44c008](https://github.com/c0wb0yp0tat0/the-elephant/commit/c44c008badf8fee365d6b7910177bf43850b1812) already has `91d3cf5` as parent and exactly matches `4c44acd` for `proto`, `.gitattributes` and `pytest.ini`. Keep one path. If the development branch lands first, recheck the final tree before retiring #13.
