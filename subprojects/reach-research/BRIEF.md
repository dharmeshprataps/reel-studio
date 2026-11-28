# Reel Studio — Reach Research

## Purpose

Read new Instagram reach guidance and original research, preserve useful evidence locally, and give practical feedback on this channel's current Reels and strategy. Connect external claims with our actual rendered assets and cached audience results, then record what is worth changing, checking or testing.

Latest focused follow-up: **28 November 2026, about 11:08 IST**, [profile plan](reports/20261128-profile/strategy-feedback.md). A limited public metadata read established the currently exposed display name/bio; pins and Highlights were not audited. Four known official pages were read through local Firecrawl; one search returned irrelevant results, so discovery is limited. Proposed records **RR-08–RR-10** cover a clearer bio, navigation/standards and missing profile-conversion measurements. Latest cached snapshots9–12 cover four posts at08:25 IST, not current profile conversion. The report and records were imported into the shared database; no live profile or posting setting was changed. Next trigger: a deliberate profile-edit request, inspection of available conversion metrics, or the existing weekly research run.

**Implementation follow-up, 28 November about 11:35 IST:** the user requested all changes. Read the newer [rollout report](reports/20261128-profile-implementation/strategy-feedback.md) and `output/profile-implementation/RESUME.md`. Name/bio and five published captions are live; two scheduled captions were safely amended; representative Story/Explainers Highlight and current non-follower eligibility verified; available account analytics and portal panel are live. RR-08/RR-10 implemented, RR-09/RR-04/RR-01 being evaluated. Carousels/remaining Highlights/covers/pinned arrangement remain prepared/pending because Chrome extension file access is off and desktop pin/cover controls were absent. User must enable Allow access to file URLs; browser security blocks opening chrome://extensions and prohibits workaround attempts. No duplicate posting or research automation was created. Resume the prepared assets after the user action and use saved account observations for later descriptive feedback.

**Publishing continuation, 28 November 2026, 12:33 IST:** user-enabled file access resolved uploads. The [new follow-up](reports/20261128-profile-published/strategy-feedback.md) records two live three-slide carousels, four original Instagram-only Story cards, and all three populated Highlights with branded Story-art covers. Final observed profile: six Reels plus two carousels. Pins and published-Reel cover replacement remain unapplied because checked web controls and two official API references provide no established route; seven cover pairs are ready. RR-09 remains being_evaluated. Read the latest `output/profile-implementation/RESUME.md`; do not repeat uploads or the old file-access request. Existing schedules and failed job 4 remain unchanged. Earlier notes above are dated history, not current blockers. Registration verified: report 10/version 13, RR-09 event 26; shared totals 12 sources, 10 reports and 10 recommendations.

This work area shares Reel Studio's existing source/render files, catalogue and analytics history. It does not create another database, publisher or account connection.

The main `data/reel-library.sqlite3` catalogue stores registered research sources and their versions, research/strategy report content, recommendations and their history, and validated links to accounts, metric snapshots and exact Reel/version/job records. JSON and Markdown remain editable evidence artifacts that are imported into that catalogue. Use the DB-backed knowledge queries for current management state rather than counting files or treating the old JSON list as a second database.

## Read first

Read root `AGENTS.md`, `docs/START_HERE.md`, and `docs/CURRENT_STATE.md`, then the [Reel Reach Research skill](../../.agents/skills/reel-reach-research/SKILL.md). For metrics, use [Analytics & Insights](../analytics-insights/BRIEF.md) and its local interpretation rules.

## Owns

- `subprojects/reach-research/sources/sources.json`: article/source import and exchange artifact with provenance and discovery/update state.
- `subprojects/reach-research/sources/`: concise source notes with claims, dates, study methods and limits.
- `subprojects/reach-research/reports/`: dated research digests, current-Reel audits and strategy feedback.
- `recommendations.json` alongside each strategy report: explicit structured recommendation/evidence links, using stable IDs within the account.
- Shared `clip_pipeline/knowledge_store.py` and `scripts/reel_knowledge.py`: registration, queryable history and validated relations in the main database.
- `.agents/skills/reel-reach-research/`: reusable research and feedback workflow.

Production edits belong to Clip Production, review decisions to Library & Review, and publishing/account operations to Publishing & Reliability. Analytics remains the source of locally stored audience measurements.

## Operating loop

1. Read registered sources, reports and recommendation state from the knowledge CLI, then the source artifact and previous report to establish the discovery boundary.
2. Check a bounded set of new sources and important existing guidance through the user's local Firecrawl service. Prefer official platform guidance and original studies with disclosed methods.
3. Save concise notes with source URLs, actual published/updated dates, check time, evidence type and limitations. Distinguish newly published material from older material newly discovered by us and from updates to an existing page.
4. Compare relevant claims with cached Reel results and actual published assets or saved review evidence. Keep measured results, visual/editorial observations and proposed explanations distinct.
5. Save a dated research digest, prioritized strategy feedback and structured `recommendations.json` with citations, real evidence IDs, confidence, proposed action, measurement and next trigger. Preserve past reports and explain any changed recommendation.
6. Run `reel_knowledge.py sync-workspace`, inspect the import result, and read back the registered records. An unchanged rerun is idempotent. A failed registration must not be described as a completed DB-linked report.

Use `$reel-reach-research` when the skill is discovered, or read its explicit file path. Example request: “Use `$reel-reach-research` to check what has changed since our last review and explain which recommendations fit our current Reels.”

## Local evidence and deliverables

Run the existing offline analytics commands from the shared workspace:

