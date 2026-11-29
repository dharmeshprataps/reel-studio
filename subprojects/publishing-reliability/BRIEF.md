# Reel Studio — Publishing and Reliability

## Purpose

Operate the live Instagram connection and durable delivery queue. Resolve missed/failed jobs without duplicate publication and maintain service availability.

## Read first

Read root `AGENTS.md`, `docs/START_HERE.md`, `docs/CURRENT_STATE.md`, and `docs/INSTAGRAM_PUBLISHING.md`.

## Owns

- `instagram_client.py`, `instagram_service.py`, publishing methods in `instagram_queue.py`.
- `instagram_secrets.py`, `instagram_callback.py`, `publisher_power.py`.
- `scripts/instagram_publisher.py`, `scripts/reel_library_service.py`, Instagram routes in `library_server.py`.

Coordinate shared-file changes with Library & Review. Credentials stay in the existing macOS Keychain service; the database path is part of that identity.

## Existing operating contract

The authorized account is `@indianrightwing_geopolitics`; five daily slots are 09:00, 12:00, 15:00, 18:00, and 21:00 IST. Scheduling is enabled. Current-version approval and source permission are checked before publication. An uncertain result is held for reconciliation; successful media IDs/permalinks are saved before any action that could otherwise replay a post.

The managed background service prevents idle system sleep while publishing is enabled, using an owned macOS helper. Display sleep remains allowed. This is not login startup, protection against explicit shutdown, or a public hosting service. Keep port 3002 untouched.

## First issue to investigate

At the 27 November evening snapshot, job #4 / Reel #33 / version #35, “What does real diplomacy look like?”, failed at the 15:00 slot with:

> Video upload was interrupted; its saved container requires reconciliation

Its saved container ID is `17868300171693428`; the database has no media ID or permalink. Refresh live state, then inspect that existing container before attempting recovery. A local failed record alone is not a reason to upload again. This error is **different** from a pre-publication processing timeout. The existing narrow `resume` command must not be applied blindly: it accepts only an exact timeout, unchanged account/render/rights, and the original local day. A remotely published container requires reconciliation, not republishing.

The earlier 9 am processing timeout was recovered using its original container. The worker now polls Meta before applying the processing timeout and starts that timer after upload completion. Do not regress these protections.

## Fresh-chat kickoff

Onboard read-only, refresh service/queue state, and produce a safe diagnosis and next step for job #4. Do not upload, publish, replay, restart, or change the schedule during onboarding. Preserve the user's existing publishing authorization for subsequent explicit operational work.

## Latest diagnosis — 28 November 2026, 02:07 IST

The live publisher is running, enabled and healthy. There are four confirmed published jobs, one failed job, zero queued jobs and zero unused eligible Reels. The 125 remaining unassigned Reels are drafts. The sole approved Reel is already bound to failed job4 and cannot be treated as unused stock.

Job4's upload began at about 15:00:10 IST on 27 November and failed roughly 36 seconds later, with no upload-completed/processing-start timestamp. A read-only Meta check around 02:04 IST on 28 November returned `IN_PROGRESS` for the existing container `17868300171693428`. This is not publication confirmation or a successful recovery. The historical generic error cannot establish the original cause.

The cap counts noncancelled job reservations, including the initial manual test and failed job. On 27 November, the test plus the four scheduled attempts consumed five reservations, so the 21:00 slot did not create a replacement job. Five reservations are not a guarantee of five successful publications.

The review heartbeats actually ran on 27 November: the reminder at about 07:04 IST and fallback starting about 08:06 IST both found the five initial legacy approvals already met that day's review target. They made no extra review decisions. At 02:07 IST on 28 November, today's count is zero and the 07:00/08:00 review runs are not due yet. Five completed reviews can include rejected/blocked clips; it is not a guarantee of five newly approved renders.

A targeted diagnostic bug was fixed: `InstagramAPIError`/`LibraryError` inherit `ValueError`, and the upload handler had flattened controlled Meta rejections into the generic interrupted-upload message. It now preserves controlled HTTP failures and safe numeric codes (also in the saved error message), while redacting provider text and retaining transport reconciliation guards. All 146 focused Instagram tests passed. The managed service reloaded the fix and is healthy, PID 74677 at the check. No upload, publication, retry, review, approval or schedule change was performed; job 4 remains unresolved.

Next operational work: reconcile the saved container without replaying blindly, and ensure suitable reviewed stock exists before scheduled posting. The narrow same-day processing-timeout `resume` command still does not apply to this interrupted-upload job or next-day recovery.

## Deeper investigation — 28 November, 02:25 IST

Read the registered [forensic report](../analytics-insights/reports/20261128-upload-diagnosis/insights.md). The exact approved MP4 matches its hash and passes a full decode; its encoding matches all four published clips. Scoped power/Wi-Fi/service logs do not support a sleep or recorded link-down cause. The historical specific exception/HTTP reply was discarded, so its exact trigger remains undetermined.

