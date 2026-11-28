# Saved review priorities and strategy parameters

The **Review priorities** page presents an ordered list from a saved insight-led strategy. It uses the same `data/reel-library.sqlite3` catalogue as production, reviews, analytics and publishing.

Open `http://127.0.0.1:8878/#priorities` for the latest saved order, or bookmark `/#priorities/PLAN_ID` for a particular immutable plan. A review link such as `/#review/59?plan=1` retains its plan context, position, rationale, qualifications and previous/next navigation. Opening or navigating the list does not approve or publish a Reel.

## What is recorded

- Strategy key and version, saved time, predecessor, change type and reason.
- Named parameters, definitions, roles and statuses. Editorial gates are distinct from provisional performance hypotheses and measurement rules. No numeric weights or view forecasts are invented.
- Frozen positions, exact Reel/render IDs and hashes, per-Reel parameter assessments, reasons, necessary qualifications and repair requirements.
- Immutable report version, recommendation event and actual metric snapshot references, including the age/comparability limitations of the original evidence.
- Parameter and position differences against the previous saved plan, with every earlier order still readable.

The first order comes from the 28 November initial-results list: **59, 90, 93, 114, 109, 123, 118, 56, 84, 120**. Repair holds **39, 36 and 130** remain separate. Reel 123 needs its shorter header before final approval. Tracking begins with this baseline; older position changes that were never recorded are not reconstructed.

## Keep priority separate from readiness

Current status, posting-job assignment, current render version and missing-media checks are overlaid when the page loads. They do not rewrite the stored position or rationale. A newly published Reel stays in the saved order with its current status. A changed render is flagged because the older rationale refers to a different exact version. A subtitle repair is a readiness change, not evidence that the audience disliked a topic.

The initial comparison used captures at approximately 2.46 hours. The proposed future measurement window is **36 hours ±6 hours**; it was not retroactively applied to the initial pair. The current hypothesis is to repeat concrete explanations of incentives and constraints across topics and sources. Topic, speaker, source, duration, slot and initial distribution remain confounded. Retention and follower-conversion fields are excluded while unavailable or unverified.

## Change discipline

Create a new plan revision when the authorized work calls for a changed order. Read the latest saved plan and history first. A revision must name its latest predecessor and explain its change type:

- `new_evidence`: additional actual metric snapshots and a stated comparison window are required.
- `readiness_update`: a documented repair or current-render readiness change.
- `correction`: a correction of the recorded interpretation or data use.
- `editorial_revision`: explicitly labelled reconsideration, rather than a claim of newly measured performance.

Changing parameters or policies requires a different strategy version. A previously used version label cannot be reused for different definitions. Identical repeated imports are idempotent; timestamps and local artifact-path noise do not manufacture another decision. The stored plans, entries and evidence relations reject updates and deletion at the database level. There is no automatic reranking from new view counts.

These controls preserve the reasoning behind a decision; they do not turn a small exploratory sample into a controlled experiment. The existing experiment workflow remains separate.

## Storage and read API

| Table | Purpose |
| --- | --- |
| `review_priority_plans` | Immutable strategy/parameter snapshots, predecessor, change reason and exact knowledge provenance |
| `review_priority_entries` | Ranked and held Reel/render/hash records, per-parameter reasons and saved positions |
| `review_priority_snapshots` | Physical relations to the actual cached Instagram metric observations |

| Endpoint | Purpose |
| --- | --- |
| `GET /api/review-priorities/plans` | Saved plans for the active account; optional `account_id` scopes the read |
| `GET /api/review-priorities/plans/ID` | One saved order, parameters, history, differences and current readiness |
| `GET /api/review-priorities/plans/ID/reels/REEL_ID` | Context and previous/next entries for the review page |

The endpoints use the existing loopback guard, make no provider or credential calls and accept no plan-mutation HTTP route. Authorized local imports use `ReviewPriorityStore.import_plan(payload)` or `.venv/bin/python scripts/reel_review_priorities.py import PATH`. The same CLI offers `list`, `show` and `context`; use `--help` for their arguments. Imports validate account/evidence relations, exact current render identities and actual MP4 hashes. The seed is `output/review-priorities-20261129/plan-v1.json`; JSON is an import artifact, while the database is the management record.

Publishing settings, review decisions, source permissions and publisher score overrides remain separate. A new order does not approve media or change the five daily posting slots.
