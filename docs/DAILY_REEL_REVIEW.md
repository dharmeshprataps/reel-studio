# Daily five-Reel review

The daily goal is to review **five distinct Reels**, using the **Asia/Kolkata** calendar day. The reminder runs at **7 am IST**; the assistant checks the shortfall at **8 am IST**, before the first 9 am publishing slot. If the day's total is already five, the assistant does not review another batch. If you have reviewed three, the fallback reviews only two.

Use the Reel review page's status control to save **reviewed**, **approved**, **blocked**, or **archived**. Opening or playing a video alone does not record a completed review. A rejection counts as a review without making that Reel publishable. The fallback must inspect actual media and retained context, preserve qualifications, and record honest limitations; it must not approve a poor or uncertain clip merely to meet the target.

## Progress and attribution

`reel_review_events` is an append-only ledger of the Reel ID, exact version, SHA256, reviewer actor, decision, note, and UTC timestamp. Actor values are `user`, `assistant`, and `legacy`. Repeated same-day decisions on the same Reel count once toward the total, even if both actors review it. Actor subtotals can therefore overlap.

Portal status actions default to `user`. A scripted review must explicitly identify `assistant`. Imported recipes, automatic publication, shared-link saves, and draft resets do not create review events. The ledger is separate from `reels.updated_at`, which those unrelated operations can change.

On first installation only, existing valid render approvals are copied as `legacy`, retaining their original approval times. Their reviewer identity is unknown. They count toward that day's total, but they are never presented as user or assistant actions. Later approvals made outside the attributed review path are not inferred or backfilled.

## Local helper

These commands use the existing local database and make no Meta requests:

```sh
.venv/bin/python scripts/reel_daily_review.py status
.venv/bin/python scripts/reel_daily_review.py status --date 2026-11-27
.venv/bin/python scripts/reel_daily_review.py decide REEL_ID --version-id VERSION_ID --decision reviewed --actor assistant --note 'Describe the exact media inspected, findings, and any unresolved audio or caption checks.'
```

Put `--db PATH` before the command to use a different catalogue. Status returns the day's total, actor breakdown, remaining count, event evidence, and up to ten ranked draft candidates with version IDs and media/recipe paths. Reels with any existing Instagram job are excluded from that candidate list so a review cannot revive a used or uncertain publishing job.

The helper does **not** perform media review itself. Save a decision only after inspection. `approved` also requires the current file hash to match the saved render. Status, render approval or withdrawal, and the event are committed together. A stale version, changed file, invalid actor, or failed approval leaves all of them unchanged.

For `--actor assistant`, the helper checks the five-Reel union total inside the same write transaction as the decision. Once the target is met, it returns `skipped: true` without changing the Reel or creating an event. This also handles a user finishing reviews while the assistant is inspecting a candidate. Users can review more than five; that limit applies to the daily fallback, not to manual work.

The portal API keeps its existing plain Reel response. `PATCH /api/reels/{id}` additionally accepts `review_actor` (`user` by default) and `review_note`, with the existing `status` and optional `version_id`. Automations should use the helper so the daily assistant cap is enforced. Direct API review actions do not have a global daily cap.

This review workflow does not upload a test post, change source permission declarations, enable or disable publishing, or alter publishing times. The existing publisher can select newly approved, rights-cleared versions under its saved schedule. Codex and the Mac need to be available for the reminder and fallback runs; a missed review run is not evidence that five reviews occurred.