One separate unpublished diagnostic container, `17868404796693428`, accepted the same 15,104,872-byte MP4: HTTP 200, success true, then FINISHED after 25.635 seconds. Its first tracing attempt stopped before video transmission; the wrapper was corrected and the same zero-byte container reused. The diagnostic caption differs from the real post, and this later test does not reproduce historical provider/network conditions. No public post was created; the diagnostic container is not assigned to the publisher and must not be treated as the recovered job. The original container still returned IN_PROGRESS on a normal read at 02:19 IST. An optional copyright-field read failed HTTP 500/code 1; it supplies no evidence of a copyright block. Current quota was 3/100 in the rolling 24-hour window.

Safe upload diagnostics now persist in job metadata on future failures: stage, elapsed time, bytes from completed send calls, file size, allowed exception/errno and provider details. They do not assert remote byte receipt or save raw messages/tokens/URLs. 150 focused tests passed. The service loaded this change and is healthy, PID 76843 at 02:25 IST; all five existing jobs, approvals and posting settings remain unchanged. The investigation is saved as the sixth management report. The original failed job remains unresolved.

## Follow-up — 28 November, 08:10 IST

One fresh scoped GET at 08:09:10 IST still shows original job4 container `IN_PROGRESS`, without an error code or received-byte evidence. The exact historical trigger remains unresolved; no upload, replay or publication was performed. The existing diagnostic corrections preserve future error details but cannot reconstruct the old reply.

Today's authorized daily review has now recorded five decisions: Reel34 reviewed (dependent opening), Reel37 approved, Reel38 approved, Reel39 reviewed (get/give subtitle), Reel42 approved. The existing worker automatically created jobs6–8 for Reels37/38/42 at 09:00/12:00/15:00 IST. Ledger: four published, one failed, three scheduled; no approved-unused buffer. Worker and idle-sleep guard are healthy. Review evidence is under `output/daily-review/2026-11-28/`; the [registered forensic report](../analytics-insights/reports/20261128-upload-diagnosis/insights.md) includes the fresh diagnosis.

Next implementation work should distinguish a target of approved stock from a count of completed reviews and define safe terminal-failure recovery/daily-success accounting before changing cap semantics. Preserve the original failed reservation and do not publish the diagnostic container. There was no change to the existing schedule or recovery rules during this follow-up.


## Reel 131 publication and portal fix — 28 November 2026, 21:37 IST

- User explicitly approved the delivered tariff Reel and requested immediate posting. The portal had not saved approval; exact **version192/hash c980d2e9…** was recorded as **user review event11** under that instruction. Source9 standing permission declaration retained.
- Published **job9 / Reel131 / version192** at approximately **21:34 IST**: https://www.instagram.com/reel/DgSowVzxJZa/, media **18123267119082731**. The local library status and shared link were read back, and account/caption/actual video were verified in Instagram UI. Only one durable job exists for the Reel.
- Initial upload response was HTTP400/ProcessingFailedError after all8840269bytes were sent. Positive scoped status reads of the same container17868557766693428 returned FINISHED. Under the worker lease, account/paused state/current approval/hash/rights and lack of prior publication were rechecked; the same job/container advanced to processing with prior-error provenance preserved, then published via the normal manual path. No second upload/container, job4 replay or generic retry-policy expansion. Evidence: `output/publishing-20261128-reel131/`.
- Portal status-save compatibility fix deployed: POST `/api/reels/ID/review`, same atomic validation as retained PATCH; UI sends exact current version. Non-JSON failures now show safe method/HTTP status and discourage blind retry. Original preview/intermediary cause remains unverified because the failing response was not captured; direct localhost PATCH succeeded. Browser test saved an existing draft as draft and displayed Review status saved, without approval or publication.
- **16 Python HTTP tests +44 Node admin/Instagram tests pass**; FK check clean. Service reloaded only after terminal publication with no active/uncertain jobs. Managed PID6406 healthy, worker/idle-sleep guard active, all original five IST slots/ranking restored enabled. Current ledger8published/1failed/0queued/0uncertain; eligible-unused stock remains0. Old failed job4 is unchanged.

### Issue #29 queue policy handoff — 29 November 2026

The default-disabled [automatic policy](../../docs/AUTOMATIC_REVIEW.md) centralizes a next-future-slot-only60-minute planning horizon in `InstagramStore.plan` for every caller. Existing jobs remain frozen with their original metadata; new jobs save policy/model/plan reasons. Offline08:00 cached daily/Monday-weekly evaluation runs before credentials and preserves recovery on rank failure. Automatic approvals retain account-origin gates even when policy is later disabled. Existing five slots/cap/claim/version/hash/rights/reconciliation guards remain authoritative. Activation requires coordinator backup, independently reviewed head and read-back evidence.
