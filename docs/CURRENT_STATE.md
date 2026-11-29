# Reel Studio — current-state handoff

**Last checked: 27 November 2026, 22:47 IST.** This is a dated handoff, not a live dashboard. Refresh the database/service before operational work. No credentials are stored in this document.

## Product and runtime

- Reusable Q&A workflow for any speaker: YouTube captions first, source-aligned selection, selected-neighborhood refinement when needed, reference-format 1080 × 1920 MP4s.
- One shared workspace: `/Users/dharmesh/Documents/Codex/2026-11-25-hi-we-need-to-start-a`.
- Live catalogue: `data/reel-library.sqlite3`. Local media remains in the existing output/cache paths referenced by versions and recipes.
- Portal: `http://127.0.0.1:8878/`; publishing: `http://127.0.0.1:8878/#instagram`.
- Managed service is running and healthy. Publisher worker is running, and its idle-sleep guard is active. No automatic startup at login is installed.
- The user confirmed permission for all YouTube videos they explicitly supply. All eight current supplied sources have that user declaration recorded; this is not an independently inspected licence.

## Latest checked records

| Record | Count |
| --- | ---: |
| Source videos | 8 |
| Logical Reels | 130 |
| Render versions | 190 |
| Draft Reels | 125 |
| Approved, unposted Reels | 1, already tied to the failed job below |
| Confirmed published jobs | 4 |
| Failed jobs | 1 |
| Queued jobs / unused eligible Reels | 0 / 0 |
| Instagram shared links | 4 |

The saved five-per-day setting is a cap and schedule, not a guarantee that five publish when approved stock or successful delivery is missing.

## Instagram operation

- Account: `@indianrightwing_geopolitics`.
- Schedule enabled: **09:00, 12:00, 15:00, 18:00, 21:00, Asia/Kolkata**.
- Ranking: editorial strength first, then measured Instagram performance as sufficient data accumulates. Scores are not predictions of popularity.
- Official Facebook Login for Business; app `Reel Studio`, Graph API `v27.0`.
- Authorization is stored in macOS Keychain, scoped to the existing database's absolute path. Current saved expiry: **26 January 2027, about 01:02 IST**; grants may be invalidated earlier.
- Callback: `https://localhost:8879/instagram/callback`. Its local certificate is self-signed; browser security warnings require the user's action.

### 27 November delivery ledger

| Job / Reel | Slot | Checked state | Link or issue |
| --- | --- | --- | --- |
| #1 / #27 | Initial live test | Published | [UN bias](https://www.instagram.com/reel/DgN46m3sbt7/) |
| #2 / #1 | 09:00 | Published after safe recovery | [China and Iran](https://www.instagram.com/reel/DgOutdRRshq/) |
| #3 / #31 | 12:00 | Published | [Pakistan's diplomacy](https://www.instagram.com/reel/DgPCjdiPUYB/) |
| #4 / #33 | 15:00 | **Failed, unresolved** | Upload interrupted; saved container requires reconciliation |
| #5 / #35 | 18:00 | Published | [Tactical wins and strategy](https://www.instagram.com/reel/DgPrxIkP1H9/) |

The initial test counted toward the same day's five-job cap, so a separate 21:00 job was not created. The failed 15:00 job remains reserved in the ledger; do not create a duplicate to replace it casually.

**Highest-priority publishing issue:** job #4, Reel #33, version #35, “What does real diplomacy look like?”, container `17868300171693428`, no saved media ID/permalink. Error: `Video upload was interrupted; its saved container requires reconciliation`. Inspect the existing remote container first. The narrow timeout-only `resume` command does not cover this error. See the Publishing & Reliability brief.

## Analytics and Insights — added 27 November, 23:36 IST

- New work area: `subprojects/analytics-insights/BRIEF.md`; operating guide: `docs/ANALYTICS.md`. Project-local skills cover explicit collection, offline interpretation, and experiment records.
- The existing catalogue now contains append-only `reel_analytics_*` history. Four old latest observations were imported with their original 17:40 UTC timestamps. A fresh read-only collection succeeded for all four published media at 18:04:00–18:04:14 UTC / 23:34 IST, with all nine metrics available and no errors.
- Local baseline: **613 views, 2 likes, and measured zeros for comments/saves/shares**, across four tracked posts. Eight media snapshots / 68 metric observations are stored. Summed per-Reel reach is 511 and is not unique account reach. Post ages at capture range from 5.55 to 22.28 hours, so these counts do not identify a winning topic or posting time.
- First evidence bundle: `subprojects/analytics-insights/reports/20261127T180432Z/`; `report.md`, `report.json`, `reels.csv`, `metrics.csv`, plus an authored `insights.md` that records observations, limitations, and the next measurement trigger. All reports and exports work from local data; only explicit `sync` contacts Meta in the analytics CLI.
- The existing service was restarted after checking that no publishing job was active. It is healthy (PID 70566 at this check), account connected, worker running without errors. Existing five slots, account, ranking mode, five-job ledger, and unresolved failed job #4 were preserved. The existing six-hour metrics path now feeds the historical collector, with a recent-data cache and per-database collection lease. It still depends on the local service/Mac being available and publishing being enabled.
- Validation: 157 focused analytics/Instagram tests passed; live collection passed; a repeated default sync skipped all four recent observations. Skill validation and local document links passed.
- Next analytics step: inspect the cached evidence once all four posts have an actual views capture at 36 hours ±6 hours. Do not reconstruct that earlier age from a later lifetime count. This is a saved measurement plan, not a newly scheduled automation. Follower growth, demographics, and account-wide unique reach are outside the initial collector.

