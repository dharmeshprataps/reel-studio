# Reel Studio — Library and Reviews

## Purpose

Maintain the catalogue, portal, review workflow, and a reliable supply of approved current renders for the publisher.

## Read first

Read root `AGENTS.md`, `docs/START_HERE.md`, `docs/CURRENT_STATE.md`, `docs/LIBRARY_API.md`, and `docs/DAILY_REEL_REVIEW.md`. Read the Q&A operating contract before actual editorial review.

## Owns

- `clip_pipeline/library.py`, `clip_pipeline/admin/`, library/review routes in `library_server.py`.
- Review-ledger methods in `instagram_queue.py` and `scripts/reel_daily_review.py`.
- Review backlog and evidence, current-version approval, and daily progress reporting.

`library_server.py` also has Instagram routes, and `instagram_queue.py` also has publishing methods. Coordinate method-level changes with Publishing & Reliability rather than treating these whole files as exclusive.

## Daily routine

- Existing heartbeat `review-five-reels`: reminder at 7 am IST.
- Existing heartbeat `finish-daily-reel-reviews`: fallback at 8 am IST.
- Target: five distinct Reels per Asia/Kolkata calendar day, counting the union of user, assistant, and credited legacy review events.
- The fallback reviews only the shortfall. Record actual decisions with the version-bound helper and `--actor assistant`; its atomic cap prevents an extra batch after a concurrent user review.
- Reviewed/approved/blocked/archived decisions count. Opening a video, importing a recipe, or publishing does not count.
- Only approve a render that actually passes inspection. Record limitations and block uncertain content rather than approving to meet a quota.

The existing automations are attached to the original chat until their destination is explicitly updated. Move the existing IDs to this area's real new chat; do not create duplicates. Preserve their prompts and schedules.

## Current next actions

1. Verify the review counter and migrate the two heartbeat destinations once this chat is created.
2. Use the latest proposed review priorities below to build approved stock. A review target is distinct from an approval or publication target; verify the live queue before acting.
3. Keep the current render hash, source permissions, and actual review findings visible. Use cached assets and hand off targeted media fixes to Clip Production.

## Boundaries

A review can approve a clip for the existing authorized scheduler. It does not authorize a manual test post, account switch, schedule change, or replay of an uncertain publication. Do not relabel source permissions beyond the user's stored declaration.

## Fresh-chat kickoff

Onboard read-only, inspect the current daily count and backlog, and report the next five review candidates and the automation destination state. Do not approve a new batch during onboarding; the scheduled fallback remains separately authorized.

## Latest scheduled review — 28 November, 08:10 IST

The authorized fallback completed exactly **five distinct reviews** after checking progress before every recorded decision. Events6–10: Reel34/v36 reviewed (dependent opening), Reel37/v39 approved, Reel38/v40 approved, Reel39/v41 reviewed (get/give subtitle needs confirmation), Reel42/v44 approved. Evidence is saved in `output/daily-review/2026-11-28/`. Actual rendered frame samples, hash/decode, caption/context and selected-render or cached recognition checks support these decisions; full audio audition is not claimed.

The existing worker automatically queued jobs6–8 for Reels37/38/42 at 09:00/12:00/15:00 IST. No manual publication, extra review beyond the five-review target, or schedule change occurred. Remaining18:00/21:00 slots have no approved stock yet. Next focused media work is the self-contained start for Reel34 and targeted subtitle confirmation/correction for Reel39; meeting a future five-successful-post target requires its own approved-stock policy rather than changing the meaning of a completed review.


## Portal status-save compatibility — 28 November 2026, 21:37 IST

User reported The library returned an unreadable response when approving. Direct local PATCH worked; original transport response was not captured. UI now submits exact-version decisions through POST `/api/reels/ID/review`; legacy PATCH is retained and shares atomic review/approval checks. Safe method/HTTP status is shown for non-JSON responses and mutations never automatically retry. Deployed to healthy servicePID6406; browser saved Reel130 as its existing draft status and showed Review status saved. It was not approved or published. User chat approval for Reel131/v192 was explicitly attributed as user event11; job9 has since published and its shared link is saved. 16PythonHTTP and44Node tests pass. See `output/publishing-20261128-reel131/publication-report.json`. Reload old portal tabs to load the new client.

