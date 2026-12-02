# Instagram connection and five daily Reels

Open **http://127.0.0.1:8878/#instagram** in the local Reel Studio. The default target is `@indianrightwing_geopolitics`. Check the portal's live connection status to see whether a Meta app and Instagram account are configured and authorized. The service obtains authorization through Meta and stores credentials in macOS Keychain. Posting starts disabled and follows the saved schedule only after the account and eligible Reels are ready.

## One-time account setup

The implemented route is **Facebook Login for Business → linked Instagram professional account → resumable local MP4 upload**. This avoids a public media server or tunnel. Meta's current publishing documentation limits resumable upload to the Facebook Login for Business route; Instagram Login alone needs a publicly accessible video URL.

1. Use an Instagram **Creator or Business** account connected to a Facebook Page that the authorizing Facebook user can manage or create content for.
2. In the [Meta developer dashboard](https://developers.facebook.com/apps/), configure an app for Facebook Login for Business and Instagram API access. For your own account in development, the authorizing user/account must have the appropriate app roles and Page access. Serving unrelated accounts requires the relevant Meta access/review process.
3. Request these permissions: `instagram_basic`, `instagram_content_publish`, `pages_show_list`, `pages_read_engagement`, and `instagram_manage_insights`. A Business Login configuration should use a **User access token** and code response. If using a configuration ID, it replaces the explicit scope list in the authorization URL. The service checks the actual granted permissions before saving the connection.
4. Add the exact valid OAuth redirect URI `https://localhost:8879/instagram/callback` in the Meta app configuration. The default Graph API version is `v27.0`, verified against the current official documentation on 26 November 2026. Meta must accept the registered callback for this particular app; a successful local TLS check does not test Meta's registration rules.
5. In Reel Studio, choose **Set up Meta app**, enter the app ID and secret, optional Business Login configuration ID, callback URL, and expected Instagram username, then save. Blank secret retains the saved secret only for the same app ID. Saving settings pauses publishing.
6. The service starts an HTTPS listener on loopback port 8879. Its self-signed localhost certificate/key live in `data/instagram-tls/`, with directory mode 700 and private-key mode 600. No system certificate trust or public listener is installed. Open the callback address yourself and inspect the local certificate before connecting; the browser may show a warning requiring your action. The HTTP admin portal remains on port 8878. Port 3002 is untouched.
7. Choose **Connect Instagram**. The browser goes to Meta's official authorization page. Sign in there, choose the Facebook Page connected to the target account, and grant the requested permissions. The server matches the exact Instagram username; it never silently selects a different account. A callback failure is shown visibly. An optional local form accepts the full returned callback URL if the automatic return cannot complete; this is not a request to paste codes or secrets into chat.

An optional **Facebook Page ID** connection field identifies an already-known Page when Meta's `/me/accounts` enumeration omits a business-assigned Page. It is empty by default and must be entered deliberately. When provided, it also excludes other Page IDs from normal enumeration. The normal route accepts documented content/full-control tasks, including `PROFILE_PLUS_CREATE_CONTENT` and `PROFILE_PLUS_FULL_CONTROL`.

If normal discovery finds no match, direct discovery requires the exact configured Page ID, a nonempty Page token, its `instagram_business_account` association, and the exact target username on the documented IGUser node. The profile query uses the Facebook User token and only `id,username`; this API does not expose `account_type`. The saved classification is `PROFESSIONAL`, without inferring a Business-versus-Creator subtype. It never substitutes `connected_instagram_account`.

Content access requires separate evidence: `can_post` explicitly true; a bounded Page roles query matching the authenticated User ID with `is_active` explicitly true and a documented content/full-control task; or, after exact Instagram identity is verified, a successful Instagram `content_publishing_limit` preflight with nonnegative integer usage and positive integer quota total/duration. An absent business-assigned person or denied roles lookup proves nothing by itself. The client returns the distinct basis as `can_post`, `active_user_content_role`, or `publishing_limit_preflight`. The preflight checks the already-requested Instagram publishing permissions and accepts exhausted quota as an authorized read; it does not upload or publish. Denied or malformed responses fail closed. All five permissions remain required, no scopes are added, and the optional Page ID is bound into OAuth state. Changing it requires a fresh Connect Instagram flow. References: [Page fields](https://developers.facebook.com/docs/graph-api/reference/page/), [Page roles](https://developers.facebook.com/docs/graph-api/reference/page/roles/), [Instagram publishing-limit preflight](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/content_publishing_limit).

The application secret and both long-lived User and derived Page credentials are saved through the macOS Security framework in **Keychain**, scoped to this catalogue's absolute path. SQLite, browser storage, subprocess arguments, and admin responses do not contain tokens or app secrets. The worker uses the User token where endpoint documentation requires it. User grants normally last about 60 days and can be invalidated sooner; reconnect when authorization expires. There is no promise of permanent login or automatic renewal of an expired Facebook User grant. Disconnect pauses posting and removes the account credential from Keychain; the app configuration remains available for a future connection.

Official setup references: [Instagram API with Facebook Login](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-facebook-login/get-started), [Facebook Login for Business](https://developers.facebook.com/documentation/facebook-login/facebook-login-for-business), [Login security](https://developers.facebook.com/documentation/facebook-login/security), [Long-lived tokens](https://developers.facebook.com/documentation/facebook-login/guides/access-tokens/get-long-lived).

## Readiness and daily operation

The existing library keeps its draft/review and reuse information. Before a Reel can enter this posting queue:

- Review the current rendered MP4 and save its status as **approved**. Approval records the current version ID and SHA256. A later revision requires approval again, even if the logical Reel keeps an approved status.
- Record a source permission declaration and its basis using **Source reuse permissions**. Existing `unverified` rights are preserved until an explicit declaration is saved. Do not use a declaration to imply rights that have not been obtained.
- Connect the intended account and save the publishing schedule with **Enable automatic daily publishing** selected.

The default slots are **09:00, 12:00, 15:00, 18:00, and 21:00 in Asia/Kolkata**. All five can be changed in the portal. Planning looks ahead two local calendar days and chooses the strongest remaining eligible Reels. A partial first day uses only future slots. A day with fewer eligible clips can have fewer than five posts; the worker does not invent filler or bypass readiness.

The Mac must be online and running the local service. On macOS, the long-running publisher keeps an owned `caffeinate -i -w SERVER_PID` helper active while saved automatic publishing is enabled. It prevents automatic idle system sleep while allowing the display to sleep. Pausing publishing or closing the service releases the helper; tying it to the server PID also releases the assertion after an unexpected server exit. A dead helper is retried on a later worker tick, and its active/error state is available in the publisher status. This does not change global power preferences or install automatic startup at login, and it does not override deliberate Sleep, shutdown, or restart. Start the service again after restarting the Mac. If the Mac was offline/asleep, unclaimed slots over 15 minutes late are skipped rather than published in a catch-up burst.

The worker checks every 30 seconds, streams the selected local MP4 directly to Meta, polls processing approximately once per minute, then publishes. Each job holds a particular version/path/hash and caption including the question, speaker where recorded, and source credit. It rechecks approval, current version, and source permission immediately before publishing. Successful publication atomically records the Instagram media ID/permalink, creates a library shared link, and changes the Reel to published.

An uncertain publish response is held for reconciliation. The worker never retries the publication blindly. If a media ID was already saved, it can retry fetching the link without republishing. Otherwise use the reconciliation CLI/API with the existing post's numeric media ID; the service verifies it belongs to the connected account and matches the saved question when a caption is available. An uncertain job holds subsequent claims until resolved. A process-wide file lease also prevents a CLI tick from racing the portal worker.

## Selection and performance

New jobs use the [contextual-caption and series contract](EDITORIAL_PRESENTATION.md): exact-source/render-bound reviewed context where available, original question, speaker, complete source/date credit, public interview reference and a useful discussion prompt. Existing queued/published job captions remain their saved snapshots. This does not alter the MP4, review approval, source permissions, rank or schedule.

Initial scores are an **editorial ordering**, not measured popularity or a forecast of views. They use saved editorial/model scores or curated priority, recorded opening/ending evidence, a short question hook, and compact duration. Neutral defaults are explicit. The rank explanations and blockers are visible separately. An explicit editorial score can be saved through the API.

After actual posts have data, the shared analytics collector reads `views`, `reach`, `likes`, `comments`, `saved`, `shares`, `total_interactions`, `ig_reels_avg_watch_time`, and `ig_reels_video_view_total_time` as available. It preserves append-only local snapshots and mirrors newly available values into the existing latest-result cache. Empty insights remain unavailable rather than being turned into zero. Meta notes that data can lag up to 48 hours. The queue adds only its existing bounded adjustment from measured per-source performance after enough samples are available; analytics does not change that formula. Metrics refresh every six hours while publishing is enabled, or through **Refresh results**. [Local analytics reports](ANALYTICS.md) use saved observations without contacting Meta. Watch-time values retain unverified units and are not presented as seconds or retention percentages.

Publishing references: [Content publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing), [Media creation and resumable upload](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/media), [Container status](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-container), [Media publish](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/media_publish), [Media insights](https://developers.facebook.com/documentation/instagram-platform/reference/instagram-media/insights).

## CLI and service

Normal operation only needs the existing Reel library service; it starts the publisher in the same managed process:

```sh
.venv/bin/python scripts/reel_library_service.py start --json
```

An additional script supports headless inspection, one worker advancement, metrics, pause, and reconciliation:

```sh
.venv/bin/python scripts/instagram_publisher.py status
.venv/bin/python scripts/instagram_publisher.py plan
.venv/bin/python scripts/instagram_publisher.py tick
.venv/bin/python scripts/instagram_publisher.py metrics
.venv/bin/python scripts/instagram_publisher.py pause
.venv/bin/python scripts/instagram_publisher.py resume JOB_ID
.venv/bin/python scripts/instagram_publisher.py reconcile JOB_ID EXISTING_MEDIA_ID
```

`resume JOB_ID` is an explicit recovery for a failed pre-publication processing timeout.
It checks the same saved Meta container and never creates or uploads a replacement.
The schedule must be enabled, the connected account unchanged, the job still on its
original local calendar day, and the current approval, source rights, render version,
and actual MP4 hash must still match. A finished container can publish after these
checks. An in-progress container remains failed with `resume_pending: true`, ready
for another explicit check; an already-published container is held for reconciliation.
Other failures and ambiguous publications cannot use this recovery route. The worker
always queries container status before applying its processing time limit, and the
processing budget starts after the upload actually completes.

For an explicitly requested single live test, keep automatic publishing paused and run
`.venv/bin/python scripts/instagram_publisher.py test-post REEL_ID --version-id VERSION_ID`.
It requires the same confirmed source rights and current render approval as the scheduled queue.
Each invocation advances only that durable test job; repeat the same command while it is
uploading or processing, respecting the saved one-minute processing poll interval. It never
plans other Reels or enables daily posting. A published, failed, or ambiguous test is returned
instead of creating a replacement container. Inspect/reconcile an uncertain result before
doing anything else. The test counts toward that local day's five-post limit. Verify its
published permalink before enabling the regular schedule. The equivalent local API is
`POST /api/instagram/reels/REEL_ID/test-post` with optional `{"version_id": VERSION_ID}`.

`run` starts a foreground worker when not using the portal service. It respects the same saved enabled flag; it does not enable posting. `--db PATH` before the command chooses a different catalogue. Failed/skipped jobs remain in history and are not silently re-enqueued as duplicate Reel jobs.

## Persistence and endpoints

The same SQLite catalogue gains `instagram_accounts`, `instagram_settings`, `instagram_oauth_states`, `instagram_source_rights`, `instagram_editorial_scores`, `instagram_version_approvals`, `instagram_jobs`, and `instagram_metrics`. Accounts/configuration are nonsecret; OAuth states are stored only as expiring single-use hashes. Jobs store account/Reel/render relations, the MP4 hash/path, scheduled UTC time plus local day/slot/timezone, score explanations, durable publishing phase, container/media IDs, error, and final link. Actual media stays in local files.

The existing loopback Host/same-origin JSON guards apply to these admin APIs:

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/api/instagram/status` | Redacted connection, ranking, queue, metrics, and worker state |
| POST | `/api/instagram/config` | Save nonsecret app configuration; write app secret to Keychain |
| POST | `/api/instagram/connect` | Create expiring OAuth state and official authorization URL |
| POST | `/api/instagram/complete` | Complete a deliberately supplied matching callback URL |
| POST | `/api/instagram/disconnect` | Pause and remove saved account grant |
| POST | `/api/instagram/schedule` | Save exactly five slots, timezone, ranking mode, enabled flag |
| POST | `/api/instagram/queue/plan` | Plan future slots for eligible Reels |
| POST | `/api/instagram/metrics/refresh` | Fetch available insights on tracked published posts |
| POST | `/api/instagram/sources/{id}/rights` | Save an explicit source permission declaration/evidence |
| POST | `/api/instagram/reels/{id}/score` | Save a 0–100 editorial override and note |
| POST | `/api/instagram/reels/{id}/test-post` | Create or advance exactly one explicit approved test while daily posting stays paused |
| POST | `/api/instagram/jobs/{id}/reconcile` | Bind an existing owned Instagram media ID without reposting |
| POST | `/api/instagram/jobs/{id}/resume` | Explicit same-day recovery of the saved container after a pre-publication processing timeout |

The HTTPS listener accepts only `/instagram/callback` on localhost; it does not expose the catalogue or MP4 files. The HTTP portal refuses to exchange OAuth callback codes through its HTTP callback route.

## Verification and current setup state

Implementation tests use temporary catalogues, fake credentials, and simulated Meta responses. All 331 Python tests and 31 frontend tests passed after integration. Additional checks verified actual Keychain write/read/delete using a disposable nonsecret item, a real temporary local HTTPS callback with its generated certificate explicitly trusted by the test client, the live portal's paused/unconfigured state, desktop rendering, and a phone-sized layout without horizontal overflow. The automated tests do not perform live Meta authorization, upload, or publication. A successful live connection or publishing-limit preflight is separate from a tested upload/publication.

A pre-feature database backup was saved under `data/backups/before-instagram-*.sqlite3`. The existing eight sources, 130 draft Reels, 190 versions, and zero shared links remained unchanged. Check the live portal for current account authorization, source permission declarations, render approvals, queue contents, and schedule state; these are not fixed documentation snapshots.

## Proposed dated series backend — issue #39

This backend proposal is developed against the automatic queue policy in PR #30. It does not activate the feature, migrate the live catalogue, approve media, confirm source permission, enable posting, or change timers. The operational delimitation request remains separately gated in [issue #38](https://github.com/dharmeshprataps/reel-studio/issues/38).

A dated series records exact account, Reel, current render version and actual SHA-256 identities, plus a stable operator-selected `series_key`, an IANA timezone, an aware `not_before`, authorization note and truthful actor. Registering an unapproved or rights-pending draft is allowed; every normal readiness gate still applies at reservation, claim and publication. The database stores immutable series/entry identities and append-only state events. Registration creates no jobs.

Entries have contiguous sequence numbers and strictly increasing explicit targets, each using one of the current five daily slots. Each entry is independently ready: an earlier failed, skipped or missed entry does not itself block a later entry. Existing account-wide active/uncertain claim and recovery guards still apply. No target shifts, automatic retries, catch-up jobs or substitute Reels are created. Targets must be future at initial registration, unambiguous real wall times, within a span of 30 local dates, with at most 30 entries; `not_before` cannot exceed the first target.

Committed Reels stay outside generic selection, including when automatic policy is off or the active account changes. A commitment can reserve only at its exact target when it is the next future slot within the inclusive 60-minute JIT window. Its target must satisfy `not_before`; planning within that hour may precede the embargo timestamp, but a claim cannot. Legacy lookahead for ordinary uncommitted stock is preserved. A blocked committed slot stays empty with an explicit reason. An elapsed unassigned target is missed and stays locked until explicit cancellation. A saved zone/slot/account change fails closed. Five noncancelled daily job reservations remain the cap.

Registration atomically rejects an already assigned Reel/slot and active commitment conflicts. An identical canonical payload with the same account/key is idempotent, even after its date; a changed payload is a conflict. An existing job always remains frozen. Cancellation requires the exact series digest and a reason, affects only unassigned entries, and reports retained reserved jobs. Cancelled unassigned Reels return to ordinary stock eligibility; a replan requires a new explicit key and fresh validation. Historical jobs, including cancelled jobs, retain the existing unique Reel/slot vetoes.

The existing headless CLI exposes read-only status and preview-first registration/cancellation. These new read-only paths use SQLite `mode=ro` without constructing the publisher, accessing credentials, contacting Meta or initializing schema. Missing schema is reported as uninitialized. No public fake-clock option is provided.

```sh
python scripts/instagram_publisher.py --db PATH series-status
python scripts/instagram_publisher.py --db PATH series-register proposal.json
python scripts/instagram_publisher.py --db PATH series-register proposal.json --apply
python scripts/instagram_publisher.py --db PATH series-cancel SERIES_KEY --expected-digest DIGEST --reason 'Explicit operator cancellation'
```

`--apply` is an explicit mutation; its use on the live catalogue requires separately accepted activation. The example structure below uses illustrative identities that must be replaced with read-back current identities and an authorized account. It is not a booked plan.

```json
{
  "schema_version": 1,
  "series_key": "operator-chosen-stable-key",
  "account_id": "123456",
  "time_zone": "Asia/Kolkata",
  "not_before": "2026-12-04T00:00:00+05:30",
  "authorization_note": "Actual user direction and issue reference",
  "actor": "assistant",
  "entries": [
    {"sequence": 1, "reel_id": 1, "version_id": 1, "sha256": "REPLACE_WITH_EXACT_64_LOWERCASE_HEX", "local_date": "2026-12-04", "slot_time": "09:00"}
  ]
}
```

The loopback API uses the existing Host/origin/JSON guards: `GET /api/instagram/series`, `POST /api/instagram/series` with `{"payload": PAYLOAD, "apply": false}`, and `POST /api/instagram/series/SERIES_KEY/cancel` with `expected_digest`, `reason`, optional truthful `actor` and optional `apply`. Omitted `apply` previews; unknown fields and clock overrides fail. Payloads are bounded to 64 KiB in addition to the existing HTTP body bound. Status reports saved state, current effective readiness/reason, events and actual linked job status separately; a reservation does not assert delivery.

Series jobs record `metadata.selection.basis=user_dated_series`, explicit authorization and exact entry/render/target identity. Their score is a neutral selection placeholder and their reasons state user direction. They receive no model/performance ranking or policy exploration credit. Unassigned commitments are reported separately from free approved stock; timely valid scheduled jobs count once through ordinary scheduled cover.
