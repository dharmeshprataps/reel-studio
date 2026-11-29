# Reel Studio architecture

Start with [START_HERE.md](START_HERE.md) for workstream ownership and [CURRENT_STATE.md](CURRENT_STATE.md) for the latest checked operational snapshot. Verify the live service/database before acting; counts, approvals, jobs, and authorization can change after a document is written.

Reel Studio is a local **question-and-answer interview workflow for any speaker**, with an implemented Instagram publisher. YouTube supplies source material; YouTube Shorts and TikTok publishing remain future adapters.

## Current local runtime

| Component | Responsibility |
| --- | --- |
| Q&A CLI | Caption-first intake, source-grounded Q&A selection, exact cuts, cached revisions, and explicit batches |
| Media processing | Python, existing local speech/selection providers, FFmpeg/FFprobe, source/transcript caches, and JSON recipes |
| Library | One SQLite catalogue at `data/reel-library.sqlite3`, containing sources, candidates, logical Reels, versions, reviews, publication jobs, and shared links |
| Admin service | Loopback HTTP portal/API on `127.0.0.1:8878`, including registered MP4 previews and review decisions |
| Instagram connection | Facebook Login for Business, a linked professional account, and local HTTPS OAuth callback on port 8879 |
| Credentials | App secret and User/Page credentials in macOS Keychain, scoped to the catalogue path; no tokens in SQLite, recipes, or admin responses |
| Publisher | Durable per-account queue, current-version/source gates, resumable upload, processing/publication checks, reconciliation, and a five-post daily cap |
| Sleep protection | Process-scoped idle-sleep prevention while background publishing is enabled; display sleep remains possible |
| Daily reviews | 7 am IST reminder and 8 am fallback, backed by an attributed ledger of five distinct reviews per India calendar day |
| Engineering management | Private GitHub issues/PRs, a loopback Vikunja board on port 8880 and a separate durable development claim ledger |
| Engineering coordinator | Hourly bounded research/implementation/review dispatch in isolated checkouts; exact-head independent review, without automatic merge or deployment |

All workstreams share one workspace, catalogue, media cache, Keychain scope, and managed publisher. Saving a URL in the portal does not start processing; continuous source intake/processing is future work.

## Media and review flow

```text
User-supplied YouTube URL / authorized local source
  → original-language captions first
  → cached source-aligned transcript and Q&A candidates
  → selected range, speaker crop, question, subtitles, and credit
  → versioned 1080 × 1920 H.264/AAC MP4 and recipe
  → actual review and current-version approval
  → source/account/duplicate/quota gates
  → durable Instagram job
  → upload → remote processing → publication → saved link
```

Creator captions precede automatic captions. Local ASR handles missing/unusable captions and uncertain selected neighborhoods; usable cached text should be reused. Revisions reuse the saved recipe and unaffected assets. See [QA_REEL_WORKFLOW.md](QA_REEL_WORKFLOW.md) and [QA_PIPELINE.md](QA_PIPELINE.md).

The `qa-v2-reference` renderer keeps one question visible, uses original footage/voice, burns readable subtitles, and includes speaker/show/publisher/date credit. Its crop is static and source-specific: it does not detect faces, track speakers, or replace host cutaways automatically. Decode checks and sample frames do not establish complete meaning, factual accuracy, or a full audio audition.

Logical Reels and render versions have separate identities. Approval binds the current version ID and SHA256; a later render needs approval again. The append-only review ledger records actor (`user`, `assistant`, or unattributed `legacy`), version/hash, decision, note, and UTC time. Daily totals count distinct Reel IDs in the Asia/Kolkata day. Imports, publication, and opening a preview do not count. See [DAILY_REEL_REVIEW.md](DAILY_REEL_REVIEW.md).

## Instagram publication lifecycle

```text
scheduled → claimed → uploading → processing → publishing → published
     ↘ skipped                 ↘ failed          ↘ uncertain
```

SQLite claims and a process-wide file lease coordinate worker and CLI actions. Jobs retain the exact account, Reel/version/hash/path, caption, schedule, Meta container, publication phase, media ID, error, and permalink. Per-account/Reel uniqueness and the daily cap also apply to manual tests. These safeguards do not establish exactly-once remote behavior.

