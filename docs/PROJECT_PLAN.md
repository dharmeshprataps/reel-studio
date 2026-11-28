# Reel Studio project plan

Use [START_HERE.md](START_HERE.md) to choose a focused workstream and [CURRENT_STATE.md](CURRENT_STATE.md) for the latest checked state. This plan sets direction and acceptance criteria; live records determine actual approvals, queue contents, and publication outcomes.

## Product and decisions

Create reusable **question-and-answer Reels for any speaker** from supplied interviews. Keep one question visible, open on the answer where appropriate, preserve qualifications and the completed thought, retain original footage/voice, and add readable subtitles and source/date credit. Normal output is a 1080 × 1920 MP4 in the calibrated `qa-v2-reference` composition.

| Decision | Current direction |
| --- | --- |
| Source workflow | YouTube URLs; original-language creator captions, then automatic captions, before audio/ASR |
| Editing | Cached sources/transcripts and saved recipes; exact cuts when supplied; targeted revisions without episode-wide rediscovery |
| Runtime | Existing local Python, speech/selection providers, FFmpeg, files, and SQLite on the Mac; keep working providers stable in routine jobs |
| Current destination | Instagram Reels through the implemented official Meta integration |
| Publication gates | Correct account, recorded source permission, exact current-version approval, unchanged render, duplicates, and quota checks |
| Daily operation | Five-post cap with 9 am/noon/3 pm/6 pm/9 pm IST slots, plus five distinct daily Reel reviews |
| Ranking | Editorial strength first; measured Instagram performance can contribute as data accumulates; scores do not predict reach |
| Later destinations | YouTube Shorts and TikTok publishing adapters |

The user has declared permission for every YouTube video they supply for this project. Preserve that declaration and scope instead of asking again. Do not extend it to independently discovered sources or describe it as an independently inspected licence.

## Implemented foundations

| Area | Implemented behavior | Operating reference |
| --- | --- | --- |
| Q&A production | Caption-first acquisition, source-backed selection, exact cuts, cached revisions, explicit batches, real MP4 exports and checks | [QA_REEL_WORKFLOW.md](QA_REEL_WORKFLOW.md), [QA_PIPELINE.md](QA_PIPELINE.md) |
| Visual format | Inspected reference composition with calibrated static crops; no automatic active-speaker/cutaway tracking | [QA_VISUAL_REFERENCE.md](QA_VISUAL_REFERENCE.md) |
| Library/admin | Sources, candidates, Reels, versions, previews, review decisions, and shared links in one catalogue | [LIBRARY_API.md](LIBRARY_API.md) |
| Review routine | Attributed events, India-day distinct counts, 7 am reminder, and 8 am assistant shortfall review | [DAILY_REEL_REVIEW.md](DAILY_REEL_REVIEW.md) |
| Instagram | Keychain-backed OAuth, approved-version queue, local-file resumable upload, remote publication, and saved live links | [INSTAGRAM_PUBLISHING.md](INSTAGRAM_PUBLISHING.md) |
| Reliability | Worker coordination, daily-cap/duplicate guards, reconciliation, narrow test/recovery routes, and idle-sleep protection | [INSTAGRAM_PUBLISHING.md](INSTAGRAM_PUBLISHING.md) |
| Analytics & Insights | Append-only local Reel metrics, cached offline reports/exports, and reusable collection, interpretation, and experiment skills | [ANALYTICS.md](ANALYTICS.md) |
| Reach Research | Local source library, dated article/strategy reports, actual-Reel audit, and Monday 10 am IST research heartbeat | [Reach Research brief](../subprojects/reach-research/BRIEF.md) |
| Management knowledge | Database-backed article/report versions, recommendations and history, validated Reel/metric evidence links, and the Insights & strategy portal view | [Management data model](MANAGEMENT_DATA_MODEL.md) |

Instagram is live. Successful posts validate the upload-to-publication path, while individual failures still require inspection of their saved job/container. A successful command or accepted upload alone does not establish publication.

## Workstreams and next priorities

### Publishing and Reliability

Inspect unresolved failures identified in [CURRENT_STATE.md](CURRENT_STATE.md). Check the existing remote container and publication phase before recovery. Preserve uncertain outcomes for reconciliation; the processing-timeout-only recovery route is not appropriate for a different upload error.

Acceptance: one durable job, intended account/render, current permission and approval checks, verified remote result, and a saved link or explicit unresolved state. Improve failure visibility and availability without weakening gates or promising operation across shutdown/network loss.

### Library and Reviews

Maintain enough reviewed, approved material for the schedule. Reminder and fallback use the recorded shortfall, not mutable Reel timestamps. Rejection counts as review without making a clip publishable.

Acceptance: five distinct reviews per India day when reviewable material is available; exact version/hash attribution; no duplicate fallback batch; actual media/context inspection; honest audio/visual evidence; actionable notes. Do not approve uncertain clips just to fill slots.

### Clip Production

Improve strong existing drafts and produce new clips from supplied sources as requested. Prefer focused subtitle, crop, boundary, or credit fixes and reuse cached media/text and the template.

Acceptance: a coherent source-aligned answer, preserved qualifications, suitable opening/ending, readable layout, and an inspected MP4 with a reusable recipe. Default to one finished Reel unless a batch is requested.

### Project Hub

Maintain workstream briefs, priorities, operational decisions, and the shared current-state handoff across chats. All workstreams use one codebase, catalogue, cache, and Keychain scope. Coordinate changes to shared review/publishing methods and API endpoints.

### Analytics and Insights

Preserve collection history and use local evidence to explain Reel results. Separate explicit collection from offline interpretation; save written conclusions and their evidence. Compare publication ages, definitions, coverage, and denominators before drawing patterns.

Acceptance: repeatable local reports with original snapshot times and missingness, safe partial failures, no duplicate collection worker, and no unsupported causal or best-time claims from a small baseline. Follower growth, demographics, and account-wide unique reach require explicit future collection rather than inference from Reel totals.

### Reach Research

Maintain the evidence behind proposed editing and channel changes. Initial source coverage is bounded, with discovery gaps preserved. Use locally cached audience results and inspected assets, keep article claims separate from our conclusions, and route adopted production or publishing changes through their existing owners. The active Monday research heartbeat saves a new digest and strategy feedback each week.

## Later work

- Continuous supplied-source intake and a restartable media-processing worker. Adding a URL to the portal does not launch processing automatically.
- Better review-buffer planning, failure visibility, retention/storage controls, and measured throughput/cost/acceptance metrics.
- Deployment or automatic-startup choices suited to availability needs; no new host, public tunnel, or paid service is implied.
- Official, separately verified YouTube Shorts and TikTok adapters with per-destination state/account requirements.
- Active-speaker tracking and cutaway handling as an explicit improvement project, not an assumption about the current static crop.

Validate extensions against the current gates and live-state contract. A destination failure must not repeat a successful post elsewhere, and a publishing failure must not trigger unnecessary recognition or rendering.
