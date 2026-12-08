# xngg1021’s Elephant discussions / 大象项目发言归档

This archive contains the six posts by `xngg1021` in [upstream Issue #3](https://github.com/c0wb0yp0tat0/the-elephant/issues/3) and [the review of PR #7](https://github.com/c0wb0yp0tat0/the-elephant/pull/7#pullrequestreview-6227553544), as visible on 2026-12-08. Each Markdown file preserves the original post text, formatting and links. The source column opens the post in its original conversation.

## 发言原文

| Published (UTC) | 主题 | Archived text | Upstream |
| --- | --- | --- | --- |
| 2026-12-06 23:26:52 | 仓库清理、验证门槛、watchdog、FAMS 与模糊编辑 | [Day-0 baseline and engineering checklist](posts/01-day-0-checklist.md) | [Issue #3](https://github.com/c0wb0yp0tat0/the-elephant/issues/3) |
| 2026-12-07 04:31:33 | 奥卡姆剃刀、依赖矩阵、跨宿主架构与 Fork-Bench | [Day-1 engineering audit and cross-host design](posts/02-day-1-design-audit.md) | [Issue #3 comment](https://github.com/c0wb0yp0tat0/the-elephant/issues/3#issuecomment-7471833673) |
| 2026-12-07 05:18:18 | 跨时区协作与以 PR、提交、回执交接 | [Asynchronous collaboration across time zones](posts/03-asynchronous-collaboration.md) | [Issue #3 comment](https://github.com/c0wb0yp0tat0/the-elephant/issues/3#issuecomment-7472595173) |
| 2026-12-07 18:47:43 | 六项合并阻断与四项后续整改 | [PR #7 review: six merge blockers and four follow-ups](posts/04-pr-7-review.md) | [PR #7 review](https://github.com/c0wb0yp0tat0/the-elephant/pull/7#pullrequestreview-6227553544) |
| 2026-12-07 18:47:46 | 合并顺序、L5 只读边界与上游最小接口 | [Merge order, optional L5 and minimal upstream hooks](posts/05-merge-order-and-core-boundaries.md) | [Issue #3 comment](https://github.com/c0wb0yp0tat0/the-elephant/issues/3#issuecomment-7492587232) |
| 2026-12-07 20:31:31 | 外置热修复、反事实验证与长期基准 | [External hotfixes and a live longitudinal benchmark](posts/06-verified-hotfix-roadmap.md) | [Issue #3 comment](https://github.com/c0wb0yp0tat0/the-elephant/issues/3#issuecomment-7495245516) |

## Day-1 figures

The two figures cited in the [Day-1 audit](https://github.com/c0wb0yp0tat0/the-elephant/issues/3#issuecomment-7471833673) are saved here. Figure 2 also has an earlier version from the same day.

| Figure | Archived PNG | Upstream source |
| --- | --- | --- |
| Fig. 1 · Occam’s razor and the dependency structure matrix | [Open PNG](figures/fig1-dsm-and-razor.png) | [Original file](https://github.com/c0wb0yp0tat0/the-elephant/blob/caa73bef8fad74af9eb1204a00d62044342ab6c5/fig1-dsm-and-razor.png) |
| Fig. 2 · Five-layer stack, three-plane architecture and Fork-Bench | [Open PNG](figures/fig2-triangular-flywheel-and-forkbench.png) | [Original file](https://github.com/c0wb0yp0tat0/the-elephant/blob/caa73bef8fad74af9eb1204a00d62044342ab6c5/fig2-triangular-flywheel-and-forkbench.png) |
| Fig. 2 · Initial version | [Open PNG](figures/history/fig2-triangular-flywheel-and-forkbench.png) | [Original file](https://github.com/c0wb0yp0tat0/the-elephant/blob/3b609d86b878fb153ce7adbd6b5db56ca5606c66/fig2-triangular-flywheel-and-forkbench.png) |

## Provenance

The archive branch starts from upstream [`main@620096c91cb8`](https://github.com/c0wb0yp0tat0/the-elephant/commit/620096c91cb821d846157eac24e32e581a198713). The operational state observed at capture was [`ops-state@280c30e7878e`](https://github.com/c0wb0yp0tat0/the-elephant/commit/280c30e7878eff3d4ad6a206398b0538242b403d). The PR review was submitted as `CHANGES_REQUESTED` against [`17e380e605a7`](https://github.com/c0wb0yp0tat0/the-elephant/commit/17e380e605a779662e848c9fc4938c5441e9ae59).

The [manifest](manifest.json) records GitHub IDs, source links, timestamps, the two figure commits, byte lengths, SHA-256 digests and Git blob IDs. The recorded posts are historical statements by their author.