The worker rechecks account, current approval, render identity, and source permission before publication. It persists the container before upload and media ID before permalink retrieval. A possibly completed publication enters `uncertain` for reconciliation, rather than being blindly submitted again.

Processing time starts at actual upload completion. After a gap, the worker asks Meta for the existing container's state before applying a timeout. Explicit `resume JOB_ID` is narrow: it can reuse a same-day failed pre-publication **processing-timeout** container after remote-state and current-gate checks. A generic interrupted upload is a different error; inspect its own saved state instead of applying that recovery command blindly. See [INSTAGRAM_PUBLISHING.md](INSTAGRAM_PUBLISHING.md).

Default slots are 9 am, noon, 3 pm, 6 pm, and 9 pm IST, capped at five including test posts. Fewer approved eligible renders can produce fewer posts. Slots outside the grace window are skipped instead of published as a burst. Idle-sleep protection releases when publishing pauses or the service exits. Shutdown, manual sleep, network loss, and lack of automatic login startup remain operational constraints.

## Local analytics

The publisher's existing six-hour metrics refresh and manual portal refresh share `AnalyticsService`. It reads per-media metrics for confirmed published jobs, preserves partial availability, stops on authentication/throttling failures, and mirrors available values to `instagram_metrics` for the existing ranking logic. Separate append-only `reel_analytics_*` tables retain collection events and historical observations in the same catalogue. A one-time import preserves the actual timestamps of legacy latest rows.

`scripts/reel_analytics.py` separates explicit `sync` from offline `status`, `report`/`analyze`, and `export`. Reports save Markdown, JSON, and CSV evidence bundles under the Analytics & Insights work area. Their calculations use latest per-metric observations with their own freshness; lifetime snapshots are never added together. The three project-local analytics skills handle collection, interpretation, and experiment records. See [ANALYTICS.md](ANALYTICS.md) for scope and limitations.

## Shared insight and strategy catalogue

`KnowledgeStore` extends the same live SQLite catalogue with article versions, report/conclusion versions, recommendations, append-only recommendation events and evidence relations. Physical foreign keys and cross-identity validation link those records to accounts, Reels, exact render versions, publishing jobs and analytics snapshots. Stored report contents are readable without reopening a mutable artifact file.

The analytics CLI registers standard project reports; the authored-insight and research workflows import their saved artifacts and explicit recommendation sidecars through `scripts/reel_knowledge.py sync-workspace`. Imports are idempotent, preserve managed status decisions, and retain the original evidence of unchanged archives. Article updates and intentionally changed report evidence create version history.

The existing portal's `/#knowledge` view reads the `/api/knowledge/*` endpoints; `/api/reels/ID/knowledge` provides reverse links for a Reel. Browsing makes no provider calls and does not change publication/review state. See [MANAGEMENT_DATA_MODEL.md](MANAGEMENT_DATA_MODEL.md).

## Source policy and secrets

The user's standing permission declaration covers videos they explicitly supply for this project's Instagram reposting workflow. Record that provenance per source; it is not an independently inspected licence, does not cover independently discovered material, and does not supersede later restrictions. Unknown or denied reuse blocks publication. Preserve source references and date qualifications on derived renders.

Keep credentials in Keychain and out of logs, prompts, examples, and source control. Example JSON policies are specifications, not substitutes for active CLI profiles and persisted publishing settings. Publication failure should reuse local transcripts, recipes, and renders.

## Workstream interfaces

- **Clip Production:** versioned MP4s, captions, recipes, source evidence, and honest review flags.
- **Library and Reviews:** catalogue/admin behavior and attributed review decisions.
- **Publishing and Reliability:** approved-version consumption, account/queue/upload/recovery/service behavior.
- **Project Hub:** current state, priorities, decisions, and handoff links.

`instagram_queue.py` contains publishing and review-ledger methods; `library_server.py` exposes review and publishing APIs. Coordinate edits at method/endpoint level rather than giving either shared file one exclusive owner.

Future work includes continuous intake/processing, a sufficient reviewed buffer, operational recovery/visibility, active-speaker handling, and verified YouTube Shorts/TikTok adapters. Extend these boundaries rather than duplicating the live catalogue or publisher.
