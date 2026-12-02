# Automatic quality review and fixed-age queue policy

Accepted design: [DEC-0006](decisions/0006-automatic-quality-performance-queue.md). Build/authorization ticket: [#29](https://github.com/dharmeshprataps/reel-studio/issues/29). The implementation is stacked on [PR #28](https://github.com/dharmeshprataps/reel-studio/pull/28), reviewed base `cff717ee3401a58b158a6df1436c1c0765d62cc2`. Default is **disabled**. Code review does not activate the live catalogue or update automations.

## Operating contract

One existing catalogue owns append-only policy/run/attempt/preparation/evidence/hold/model/plan/evaluation/activation/revision records. Separate mutable control and lease rows select the active policy/plan and actual worker owner. No alternate publisher, model provider, collector, business database or dashboard is added. SQLite `BEGIN IMMEDIATE` serializes budgets, manual decisions, approval and exact-current plan creation. A stale version, file, recipe, captions, rights declaration, latest review event, account identity, manual veto or any existing publication job rejects application.

Target **10 total valid ready cover**, counted once as approved-unused exact-current renders plus valid future automatic-slot jobs. Failed, uncertain, active, old-version, wrong-hash, missing-permission, held and manual-test jobs are excluded. Each run reserves at most 10 distinct inspection attempts and adds at most 5 approvals; all runs share 10 approvals per India calendar day. The legacy assistant helper's five-distinct-review cap remains unchanged. Automatic decisions still add linked `actor=assistant` events, so the daily union may truthfully exceed five.

Actual workers must inspect the material. The helper performs full decode/probe and generates opening, quarter, middle, three-quarter and ending frames plus each configured crop-transition neighborhood. Add `--sample-time SECONDS` for every known caption/camera/ending issue, using **rendered** seconds. This is sampled inspection, never continuous-playback evidence. Read all retained captions and sufficient original question/before/after context. Caption-and-alignment-only is permitted for genuinely clean material and retains `full_audio_audition=false`. Saved caption/boundary/camera concerns cannot be omitted from a receipt. A generic `needs_boundary_check` can be resolved by specific source-context evidence with a positive actual caption-cue/cached-alignment margin and complete answer findings. Zero/uncertain margins and explicit word/tail ambiguities require actual targeted audio findings. Missing tools/evidence produce holds and a shortfall, never fabricated approvals.

Source alignment is not factual verification. An inspector must assess credit, roles, meaning, qualifiers, referents and a complete ending, with specific findings. The independent worker reviews the exact evidence digest, actual artifacts and limitations. The local trusted coordinator supplies their separately authored files. Hashes establish freshness/content binding; they cannot authenticate who operated a tool or prove someone watched/listened. Actual canonical identities and tool observations remain the coordinator's auditable responsibility. These CLI helpers are local trusted-operator tools, not an endpoint for untrusted receipt submission.

Existing explicit reviewed/blocked/archived notes and baseline plan 1's held entries are imported as durable holds on initialization. New explicit manual review notes are preserved atomically too. Holds survive retries/revisions and need a separate authorized resolution with an actual independent receipt. Resolution classifies the original hold explicitly; no word matching in free text clears it. Word/tail ambiguity needs a playable targeted artifact, source range, current render hash and specific audition findings. Header-only and framing resolutions need actual current visual findings. User blocked/archive status and all existing job states still veto automated approval/migration.

## Read-only inspection

Use the reviewed checkout's interpreter/environment and an explicit absolute `--db` path. `status`, `history`, `prepare --dry-run` and `rank --dry-run` use `SQLite mode=ro`, bypass constructors that migrate/import rows, and work before this policy's schema exists. They do not contact Meta or Keychain. Output is JSON; save it outside tracked source if needed.

```sh
python scripts/reel_automatic_review.py --db /absolute/data/reel-library.sqlite3 status
python scripts/reel_automatic_review.py --db /absolute/data/reel-library.sqlite3 prepare --slot morning --dry-run
python scripts/reel_automatic_review.py --db /absolute/data/reel-library.sqlite3 rank --cadence daily --dry-run
python scripts/reel_automatic_review.py --db /absolute/data/reel-library.sqlite3 history
```

Before initialization, read-only status/preview derive virtual holds from actual latest explicit reviews and baseline repair entries without writing. Known held items are listed separately as `held_candidates`, outside automatic inspection selection. Preview exposes selected legacy drafts as `needs_dominant_revision` work items, their original paths, state token, concerns and holds. It never asserts inspection. Candidate preference uses immutable plan 1's order first, then editorial-only score and stable ID. Approved/used/published/vetoed items cannot become new inspection work.

## Reviewed activation and bounded run

The coordinator first records a consistent SQLite backup, current policy/settings/automation pointers, source overlay/dependency hashes and an exact-head approved review/CI receipt. Read the live dry run and current holds. Initialize without activation, seed any additional real holds with `hold`, and normalize only explicitly documented existing source permission through the existing rights API/helper. Initialization does not infer permission from a generic recipe flag.

```sh
python scripts/reel_automatic_review.py --db /absolute/data/reel-library.sqlite3 initialize
python scripts/reel_automatic_review.py --db /absolute/data/reel-library.sqlite3 enable
python scripts/reel_automatic_review.py --db /absolute/data/reel-library.sqlite3 rank --cadence readiness
```

Create an actual run-role manifest JSON. Each artifact reference is `{ "path": "/absolute/path", "sha256": "actual SHA256" }`. `intake_receipt` must contain `agent_id` matching intake; research must contain `researcher_agent` or `agent_id` matching research. `resource_manifest` is the actual resource handoff. The manifest itself contains these actual roles and is hashed by the CLI; registration checks the content. Do not invent role names for workers that have not been created.

```json
{
  "coordinator": "/root",
  "intake": "/root/actual_intake_worker",
  "research": "/root/actual_research_worker",
  "inspection": "/root/actual_media_inspection_worker",
  "review": "/root/actual_independent_review_worker",
  "execution_ticket": "https://github.com/dharmeshprataps/reel-studio/issues/29",
  "intake_receipt": {"path": "/actual/intake.json", "sha256": "actual"},
  "research_receipt": {"path": "/actual/research.json", "sha256": "actual"},
  "resource_manifest": {"path": "/actual/resources.json", "sha256": "actual"}
}
```

```sh
python scripts/reel_automatic_review.py --db /absolute/data/reel-library.sqlite3 prepare --slot morning --roles /actual/roles.json --reel-id 123 --sample-time 12.2 --output-dir /new/inspection-preparation
```

For the first bounded operational activation test use `--slot activation`, which shares all target/day/run budgets and leases but does not consume a future morning/afternoon/evening slot. Bootstrap uses readiness with neutral coefficients until the scheduled morning evaluation; before08, daily/weekly execution returns not-due without consuming that day's evaluation. The durable run is unique per account/local-day/slot/policy. Repeating the same completed slot returns its result. An active or expired/uncertain lease blocks another run; time passing does not prove the prior worker stopped. Finish an incomplete run honestly, or use `recover --run-id ID --owner /root --receipt FILE` only after actual worker reconciliation. Recovery cannot steal another slot's newer lease or resume across a local-day boundary.

Preparation saves an immutable state token and an **unreviewed/hold** template with actual artifact identities. The inspector fills findings and viewed frames/times, source-context artifacts, all-cue caption checks, audio assessment/alignment and any actual targeted audition (current rendered MP4 artifact, its exact render SHA and inspected `render_range`), factual limits, unresolved concerns, credit/role/boundary assessments, and actual `inspection_actor`. Do not generate default all-pass text. Save `decision=approve` only if every concern is resolved; otherwise `decision=hold` plus a specific `hold_reason`. Real holds consume an attempt and are linked to a review event.

```sh
python scripts/reel_automatic_review.py evidence-digest /actual/inspection.json
```

A different actual worker authors `/actual/independent-review.json` with `actor`, `run_id`, `verdict=approved`, the exact `evidence_digest`, specific `findings`, and `reviewed_artifact_sha256` covering every machine/frame/context/caption/alignment/targeted artifact used. They must actually inspect the relevant artifacts. Backend validation requires both separately authored receipt files, their content/identity/digest binding and registered actual roles; inline booleans are insufficient.

```sh
python scripts/reel_automatic_review.py --db /absolute/data/reel-library.sqlite3 apply /actual/inspection.json --review /actual/independent-review.json --run-id ACTUAL_RUN --owner /root --expected-state PREPARATION_TOKEN
python scripts/reel_automatic_review.py --db /absolute/data/reel-library.sqlite3 finish --run-id ACTUAL_RUN --owner /root --state complete --findings 'Actual outcomes, remaining holds and shortfall recorded in the run handoff.'
```

Approval, attributed event, evidence and exact-current queue plan commit together. Concurrent manual decisions win through the state token. Same-evidence retries return the existing event and consume no additional budget, including after completion. Automatic-origin approvals remain account-scoped at ranking, claim and immediately before publish even if the new policy is subsequently disabled. A deliberate later manual approval retains existing manual semantics.

## Selected legacy-format revisions

Do not run a whole-backlog migration. Existing valid older approvals/jobs stay valid and frozen. For one selected **unassigned draft**, record its preview state token, render from cached inputs with no library import, then use the guarded import:

```sh
python -m clip_pipeline qa revise /original/recipe.json --question-layout dominant-v1 --output-dir /new/revision --no-library
python scripts/reel_automatic_review.py --db /absolute/data/reel-library.sqlite3 import-dominant-revision REEL_ID /new/revision/clips/qa-001/recipe.json --expected-state ORIGINAL_TOKEN --actor /root/actual_media_worker
```

The import checks the same original current version/review/rights/status/no-job state under one transaction. It requires the original revision parent and unchanged source, source interval, question, crop, speaker, credit, rights and cached transcript content. Any user approval/job created while encoding causes import to skip. It performs no download, rediscovery or ASR. The new render is unapproved and requires fresh exact-version inspection. Explicit holds persist. A changed cut/caption/crop is a separately accepted editorial revision, not this typography-only importer.

## Daily/weekly model and scheduling

`queue-performance-v1` selects one actual lifetime-views snapshot per distinct confirmed post after actual Meta publication age exceeds 42h: closest to 36h within 30–42h, stable lower snapshot-ID tie. No later lifetime backfill. Representatives freeze on first persisted evaluation. Require count/lifetime/available/finite nonnegative views, exact definition and explicit compatible provider version (`v27.0`); zero is measured, missing is excluded. Keep latest 60 finalized posts. Unknown/changed provider versions require a new reviewed policy compatibility decision, not silent mixing.

No source effect until there are at least 10 posts from 2 sources, with at least 3 source posts and 3 comparator posts. The effect is `5*n/(n+5)*clamp(log2((median_source+1)/(median_all+1)),-1,1)`, bounded ±5. It is an exploratory association, confounded by topic, speaker, duration and slot. Four comparable initial posts therefore produce zero performance adjustment. No watch-time/follower-conversion or extra legacy engagement bonus is applied.

Eligible plan 1 members retain their saved editorial order before other candidates when the saved exact version matches, or a guarded typography-only revision proves the same source/cut/question/captions/editorial inputs. Plans record baseline/current version identities and revision-event lineage. Unknown/materially changed versions are marked `baseline_version_mismatch` and fall back to current editorial order/inspection. The new policy maps position to `max(0,100-2*(position-1))`; this mapping is a declared heuristic, never attributed retroactively to plan 1. Add one source effect. Stable ties use previous position then ID. Each complete five-position group, including positions already consumed by frozen/selected policy jobs, reserves its fifth position for the highest-editorial undercovered source (`n<3`) if available. Readiness/JIT refresh preserves this exploration progress so a novel source is not continually pushed back by one-at-a-time reservations. Quality holds always win.

Daily 08:00 India evaluation and Monday 08:00 rebuild/audit use the same cohort/model; Monday replaces that day's daily execution. The publisher tick checks offline evaluation before credentials, even while posting is paused. Ranking failures expose stale/error status and do not block existing job recovery. 14:00/20:00 replenishment refreshes readiness only, reusing the active coefficients. Same inputs return the same immutable plan. Model changes name actual additional snapshot IDs; candidate-only changes are readiness revisions. If an old plan's exact content recurs after an intervening change, an append-only activation event preserves the full A→B→A history. Weekly no-data audit may add an evaluation event without a new plan/order.

With policy enabled, **InstagramStore.plan**, for every caller, reserves only the next future slot within an inclusive 60-minute horizon. It never catches up missed slots or rewrites existing jobs. Existing five slots/day cap, account/rights/current-version/hash checks and uncertain-job recovery stay in place. Job metadata freezes the actual policy/model/plan IDs and reason snapshot. Unused stock remains rankable. Disabling restores legacy planning behavior, so rollback must preserve the former settings and reconcile any newly assigned jobs normally.

## Automation activation and rollback

Use the app automation tool to update the existing `finish-daily-reel-reviews` ID/thread to 08:00/14:00/20:00 India, using [the prompt](../ops/automatic-review/prompts/finish-daily-reel-reviews.md). Keep `review-five-reels` at 07:00 with [updated stock wording](../ops/automatic-review/prompts/review-five-reels.md). Preserve the existing destination/thread `01a213a0-5c8e-7432-87bf-ecfd0bb478c6`; read back the saved automations. Do not edit automation TOML, create duplicate automations, or change Monday 10:00 `weekly-instagram-reach-research`.

Ongoing stock work uses one deduplicated manual daily operations ticket `RS-AUTO-STOCK-YYYY-MM-DD`, linked to #29, reused at 14:00/20:00. Distinct actual intake/research/inspection/review roles still apply. Pure status/no-action checks and the publisher's internal cached model evaluation do not need artificial tickets. The first bounded activation test reuses #29. A run reports inspected/reviewed/approved/held/skipped plus ready-cover components and shortfall; it never promises five successes.

Rollback: `disable` this policy, restore the captured existing automation/policy configuration through the authorized app tool, retain append-only evidence, and inspect current jobs. Do not overwrite the live DB with an old backup after subsequent jobs, delete evidence, withdraw/replay assigned work automatically, retry an old failed/uncertain job, or alter the publishing slots. The compact existing Instagram portal panel and `/api/instagram/automatic/history` expose stock, policies, actual components/limits, active order, holds, runs and frozen jobs through the existing read/loopback guard.

## Proposed dated commitments and stock cover

[Issue #39](https://github.com/dharmeshprataps/reel-studio/issues/39) adds a proposed backend-only user-directed series control; see [the publishing contract](INSTAGRAM_PUBLISHING.md#proposed-dated-series-backend--issue-39). No live activation is implied. An unassigned exact Reel/version/hash commitment is excluded from ordinary candidates and `eligible_unused`, including with automatic policy disabled. Ready cover exposes `committed_unassigned`, `committed_ready`, `committed_blocked`, `committed_missed` and per-entry reasons separately. These counts do not increase the target cover or approval budget. A valid future scheduled job contributes once through `scheduled_valid`.

Each target uses its own independent readiness and the existing next-slot inclusive 60-minute JIT, five slots, cap, account and recovery gates. Earlier terminal failure/missed delivery creates no new prerequisite for a later target. An active/uncertain prior job retains the existing account-wide claim veto. A blocked committed slot has no generic fallback and no automatic shift or catch-up. The exact manual selection records `user_dated_series` provenance without `queue_policy.policy_version`, so it does not advance the fifth-position exploration offset. Model parameters, fixed-age observations, model identity and saved historical review plans retain their existing definitions.
