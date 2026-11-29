# Reel Studio resource library

This tracked directory publishes a curated resource index **inside the private project repository**. It is not a public website or a collection of copied articles. Store links, short original notes, dates and the reason a source matters; retain the publisher's original page for its full content.

The initial machine-readable index is [index.json](index.json). Use [TEMPLATE.md](TEMPLATE.md) for a new note. Important project choices belong in [the decision directory](../docs/decisions/README.md), linked to their supporting resources and actual issue/PR when available.

## Initial sources

All initial entries were read through Dharmesh's local crawler on **29 November 2026**. An HTTP success and completed read were checked; this is a retrieval date, not a claim that each page was newly published that day.

| ID | Resource | Use |
| --- | --- | --- |
| RES-001 | [Vikunja installation](https://vikunja.io/docs/installing/) | Deployment options and bundled API/frontend |
| RES-002 | [Vikunja SQLite Docker example](https://vikunja.io/docs/full-docker-example/#sqlite) | Persistent files/database and single-container configuration |
| RES-003 | [Vikunja API v2](https://vikunja.io/docs/api-v2/) | API semantics, authentication, runtime specification and conditional updates |
| RES-004 | [Vikunja 2.8.0 release](https://github.com/go-vikunja/vikunja/releases/tag/v2.8.0) | Chosen stable release identity; deployment also pins its image digest |
| RES-005 | [GitHub Issues](https://docs.github.com/en/issues/tracking-your-work-with-issues/learning-about-issues/about-issues) | Canonical ticket scope, discussion and work breakdown |
| RES-006 | [GitHub pull requests](https://docs.github.com/en/pull-requests/reference/pull-requests) | Proposed changes, diffs, checks and review |
| RES-007 | [Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents) | Narrow role definitions and parent/child coordination; actual available tools determine this session's capabilities |
| RES-008 | [Vikunja CLI](https://vikunja.io/docs/cli/) | Health diagnosis, dump and restore facilities |
| RES-009 | [SQLite Online Backup API](https://www.sqlite.org/backup.html) | Consistent individual-database snapshots and contention limits; added from RS-002 research |
| RES-010 | [yt-dlp EJS setup guide](https://github.com/yt-dlp/yt-dlp/wiki/EJS) | Runtime and companion-script compatibility; presence does not prove challenge success |
| RES-011 | [yt-dlp PO Token Guide](https://github.com/yt-dlp/yt-dlp/wiki/PO-Token-Guide) | Client-dependent attestation background; not a verified cause of the refusal |
| RES-012 | [yt-dlp context-dependent playback/download FAQ](https://github.com/yt-dlp/yt-dlp/wiki/FAQ#i-extracted-a-video-url-but-it-does-not-play-on-another-machine--in-my-web-browser) | Why request routes can have different outcomes |

The first engineering research handoff is summarized in [backup and isolated recovery notes](engineering/backup-recovery.md). It is a proposal with disposable-fixture evidence, not an installed backup policy.

The [YouTube/Vidssave intake diagnosis](engineering/youtube-download-diagnosis.md), linked to [ticket #15](https://github.com/dharmeshprataps/reel-studio/issues/15), distinguishes observed route differences from unverified explanations and records a bounded follow-up proposal.

## Maintenance rules

- Give each resource a stable ID and canonical URL. Check for an existing record before adding a duplicate.
- Use primary sources for implementation details. Record the applicable product/version and distinguish a page's publication/update date from our retrieval date.
- Write a short original summary and explain what decision or task it informs. Do not reproduce complete copyrighted articles, documentation pages or private reports.
- Record incomplete reads, unavailable content and uncertainty. A current page does not prove the deployed version supports the same feature; inspect the installed API or code when needed.
- Add a dated note when meaningful source content changes. Preserve the original note used for a historical decision; do not silently rebind old decisions to new guidance.
- Keep credentials, local runtime paths, account metrics, private media and unpublished research out of portable resource notes. Business evidence remains in the existing local catalogue and its private evidence bundles.
- Register any future public documentation site as a separate task with its intended audience and publication scope. This directory alone does not authorize external publication.

The source index supports research and review. It does not change a ticket's eligibility, merge code or operate the live publisher.