## Initial-results review priorities — 28 November 2026, 23:59 IST

The user requested a new ranked list based on initial posting results. Read [the ordered report](../reach-research/reports/20261128-priority-list/strategy-feedback.md) and its ranked-reels.json/CSV. **First review group:59 →90 →93 →114 →109. Second group:123 →118 →56 →84 →120.** Reel123 needs a shorter on-screen hook before final approval. These are proposed editorial priorities, not approved Reels, a dated posting commitment or publisher score overrides. Every current version remains draft/unassigned, and review still obeys the existing actual inspection and daily-accounting rules.

Hold39 for material get/give subtitle confirmation,36 for opening/name repair,130 for the20/26-billion caption conflict. Once corrected/reviewed,39 is the closest economic-interdependence follow-up and can move near the top. Keep dated9Nov oil/wait-out claims48/52 as contextual reserves, rather than presenting them as newly verified current positions.

Inventory reconciled131 current renders,122 unposted/unassigned. Top10 current versions/hashes checked; retained captions and actual sampled frames inspected, without new audio audition/fact-check or ASR. Baseline matched-age signal37vs42 is provisional and confounded; latest values are still initial cache, now outside six-hour freshness for seven posts. Registered **report13 / version17**, **RR-11 proposed / event27**, exact15 related Reel/version relations and snapshots13/14/16 in the same main catalogue. No approvals, jobs, scores or schedules were changed.

## Saved review page and change discipline — 29 November 2026, 00:15 IST

The requested sorted page is live at **http://127.0.0.1:8878/#priorities/1**; **http://127.0.0.1:8878/#review/59?plan=1** opens the first Reel with the saved order and previous/next context. Plan 1 contains **10 ranked Reels, 3 repair holds and 10 declared criteria**. Read [Review priorities](../../docs/REVIEW_PRIORITIES.md) before importing or interpreting a later revision.

The immutable plan is stored in the existing main database with its exact render identities, parameter definitions and assessments, report versions, recommendation event and metric evidence. Live readiness is shown separately and does not silently reorder or overwrite the saved reasons. Every future change must identify the latest predecessor, change type and reason; changed parameters or policies require a different strategy version. The earlier suggestion to promote Reel 39 after repair must therefore become a documented new readiness revision if adopted, rather than an edit to plan 1. Historical evidence at about 2.46 hours remains an exploratory basis; the **36 hours ±6 hours** rule governs future compatible measurements.

Current deployment: healthy managed service **PID 10270** after the final reload under the publisher lease; **44 Python tests and 55 Node tests** passed. Desktop and 390-pixel phone-width checks confirmed the saved list, parameter/history disclosures, independent video loading and plan-preserving **59 → 90 → 59 → saved order** navigation, with no observed horizontal overflow or console errors. Proof: `output/review-priorities-20261129/verification.json` and adjacent JPEGs. Live counts and foreign keys were checked after deployment. No approval/review decisions, jobs, publisher score overrides or posting-schedule changes were made by this feature. The existing daily review accounting and exact-version approval gates still apply.

### Issue #29 implementation handoff — 29 November 2026

[Automatic quality review](../../docs/AUTOMATIC_REVIEW.md) and [DEC-0006](../../docs/decisions/0006-automatic-quality-performance-queue.md) define the accepted default-disabled stock policy. It uses actual distinct role/inspection/review receipts, durable holds, exact-current transactional application and target10 total ready cover. The shared manual five-review helper is unchanged. Code is isolated on `feature/29-automatic-stock-performance`, stacked on reviewed PR28; local activation and saved automation updates remain coordinator work after exact-head review/CI. No live approval/job/schedule mutation is claimed by this handoff.