## Reach Research — added 28 November, 00:05 IST

- New work area: `subprojects/reach-research/BRIEF.md`; reusable skill: `.agents/skills/reel-reach-research/SKILL.md`.
- The initial local source library has eight sources: five official pages, two original quantitative studies, and one creator case. Two publications are genuinely recent: Buffer's Reel-length study dated 12 November 2026 and its Trial Reels case dated 26 November. Publication/update/retrieval dates and evidence limitations are preserved in `sources/sources.json` and individual notes.
- Local Firecrawl was healthy, but search failed with `SEARCH_PROVIDER_UNAVAILABLE` (503). Known official/publisher pages supplied a bounded baseline. No hosted fallback was used and the run is not described as exhaustive latest-news coverage.
- Saved `reports/20261127-initial/research-digest.md`, `strategy-feedback.md`, and `reel-audit.md`. The folder refers to the 27 November metric baseline; research writing continued after midnight on 28 November IST. Feedback uses the existing 23:34 IST audience captures and sampled frames/subtitles/captions for the four exact published versions; no fresh Meta collection or full audio review was claimed.
- Concrete review priorities: Reel35/v37 shows the host in its first sampled frame while guest words begin and relies on omitted context; Reel31/v33 retains the unresolved core/corps subtitle. Presentation is consistent in sampled frames. The originality/recommendation question needs Account Status evidence; no penalty is diagnosed. Permission provenance remains intact.
- **Weekly automation is ACTIVE:** `weekly-instagram-reach-research`, Mondays at **10:00 Asia/Kolkata**, next Monday **30 November 2026**, attached to the existing local thread. Its saved state and local IST timezone were verified. It creates dated research/feedback reports, reads cached analytics, and proposes actions without editing, approving, publishing, or changing the posting schedule.
- Next actions: verify originality/recommendation status and meaningful context; route focused opening/subtitle reviews to Clip Production; recheck source discovery and unresolved recommendations in the weekly run. Current publisher/queue state is not changed by this research work.
- Validation: the new skill and its UI metadata passed checks; all local links across 20 relevant Markdown files resolve; the eight-source catalogue has unique URLs and existing notes; the active automation's saved cadence/thread and local timezone were verified. Independent review found no material inconsistency between source evidence, metrics, asset audit, and recommendations.

## Shared management database — linked 28 November, 00:59 IST

- Analytics measurements were already in the main catalogue. Saved conclusions, article versions and strategy recommendations are now registered there as well, through `clip_pipeline/knowledge_store.py` and `scripts/reel_knowledge.py`. See `docs/MANAGEMENT_DATA_MODEL.md` for the relationships and API.
- Live import completed with **8 research sources, 5 readable reports and 7 recommendations**, all on `data/reel-library.sqlite3`. The 8 metric snapshots / 68 metric observations remain intact. No duplicate database was introduced. A recovery backup was taken at `data/backups/reel-library-before-knowledge-20261127T192430Z.sqlite3` before the additive schema/import.
- Research source versions, report text/metadata versions and recommendation history are stored in SQLite with physical evidence relations to accounts, exact Reel/render versions, publishing jobs and metric snapshots. Example: RR-03 links Reel31 / version33 / job3 / snapshot6. Unchanged archived reports retain their original evidence when sources are later rechecked. Managed recommendation decisions survive old sidecar imports.
- The new portal view **http://127.0.0.1:8878/#knowledge** shows recommendations, reports and article provenance from the database. Report artifacts are stored text snapshots. Related Reel buttons open the current review and explicitly label their historical evidence version. The recommendations, reports, sources, expandable evidence and a related Reel review were checked in the live browser.
- Standard project analytics reports register automatically. Authored insights and weekly reach research register through `sync-workspace` and read back the result. The existing Monday 10 am research heartbeat remains ACTIVE and its prompt now explicitly requires the shared-database import; no second automation was created.
- The managed service is healthy (PID72837 at this check), worker running with no error, with the existing account, slots and ranking mode preserved. The five-job ledger remains four published and one failed. This integration changes no media, reviews, rights, publishing decisions or posting settings.
- Validation: 187 focused Python tests and 41 Node tests pass. A preflight against a temporary copy of the actual catalogue imported all records and repeated without duplicates; the live import succeeded. Foreign-key checks report no errors. Browser proof: `output/management/insights-strategy-portal.jpg`.
- Formal experiment events remain JSONL and can cite the registered management records; a relational experiment engine is not yet claimed.