```sh
.venv/bin/python scripts/reel_analytics.py status --json
.venv/bin/python scripts/reel_analytics.py report
.venv/bin/python scripts/reel_knowledge.py status
.venv/bin/python scripts/reel_knowledge.py sources
.venv/bin/python scripts/reel_knowledge.py reports
.venv/bin/python scripts/reel_knowledge.py recommendations
```

These commands use the local cache. Public article retrieval uses local Firecrawl; it does not request a Meta analytics refresh. If a user asks for fresh account results, use the existing analytics sync workflow before interpretation.

After saving article/report artifacts, run `.venv/bin/python scripts/reel_knowledge.py sync-workspace`. The importer registers source/report versions, authored conclusions and explicit recommendation links; it does not extract recommendations from Markdown tables. The sidecar contract is documented in the skill's [evidence record rules](../../.agents/skills/reel-reach-research/references/evidence-records.md#structured-recommendation-sidecar). Include an account-scoping sidecar even when the recommendations array is empty. Preserve stable IDs for follow-ups and query current DB state. An import seeds a new recommendation's status and preserves an existing managed status; it is not a status-change command. Recommendation status never grants publication or Reel approval.

Each strategy review records its writing time, article coverage and failures, local metric capture times, relevant post/render IDs, and inspection limits. Its recommendations connect an article claim to our observation and a concrete next action or measurement. Proposed tests remain proposed until explicitly recorded or implemented through the appropriate workflow.

The initial report location is `reports/20261127-initial/`, with a `research-digest.md`, `strategy-feedback.md`, and `reel-audit.md` when those artifacts have actually been created. The first article collection is a baseline and must not be described as exhaustive coverage of recently published material.

## Interpretation and editorial contract

External research can suggest a useful question; it does not guarantee more reach for this account. Record sample sizes, study period, account mix and genre differences. Treat universal posting-frequency, best-time, hashtag-count and “viral” prescriptions as claims requiring evidence and local applicability.

Four early Reels at different observation ages cannot establish a winning topic, edit or posting hour. Missing metrics stay missing, lifetime snapshots are not added together, and raw watch-time numbers with unknown units do not establish retention. Permission to reuse footage and source credits do not independently establish recommendation eligibility or originality under Instagram's distribution rules.

Preserve the current Q&A format and meaning: a persistent short question, the direct coherent answer with necessary qualifications, original footage/voice, readable subtitles, and source/date credit. Do not remove context or alter an approved render merely to follow a growth suggestion. Inspect actual media before claiming an editing defect; sampled frames do not establish full audio/video review.

Research does not approve or publish Reels, retry failed jobs, change the profile/posting schedule, or spend money. Route an adopted change through the existing production and review workflow. Use the existing experiment skill when the user wants a formal saved hypothesis and decision rule.

## Cadence and next action

The user requested a **weekly research and strategy update**. The **Weekly Instagram reach research** heartbeat is **ACTIVE**, verified on **28 November 2026 IST**, for **Monday at 10:00, Asia/Kolkata**. Its ID is `weekly-instagram-reach-research`; the next scheduled Monday is **30 November 2026**. It is attached to the existing local thread `01a213a0-5c8e-7432-87bf-ecfd0bb478c6`, while separate sidebar-project registration remains pending in `subprojects/chats.json`. Do not create another schedule from this brief. The skill also remains available on demand.

The app's saved automation and prompt were inspected after creation; the Mac's local timezone was confirmed as IST. Future changes should use the existing automation ID and verify its actual saved state. A date written in a report alone is not a scheduler. The initial report folder retains `20261127-initial` for the 27 November metric baseline; writing times state the actual date, including 28 November IST for work completed after midnight.

## Initial saved results

The first [research digest](reports/20261127-initial/research-digest.md), [channel strategy feedback](reports/20261127-initial/strategy-feedback.md), and [actual Reel audit](reports/20261127-initial/reel-audit.md) are saved. The [source catalogue](sources/sources.json) contains eight sources, including two verified November 2026 publications. Local search failed during this first run; known publisher pages and links provided a useful bounded baseline, not exhaustive recent coverage.

The first practical priorities are to verify recommendation eligibility/material editorial context, review Reel35's opening and context, and resolve Reel31's uncertain subtitle against audio. The visual format itself is consistent in sampled frames. The four-post baseline cannot identify a best length, topic or posting hour. Recommendations are proposed or need verification; no production changes or formal experiments were created.

Fresh-chat kickoff: read this brief, query the main knowledge catalogue, read the source artifact and latest saved strategy report, then run offline analytics status. Report what has changed, which useful recommendations remain unresolved, and the next research or measurement trigger. Fetch public articles when the task requests new research; do not silently refresh account data or make production changes. The existing weekly heartbeat reads this skill and must register each new report/sidecar after saving it; do not create a second schedule to perform registration.

## Review-list follow-up from initial results — 28 November 2026, 23:59 IST

The user requested an updated list for existing Reels. The [new ordered report](reports/20261128-priority-list/strategy-feedback.md) uses the saved data-readiness evidence and existing RR-02/RR-04/RR-05 principles, with no new article discovery or Meta fetch. **RR-11** is a provisional recommendation to prioritize complete explanations of incentives/constraints and test transfer across topics/sources. First five review priorities59/90/93/114/109; second five123/118/56/84/120, with123 header fix first.39/36/130 are explicit repair holds.

Registered/read back report13/version17, RR-11/event27 with validated current draft-version links and snapshots13/14/16. Catalogue now12 sources/13 reports/11 recommendations; FK clean. These are knowledge/review priorities only, not publisher score overrides, approvals, jobs or a new experiment/automation. Earlier reports remain unchanged and the early pattern is not a proven topic/length/slot effect. Next action: actual focused review of the proposed first group and comparable-age measurement after publication.
