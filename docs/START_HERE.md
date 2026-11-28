# Reel Studio — start here

This file is the entry point for every new chat working on Reel Studio. The project is a reusable question-and-answer Reel workflow for **any speaker**, with a local review library and a live Instagram publisher.

## Read in this order

1. Read the root `AGENTS.md` for the current operating rules and user permissions.
2. Read [CURRENT_STATE.md](CURRENT_STATE.md). Its dated snapshot is orientation; refresh live state before operational work.
3. Read the brief for your work area below and only the relevant operating documentation.
4. Check the current files and database before changing them. A previous chat is background, not the source of truth.

## Work areas

| Area | Use it for | Brief |
| --- | --- | --- |
| Project Hub | Priorities, roadmap, decisions, cross-area handoffs | [Project Hub](../subprojects/project-hub/BRIEF.md) |
| Clip Production | YouTube intake, Q&A selection, subtitles, crop, rendering | [Clip Production](../subprojects/clip-production/BRIEF.md) |
| Library & Review | Portal, catalogue, review decisions, daily review routine | [Library & Review](../subprojects/library-review/BRIEF.md) |
| Publishing & Reliability | Instagram, queue, delivery failures, credentials, service uptime | [Publishing & Reliability](../subprojects/publishing-reliability/BRIEF.md) |
| Analytics & Insights | Local metric history, Reel performance reports, evidence-based conclusions and experiments | [Analytics & Insights](../subprojects/analytics-insights/BRIEF.md) |
| Reach Research | New published guidance, source library, and evidence-linked recommendations for this channel | [Reach Research](../subprojects/reach-research/BRIEF.md) |
| Engineering queue | GitHub tickets, research, isolated implementation and independent PR review | [Development workflow](DEVELOPMENT_WORKFLOW.md) |

## Shared live resources

- Workspace: `/Users/dharmesh/Documents/Codex/2026-11-25-hi-we-need-to-start-a`.
- Python: the workspace's `.venv/bin/python`.
- Database: `data/reel-library.sqlite3`; there is one live catalogue and publishing ledger.
- Admin portal: `http://127.0.0.1:8878/`; publishing page: `/#instagram`; individual reviews: `/#review/REEL_ID`.
- Source/render caches: `.cache/`, `output/`, and existing source folders referenced by saved recipes. Reuse them.
- Credentials: macOS Keychain, scoped to the database's absolute path. Never copy secrets to a handoff, prompt, log, or new database.
- Local public-web research: the user's local Firecrawl service; see root instructions. Keep port 3002 untouched.

These work areas are organizational boundaries over the same codebase. Do not move the live workspace, duplicate the database, create a second publisher, or reinstall models merely to start a fresh chat.

## Current product rules

The Q&A edit has one persistent top question, the direct answer, necessary qualifications, original footage/voice, readable subtitles, and publisher/show/date credit, exported as 1080 × 1920 MP4. Use captions first and cached selected-neighborhood recognition only when needed. A known moment skips discovery; a visual revision uses the saved recipe.

The user has declared permission for every YouTube video they explicitly supply. Preserve that declaration and its provenance. It does not automatically cover sources independently found by the system.

Instagram publishing is live for `@indianrightwing_geopolitics`. Only source-cleared, current-version-approved renders enter the queue. The daily cap is five; insufficient approved stock can produce fewer posts. An upload is not a published post, and an ambiguous publication is not safe to replay.

## Before ending work

- Update your area brief's next action and the shared current-state document when the change is material.
- Record changed files, the exact render or job IDs involved, validation performed, and unresolved issues.
- Keep one task per chat. Coordinate before touching shared methods in `instagram_queue.py` or routes in `library_server.py`.
- Start newly created area chats with a read-only onboarding check. Begin edits or live actions only from a concrete user request or the existing explicitly authorized scheduled workflow.

## Operating references

- [Q&A operating contract](QA_REEL_WORKFLOW.md), [Q&A CLI](QA_PIPELINE.md), [visual reference](QA_VISUAL_REFERENCE.md).
- [Library API and portal](LIBRARY_API.md), [daily review workflow](DAILY_REEL_REVIEW.md).
- [Instagram publishing and recovery](INSTAGRAM_PUBLISHING.md).
- [Local analytics, reports, and skills](ANALYTICS.md).
- [Shared management database and knowledge links](MANAGEMENT_DATA_MODEL.md).
- [Engineering queue and agent contract](../ops/development/COORDINATOR.md), [resources](../resources/README.md), [decision log](decisions/README.md).
- [Current architecture](ARCHITECTURE.md), [project roadmap](PROJECT_PLAN.md).