## Four-publication diagnosis — checked 28 November, 02:07 IST

- Confirmed 130 saved Reels: four published, 125 drafts, one approved but tied to failed job4. The live worker is healthy/enabled, with zero queued jobs and zero unused eligible Reels. No new reviews or approvals were made during diagnosis.
- A read-only Meta probe returned `IN_PROGRESS` for job4's existing container around 02:04 IST. Its upload failed before a completion checkpoint, but the old generic error does not prove a particular network or Meta cause. The failure remains unresolved; no retry/reupload/publication was attempted.
- The initial test and failed reservation count toward the current five-job cap. Those five 27 November reservations explain why there was no replacement at 21:00 despite only four confirmed publications.
- The actual 27 November reminder/fallback turns were verified: both found five credited initial reviews and stopped without another batch. Today's 28 November 7 am/8 am reviews are not due yet; five reviews remain. Review count is not an approval-count or publication guarantee.
- Fixed the upload handler's diagnostic exception ordering and safe HTTP/code preservation. 146 focused Instagram tests pass; reloaded service is healthy, PID 74677. Existing schedule and five-job ledger are unchanged. See `subprojects/publishing-reliability/BRIEF.md` for exact findings and the unresolved recovery/stock work.

## Deeper upload investigation — 28 November, 02:25 IST

- No corrupted/local-format outlier was found: exact approved hash matches, full decode passes, and settings match the successful files. Scoped host logs show no matching sleep/shutdown/link-down event. The exact original HTTP/exception cause cannot be recovered from the discarded historical response.
- One separate, unpublished same-file diagnostic upload succeeded: container `17868404796693428`, 15,104,872 bytes, HTTP 200/success true, FINISHED after 25.635 seconds. The initial tracing wrapper stopped before sending video and was corrected using the same zero-byte container. No publication API call or original-job recovery was performed; the diagnostic caption is not the real post caption and the scheduler has no job using that container.
- Original container `17868300171693428` still returned IN_PROGRESS at 02:19 IST. Optional copyright diagnostics returned HTTP 500/code 1; no copyright restriction was established. Current Meta publishing quota was 3/100; this is separate from our five-job reservation cap.
- Added safe failure stage/elapsed/send-byte/provider diagnostics to the existing job metadata, preserving all retry/publication guards. 150 focused tests pass. Service is healthy with the fix loaded, PID 76843 at 02:25 IST. The ledger is still 4 published / 1 failed, with 0 unused eligible clips.
- Saved and registered the forensic insight at `subprojects/analytics-insights/reports/20261128-upload-diagnosis/insights.md`; management now has 6 reports, 8 sources and 7 recommendations. Raw evidence and the bounded unpublished probe are under `output/publishing-diagnostics/20261128-job4/`. The original job remains unresolved; no definite transport-versus-Meta historical root cause is claimed.

## Daily review routine

- Heartbeat IDs: `review-five-reels` at 7 am IST and `finish-daily-reel-reviews` at 8 am IST.
- Target: five distinct Reels reviewed per India day, counting the union across user, assistant, and credited legacy events. The fallback completes only the shortfall.
- Current 27 November total: five credited legacy approvals (#1, #27, #31, #33, #35), reviewer identity not retroactively attributed. No extra batch was reviewed by the two morning runs because that day's target was met.
- The review helper is `scripts/reel_daily_review.py`. Its assistant decision path enforces the daily cap atomically, records exact render identity/evidence, and excludes Reels already assigned to Instagram jobs from new candidates.
- The heartbeats still target the original chat until migration to the new Library & Review chat is confirmed. See `subprojects/chats.json` for the registration/migration record.

## Existing assets and next priorities

- Logo: `output/branding/indian-rightwing-geopolitics-logo.png`; prompt: `output/branding/logo-prompt.txt`.
- Visual reference: `docs/QA_VISUAL_REFERENCE.md` and the supplied `AIM_Hasina_Reel.mp4` attachment. The MLX kit is separate from this repository's implementation.
- First priorities: reconcile job #4 safely; review the draft backlog to replenish approved stock; finish focused-chat registration and redirect review heartbeats.
- Future work: persistent ingestion/production queue, restart-at-login strategy if requested, YouTube Shorts and TikTok publication. Do not describe these as implemented.

## Refresh commands

Run from the shared workspace:

```sh
.venv/bin/python scripts/reel_library_service.py status --json
.venv/bin/python scripts/reel_daily_review.py status
.venv/bin/python scripts/instagram_publisher.py status
.venv/bin/python scripts/reel_analytics.py status --json
```

These status commands are not requests to publish, approve, alter permissions, or change the schedule. Use `docs/START_HERE.md` and the relevant area brief to route the next task.

## Failure follow-up and daily reviews — 28 November, 08:10 IST

- Fresh scoped Meta read at **08:09:10 IST**: original job4 container remains `IN_PROGRESS`, with no explanatory error or byte-offset evidence. The exact original upload failure remains unknown because the old handler discarded its specific exception/HTTP reply. No recovery, replacement upload or publication was attempted in this follow-up. Existing same-file unpublished probe and diagnostic fixes are described above.
- Completed today's five distinct reviews via `scripts/reel_daily_review.py`, rechecking the counter before every decision and recording exact version/hash, assistant attribution and evidence. Review events **6–10**: Reel34/v36 **reviewed** (opening depends on unseen preceding exchange); Reel 37/v39 **approved**; Reel38/v40 **approved**; Reel39/v41 **reviewed** (get/give subtitle needs confirmation); Reel42/v44 **approved**. Actual frames, decode/hash checks, selected-render or cached recognition and retained source context were inspected. No full audio audition or independent factual verification is claimed. Evidence: `output/daily-review/2026-11-28/`.
- The existing enabled worker automatically queued **job6/Reel 37 at 09:00**, **job7 / Reel38 at 12:00**, and **job8 / Reel42 at 15:00 IST** for 28 November. No manual publication or planner call was made. Current ledger: **4 published, 1 failed, 3 scheduled**. Reel statuses: **120 draft, 2 reviewed, 4 approved, 4 published**; all approved Reels are already assigned, leaving **0 approved-unused**. Five reviews are complete; only three passed, so 18:00/21:00 have no new approved stock yet.
- Managed service **PID76843** is healthy, worker running with no error and idle-sleep guard active at this check. Existing account, permissions and five-slot schedule are unchanged. Remaining product gaps: safe interrupted-upload recovery, an approved-stock target distinct from review count, and explicit reservation-versus-success semantics for the daily cap. No new recovery or scheduling behavior was introduced by this diagnosis.

## Profile strategy — 28 November, 11:08 IST

- Saved `subprojects/reach-research/reports/20261128-profile/strategy-feedback.md`, research digest, retrieval provenance and structured recommendations **RR-08–RR-10**. Registered and read back in the shared knowledge database: **12 sources, 8 reports, 10 recommendations**. These are proposals, not live profile changes.
- Limited public metadata exposed the name/bio and five post previews. Pins, Highlights and reliable follower/profile-conversion counts were not verified. The proposed bio clarifies independent interview curation, complete answers and source credit; the plan covers an introduction/representative-answer/standards pin arrangement and missing conversion measurements. Existing RR-01/RR-04 retain their IDs and states.
- The latest cached metric observations are now **28 November08:25:24–08:25:37 IST**, snapshots9–12: four tracked posts,656views,2likes, measured0comments/saves/shares. Unequal ages and missing profile visits/follows/returning-viewer fields prevent a profile-performance or audience-quality diagnosis. No fresh Meta collection, profile edit, post or schedule change was performed for this strategy request.

## Profile rollout — 28 November, approximately 11:35 IST

- User explicitly requested all proposed profile changes. Applied and verified the new display name **IRG | Geopolitics & Foreign Policy**, four-line bio, and sourced contextual captions/topic labels for all five published Reels. Existing IRG avatar retained. Original media/approvals are unchanged. Applied source-bound caption amendments to still-scheduled jobs7/Reel38 and8/Reel42 only; their full prior/new captions and audit records are in job metadata. Same posting times and delivery states preserved.
- Published the representative Reel 37 as an Instagram Story through Business Suite, independently verified the active Story and its source-Reel link in the live UI, and created the **Explainers Highlight**, `https://www.instagram.com/stories/highlights/18135056758828150/`. Authenticated Account Status shows **no current reach limits** and non-follower recommendation eligibility. These are dated observations, not reach guarantees. Evidence: `output/profile-implementation/`.
- Added account-level append-only analytics to the same database and a **Profile audience measurements** panel in `/#instagram`. First account capture at 11:26:05 IST: 1 follower, 0 profile contact taps for the stated UTC window. Visits/attributed follows/returning viewers are unavailable; follow/unfollow activity needs 100 followers, and follower-total change needs a second capture. Existing six-hour refresh now collects available account observations. No new automation was created.
- **Partial implementation, awaiting user action:** two 3-slide carousels, four Story cards, three Highlight covers and five branded Reel covers are ready under `output/branding/profile-20261128/`, but image uploads failed because the ChatGPT Chrome extension lacks **Allow access to file URLs**. Opening `chrome://extensions` was rejected by browser URL security policy; do not circumvent it with alternate commands/preferences/raw CDP. The user must enable that switch. Current desktop menus did not expose Reel pin/cover controls; the final pinned arrangement and custom covers have not been claimed applied. Start Here/Sources Highlights await their actual uploaded Story cards. No fabricated Corrections Highlight.
- All work/provenance and the precise resume step are in `output/profile-implementation/implementation.json` and `RESUME.md`. Ready files are also bundled as `profile-completion-kit.zip`. The implementation report is registered in the main knowledge catalogue: 12 sources, 9 reports, 10 recommendations. RR-08/RR-10 implemented; RR-09/RR-04/RR-01 being evaluated with honest remaining work/evidence limits.
- Combined 206 Python tests and 15 focused frontend tests pass; live foreign keys and portal panel checked. Service safely reloaded under the worker lease with no active/uncertain jobs; healthy PID 91013. User's account, source permission declaration, five daily slots, failed job4 and existing approved media preserved. The worker's recent media collection now includes newer snapshots; use live cache rather than old totals above.

## Profile publications and Highlights — 28 November 2026, 12:33 IST

- The user enabled Chrome extension file access; normal uploads now work. Published and verified two three-slide 4:5 carousels: [Start Here](https://www.instagram.com/p/DgRpXQKEkzm/) and [Sources & Standards](https://www.instagram.com/p/DgRpjpxkujK/), with captions and individual slide alt text. UI and one scoped four-GET verification confirmed the connected account, media IDs and three IMAGE children each.
- Published four original Instagram-only Story cards and created/populated [Start Here](https://www.instagram.com/stories/highlights/18098999870689979/), [Sources](https://www.instagram.com/stories/highlights/18108747457991206/) and [Explainers](https://www.instagram.com/stories/highlights/18135056758828150/). Explainers retains the representative Reel 37 Story and adds two contextual cards. Covers use actual branded Story artwork; separate icon PNGs remain unused. Final proof: `output/profile-implementation/profile-after-uploads.jpg`.
- Final observed profile: **eight posts = six Reels and two carousels**, plus three Highlights. Existing worker published job 7 / Reel 38 / version 40 at its noon slot; job 8 / Reel 42 / version 44 remained scheduled for 15:00 at the local continuation check. No extra Reel publication, schedule change, retry of failed job 4 or duplicate automation was performed.
- **Remaining presentation:** three-post pin arrangement and published-Reel cover replacement are unapplied. Checked web menus lack these actions; reviewed official IG Media and IG User Media references establish no update/pin route, with cover parameters documented for new containers only. Use an available Instagram UI without recreating published media. Seven prepared covers now include Reels 38/42. `RESUME.md` supersedes the earlier upload blocker; do not re-upload the posts or Stories.
- New dated follow-up and RR-09 evidence: `subprojects/reach-research/reports/20261128-profile-published/`. The introduction, standards and Highlight navigation are live; RR-09 remains being_evaluated while pins are unfinished. No audience-quality improvement is yet measured. Existing account analytics and weekly research remain the measurement path.
- Follow-up registration succeeded and was read back: report **10**, version **13**, RR-09 event **26**, linked to `meta-profile-current` and exact Reel 37/v39/job6 plus Reel 38/v40/job7. Totals: **12 sources, 10 reports, 10 recommendations**. Foreign-key check clean; all seven cover hashes/dimensions/statuses verified. This continuation changed assets/UI/evidence, with no new service code change or restart.

## New source eVehsdmbW7w — 28 November 2026, 19:44 IST

- Added user-supplied Times Axis interview as source **9**, original publication **28 November 2026**, duration20:54. Retrieved original English automatic YouTube captions first; no full-source ASR. Preserved the user's standing permission declaration in the recipe and source rights ledger. Intake/cache/evidence: `output/intake-20261128-eVehsdmbW7w/`.
- Dedicated Q&A discovery produced four suggestions, but editorial review found weak turn inference, teaser inclusion and an unverified constitutional-claim suggestion. A manually checked source question/answer was used; the automated candidate count is not an accepted-clip count. No pipeline redesign or dependency/model change was made.
- Finished **Reel 131 / version 192**, **“Are Trump’s tariffs helping China?”**, source **09:42.40–10:18.35**, **35.966 seconds**, **1080 × 1920 H.264/AAC**. Final MP4/recipe: `output/eVehsdmbW7w-reel-01-final/clips/qa-001/`. Direct guest opening, persistent question, original voice, outlined subtitles, and Times Axis / Why Should You Care? / Published28Nov2026 credit. Manual wide-shot crop schedule retains the speaker; native reaction shots retained.
- Caption wording remains primary; one **52.5-second selected neighborhood** used medium ASR for matched/interpolated timings, then punctuation-only revision reused existing media/transcript. Actual final sample frames and intermediate cutaways inspected; full decode/hash/dimensions/codecs and live FK checks passed. No full audio audition or independent factual verification is claimed. Evidence: `delivery-review.json`.
- Library import/read-back confirmed source9, Reel131 and final version192; status **draft**, **no Instagram job**. No approval, posting/schedule/account change, failed-job replay or new automation was performed. Saved two transcript-only trade-deal alternatives for a later requested cut; endpoints still need refinement.

## Reel 131 posted; approval portal repaired — 28 November 2026, 21:37 IST

- User explicitly approved and requested posting of delivered **Reel131/v192**. Portal status had remained draft; recorded exact version/hash as **user event11**. Published **job9**, media **18123267119082731**, at about **21:34 IST**, https://www.instagram.com/reel/DgSowVzxJZa/. Same-catalogue status/shared-link and live Instagram account/caption/video verified.
- Upload response initially returned HTTP400 after all bytes; existing container17868557766693428 was positively FINISHED on subsequent scoped reads. Guarded manual recovery preserved prior-error evidence and reused that same job/container; no second upload/publication, no changes to failed job4 or general recovery policies. Detailed evidence and screenshots: `output/publishing-20261128-reel131/`.
- Fixed portal status-save compatibility and error diagnostics: UI POST `/api/reels/ID/review` with displayed version, same atomic approval/user-event guards as retained PATCH. Browser save of existing draft130 remained draft and showed Review status saved. Exact source of the original non-JSON response remains unverified; direct local PATCH had succeeded. Refresh old portal tabs once.
- 16PythonHTTP +44Node admin/Instagram tests passed; FK check clean. Safe postterminal service reload: healthy managedPID6406, worker running/errorfree and idle-sleep helperactive. Original schedule re-enabled unchanged:09:00,12:00,15:00,18:00,21:00 Asia/Kolkata. Ledger now **8published,1failed,0queued,0uncertain**, with0approved-unused stock.

## Insights readiness — 28 November 2026, about 23:27 IST

- Saved and registered the offline assessment at `subprojects/analytics-insights/reports/20261128-data-readiness/insights.md`, with computed report/JSON/CSVs, cached profile observations and exact matched-age evidence. Reports11(computed)/12(authored) link the account,21 snapshots and eight published Reel/version/job records. Shared totals12sources/12reports/10recommendations; registration read back and FK check clean. No fresh Meta collection or operational change.
- Enough for early descriptive insights:8Reels,21captures,2,368 saved views,9likes,1save,0comments/shares. Seven latest captures17:29–17:30IST; newest131 first capture21:35:51IST only1m44s after publication, so its0views cannot diagnose performance.
- Near-age comparison:37/v39/job6 at2.463h had754views vs42/v44/job8 at2.469h151views, approximately5x; same guest/interview, different topic/length/slot/caption rollout.37 later1,431views at8.473h, +677 across six hours. This is a promising replication target, not causal evidence or best-slot proof.
- Only2posts have30–42h captures, action count10 is sparse, most posts correlated by source/speaker, and watch-time units/follower conversion remain unresolved. Next stronger checkpoint is actual36h±6h comparisons and repeated self-contained explanations; new131 reaches36h Monday30Nov09:34IST. Existing collector/weekly research remain the measurement path; no new automation or experiment created.

## New ranked review list from initial insights — 28 November 2026, 23:59 IST

- User requested a new Reel list related to the initial results and recommendations. Saved `subprojects/reach-research/reports/20261128-priority-list/strategy-feedback.md`, ranked-reels.json/CSV and structured RR-11. Reconciled131 current renders,122 unposted/unassigned; excluded all existing Instagram jobs including failed job4.
- Proposed order **59,90,93,114,109,123,118,56,84,120**. First five are the next review group;123 needs a shorter header before final approval. Ten selected versions/hashes are current; captions and actual sample frames inspected by Codex agents, without new full audio or factual verification.
- Main reasoning: same-age37 leverage lead motivates concrete explanations of trade, dependency, costs and capabilities, with regional/technical/policy comparisons and natural answer lengths. Keep39/36/130 in repair holds, and dated48/52 arguments as contextual reserves. Latest initial metrics unchanged; seven cached values are now beyond six-hour freshness, not new live results.
- Imported/read back **report13/version17**, **RR-11 proposed/event27**, snapshots13/14/16 and15 exact Reel/version relations. Totals12sources/13reports/11recommendations; FK and internal links clean. No approval/review events, publisher scores, delivery jobs, schedule change, new render/ASR/download, formal experiment or automation created. Library & Review brief points to the proposed order for the next authorized review work.

## Saved review order and parameter history — 29 November 2026, 00:15 IST

- The user requested a sorted review URL and parameter tracking. Saved **plan 1** is live at **http://127.0.0.1:8878/#priorities/1**; start its ordered review at **http://127.0.0.1:8878/#review/59?plan=1**. It contains **10 ranked Reels, 3 separate repair holds and 10 declared criteria**. See [Review priorities](REVIEW_PRIORITIES.md) for the data model, API and operating rules.
- The same main database now preserves immutable plan/order/parameter snapshots, exact Reel/render/hash identities, report versions, recommendation events and metric-snapshot relations. Current status and version changes are displayed separately from the saved priority. Earlier orders and their reasons remain readable; no older, unstored ranking history was invented.
- Future changes require the latest predecessor, an explicit change type and a reason. Parameter or policy changes require a different strategy version. New audience evidence, readiness updates, corrections and editorial reconsideration have distinct meanings. Earlier advice to move Reel 39 near the top after its subtitle repair means creating a deliberate new revision, not editing this baseline. The historical comparison at about 2.46 hours remains exploratory; the future **36 hours ±6 hours** window was not retroactively applied to it.
- The managed service is healthy as **PID 10270** after a final controlled reload under the publisher lease. Automated checks passed: **44 Python tests and 55 Node tests**. Browser checks passed on desktop and at 390-pixel phone width: saved order and parameter/history disclosures, independently loaded video, and **59 → 90 → 59 → saved order** navigation preserve plan 1. No horizontal overflow or browser console errors were observed. Screenshots and final read-back are in `output/review-priorities-20261129/verification.json` and its adjacent JPEGs.
- Live read-back preserved **131 Reels, 192 versions, 9 publishing jobs, 11 review events, 9 version approvals and 0 publisher score overrides**. Foreign keys are clean; the worker is running without an error, with no active/uncertain jobs and the existing five-slot schedule unchanged. This feature created no approval/review decisions or publishing jobs.

## Private engineering board and recurring agents — 29 November 2026 IST

- Created and verified private source repository **https://github.com/dharmeshprataps/reel-studio**, with source-only ignore rules, credential/runtime exclusion guard, issue forms, PR template and passing GitHub CI. Live databases, TLS keys, media, account configuration and private report bundles were excluded. Initial source commit is `5eae9bb7ddfbba0e4ecb8b145402eed40e4f995b`; verified setup fixes end at `8d7e5076a191db24d47385c39f320989341433d2` before this documentation handoff.
- Deployed pinned **Vikunja 2.8.0** as the open-source local board, **http://127.0.0.1:8880/projects/2/12**, with its own persistent volumes and loopback listener. It uses the existing Docker context without VM changes. Twelve GitHub issues mirror to board cards; GitHub issue scope and single `stage:*` label are canonical. Board-only drag changes are reconciled to GitHub. Login is `dharmesh`, with the generated password in a separate Development Keychain scope. Public registration is disabled.
- Created actual **Reel Studio — Engineering Coordinator** task, `01a223c9-a100-7e51-9823-25a6f5e30168`, and the verified ACTIVE hourly heartbeat **`reel-studio-engineering-queue`**. It uses isolated worker checkouts, a separate durable engineering queue, persisted dispatch/outcome intent, two-worker/one-implementer limits and exact-head independent review. Runtime gate enabled; no automatic merge/deployment. Existing daily Reel review, weekly reach research and posting schedules were preserved.
- First real sweep completed three bound role runs: issue #1 implementation → [draft PR #13](https://github.com/dharmeshprataps/reel-studio/pull/13), independent review at `073547ec88d5f06cc7785b83bf79bfdc1b7a1438`, and issue #2 backup research. PR #13 has passing CI and an attributed exact-head reviewer comment, **Awaiting merge**. Backup research is **Researched**, with disposable fixture integrity/relationship/hash checks and no production recovery claim. Ten other initial tickets remain Research at this handoff.
- Published the private repository's **`resources/`** library, nine primary references and a curated backup-research note, plus **`docs/decisions/`**, templates and accepted **DEC-0001**. Read `docs/DEVELOPMENT_WORKFLOW.md`, `ops/development/COORDINATOR.md` and `subprojects/engineering/BRIEF.md` for ownership and run evidence. Supersede important decisions explicitly rather than rewriting history.
- Recovery testing found a real Vikunja HTTP 304 no-change response. The targeted connector fix preserves idempotent updates and bucket IDs; replay of the same outcome completed without duplicate agents. Engineering tests cover claim races, stale tokens/heads, rework limits, outbox recovery, start-stage publication and filtered review dispatch. Full suites and GitHub CI passed; browser proof and final ledger read-back are retained under `output/development-setup-20261129/` and ignored `data/development/`.
- The live business service remained healthy **PID 10270**, with unchanged **9 sources / 131 Reels / 192 versions / 9 jobs / 11 review events / 9 approvals / 0 score overrides / 1 review plan**, and clean foreign keys. No Reel publication/approval, Meta collection, service restart or account/schedule change was performed for this setup. Board/runtime availability, scheduled backup/restore and source processing remain their own backlog work.

## New source bzF_YlBablU — 29 November 2026

- User-supplied DefenceHQ / Times Of India interview is **source 10**, published 28 November 2026, approximately 50:27. Original English automatic YouTube captions were exported through the normal browser before media acquisition. Reused those captions and recognized only **2409–2460 seconds** with the existing medium/MPS setup; no full-source ASR or model/dependency change.
- The earlier public-extractor blocker is **resolved for this edit**. yt-dlp's metadata request returned YouTube's sign-in/bot check twice; normal browser playback/transcript worked. The user explicitly suggested Vidssave. Its normal web download delivered **720p H.264/AAC** after the 1080p option exceeded its displayed size cap. Actual file properties, hash and route are saved locally. No claim is made about Vidssave's backend or the refusal's exact cause. The [sourced diagnosis](../resources/engineering/youtube-download-diagnosis.md) records observations, limits and a bounded follow-up proposal; downloader configuration was not changed.
- Rendered **Reel 132 / version 193**, **“Why can’t India cut China out?”**, exact source **40:19.40–40:46.55**, encoded duration **27.166667 s**, **1080 × 1920 H.264/AAC** from the 720p source. MP4, source/caption provenance and repeatable recipe: `output/bzF_YlBablU-reel-01/clips/qa-001/`. Review: **http://127.0.0.1:8878/#review/132**. Preserves the industry/design distinction and America-technology qualification, ending after the complete sentence before the next garbled thought.
- Source frames and actual rendered samples, including both camera transitions and the closing qualification, were inspected. Manual crop schedule shifts left for the wide shot at **2425.72–2431.40**; no automatic speaker tracking is claimed. Full decode passed. No full audio audition, every-word verification or independent factual check is claimed. The version-matched sampled-review evidence and caption note are visible in the portal; see `output/bzF_YlBablU-reel-01/delivery-review.json`.
- Current catalogue read-back: **10 sources / 132 Reels / 193 versions**. This new Reel remains **draft**; no review approval, publishing job, Meta collection or schedule change was performed for this edit. Saved original intake, acquired source, selected transcript, crop calibration and resume instructions under `output/intake-20261129-bzF_YlBablU/`; do not repeat the download/discovery/ASR for revisions.
- Actual tickets: [#14 Reel](https://github.com/dharmeshprataps/reel-studio/issues/14), [#15 download diagnosis](https://github.com/dharmeshprataps/reel-studio/issues/15), [#16 ticket-first intake](https://github.com/dharmeshprataps/reel-studio/issues/16). The user's instruction to create/reuse a scoped ticket before all substantive requested work is recorded in `AGENTS.md`, the coordinator contract and **DEC-0002**. Explicit requests are separate from the two-candidate daily automatic-discovery cap; manual content/operational tasks do not become engineering-worker eligible.

## Context checkpoints and compaction — 29 November 2026

- User requested saving new designs before compaction in the **70–75% context-usage band**. Manual [ticket #18](https://github.com/dharmeshprataps/reel-studio/issues/18) tracks this operating-rule change and the current checkpoint. Begin checkpointing at 70%; complete accepted-design decisions/rationale, state, evidence, ownership and exact next action by 75%, then use an available supported compaction control. Record new accepted designs when accepted rather than waiting until the limit. Proposals remain proposals; do not imply implementation from design acceptance.
- Current handoff lives under `output/context-checkpoint-20261129/`, with a machine-readable `checkpoint.json`, readable `CHECKPOINT.md` and capability evidence. Read `docs/CONTEXT_HANDOFF.md` and **DEC-0003** for the process. Save credentials only as Keychain location references, never values.
- Local session metadata exposes last-request token usage and usable model capacity; cumulative historical usage is not current context. Refresh the active model/capacity after a model switch. If telemetry is unavailable, checkpoint proactively at milestones and before long phases without inventing a percentage.
- Official desktop command documentation lists **`/compact`** for the current chat and **`/status`** for usage. The exposed app tools have no compaction action, and Computer Use explicitly denies controlling the Codex app. Agent-triggered manual compaction is therefore unavailable in this session; the user can select `/compact` in the composer after the checkpoint. Do not bypass this app restriction or claim compaction occurred without evidence.
- No Codex threshold setting was changed. The installed CLI schema supports a fixed token limit, while current documentation also describes a percentage setting whose effective installed-desktop/current-thread behavior was not verified. Do not hardcode a threshold from another model or claim automatic 70–75% enforcement. The saved project instructions are the operating rule.
- Previous delivered Reel remains **132 / version 193**, draft at the last verified read-back, with no new publishing authorization. PR #17 is independently reviewed with passing CI at `e97a7d675da04c345c4e2da2f775b98be14650ad` and awaits merge. Reconcile actual ticket, PR and worker state after compaction before resuming; preserve existing work instead of spawning duplicates or repeating media intake.

## Distinct ticket-role agents — 29 November 2026

- The user now requires separate sub-agents for ticket creation/intake, formal research and implementation, with independent code review retained. [Ticket #20](https://github.com/dharmeshprataps/reel-studio/issues/20) is itself following that policy: creator `/root/role_policy_ticket_intake`, researcher `/root/role_policy_research`, implementer `/root/role_policy_implementation`; the separate reviewer is `/root/role_policy_review`. Actual source/PR/test/review handoffs live under ignored `output/role-separation-20261129/`. Do not infer a review verdict from role assignment.
- Accepted **DEC-0004** preserves creator provenance, bound-worker independence, mandatory scope-matching research before new implementation and full relevant authorized resource handoffs. Code changes use existing events/manifests; no new provider, scheduler or database is introduced. New-policy bind/reconcile gates compare actual `thread_id`, not generated dispatch labels. Manual execution veto remains explicit.
- This is source implementation pending its actual reviewed PR; no runtime code, live queue, service or schedule has been deployed/changed. Before new automatic claims the coordinator must require version 1 from the no-ledger `capabilities` preflight. An older installed source must hold new claims and report the deployment gap while preserving existing active/uncertain recovery. Historical identities stay unknown unless genuinely recorded; no retroactive backfill or reset.
