# Reel Studio — Analytics & Insights

## Purpose

Keep Instagram performance history on this Mac, answer routine questions from that local evidence, and turn promising patterns into testable editorial ideas. This is a work area inside Reel Studio, sharing its existing catalogue and account connection.

Both the observations and the registered reports/conclusions use the main `data/reel-library.sqlite3` catalogue. The knowledge layer links them to the account, real metric snapshots, published Reels and exact render/job records. The Markdown/JSON/CSV files remain readable artifacts; they are not a separate management database.

The initial scope is Reel-level metrics for posts tracked by this publisher. A 28 November extension adds account follower-total observations, explicitly labeled changes between captures, and available account contact/follow-activity Insights. Profile visits, Reel-attributed follows, returning viewers, account-wide reach and demographics are not collected by this extension. Existing latest-only rows can seed a baseline with their original dates; genuine earlier history cannot be reconstructed from them. Historical comparisons become possible as new snapshots accumulate.

## Read first

Read root `AGENTS.md`, `docs/START_HERE.md`, and `docs/CURRENT_STATE.md`. Then load the relevant skill below. Refresh the local analytics status before interpreting a dated handoff; a status check does not contact Meta.

## Owns

- `clip_pipeline/analytics_store.py`: append-only local metric snapshots and collection history in the existing `data/reel-library.sqlite3` database.
- `clip_pipeline/analytics_service.py`: explicit collection from the existing Instagram connection.
- `clip_pipeline/analytics_report.py`, `scripts/reel_analytics.py`: offline summaries and exports.
- `clip_pipeline/account_analytics.py`: account-level observations, explicit availability and signed follower-total differences in the same catalogue. See `docs/ANALYTICS.md` for periods and limitations.
- Shared knowledge registration: `clip_pipeline/knowledge_store.py`, `scripts/reel_knowledge.py`; coordinate changes with Reach Research and Library & Review.
- `subprojects/analytics-insights/reports/`: dated, reproducible evidence bundles.
- `subprojects/analytics-insights/experiments/experiments.jsonl`: append-only hypothesis and result events, created when an experiment is first recorded.
- `.agents/skills/reel-analytics-{sync,insights,experiments}/`: project-local reusable skills.

Coordinate changes to publishing methods, shared portal routes, or the shared database with Publishing & Reliability and Library & Review. Do not create a competing catalogue or publisher for this work area.

## How to use it

Run commands from the workspace with its existing virtual environment:

```sh
.venv/bin/python scripts/reel_analytics.py status --json
.venv/bin/python scripts/reel_analytics.py sync
.venv/bin/python scripts/reel_analytics.py report
.venv/bin/python scripts/reel_analytics.py export
.venv/bin/python scripts/reel_analytics.py profile-status --json
.venv/bin/python scripts/reel_analytics.py profile-sync --json
.venv/bin/python scripts/reel_knowledge.py status
.venv/bin/python scripts/reel_knowledge.py reports
```

Only `sync` and `profile-sync` contact Meta. They normally reuse attempts less than six hours old; `--force` explicitly requests a fresh capture. `sync` includes account observations unless `--media-only` is used; `profile-sync` collects only those observations. Both use the existing Keychain-backed Instagram connection. Do not copy tokens into files, reports, or prompts.

First account baseline: **28 November 2026, 11:26:05 IST**, account snapshot 1: followers_count 1, profile contact taps 0 for the requested last complete UTC day. Other measures retain explicit unavailable reasons; the next real follower capture permits a signed between-capture difference. The initial account capture is not asserted to precede the UI edits. Existing periodic metrics collection will include account observations after the updated service is loaded; no second automation is needed. Evidence: `output/profile-implementation/account-metrics-baseline.json`.

`report` (also available as `analyze`) and `export` work from saved data without Meta access. Each produces `report.md`, `report.json`, `reels.csv`, and `metrics.csv` in a new timestamped directory under `subprojects/analytics-insights/reports/`. Use `--output-dir NEW` for an explicit destination. The CLI's `--db` option exists for isolated tests; routine work keeps the one live database.

The insights skill also saves its human- or agent-authored conclusions in `insights.md` beside the evidence bundle. This records the account, author, writing/capture times, evidence IDs and paths, observations, interpretations, uncertainties and next measurement. It remains separate from the computed `report.md`. If an interpretation already exists, a new dated analysis directory preserves it and links back to the evidence bundle. Writing an insight does not create an experiment or automation.

After writing authored insights, run `.venv/bin/python scripts/reel_knowledge.py sync-workspace` and inspect the result. This imports eligible project artifacts and their validated relationships into the existing database, preserving versions and making the conclusions discoverable by the management service. Keep registered artifacts under the workspace's analytics/research report directories. An unchanged rerun is idempotent; a saved file with a failed registration is still unregistered and must be reported that way. Registration, status and knowledge queries are offline and use no Meta or Keychain access.

Reach Research recommendations refer to these actual report/snapshot records and real Reel/version/job IDs. Formal experiment events still use the append-only JSONL artifact; they can cite knowledge IDs but are not yet imported as DB experiment records. Do not describe those event records as fully integrated until that separate capability exists.

The existing six-hour metrics collector can preserve snapshots in the same history; this work area does not require a second background polling automation. Local skill files and this brief do not create a new Codex chat or registered sidebar project.

Use the skills by name when starting a focused analytics chat, or give their file paths if the current session has not discovered project-local skills:

| Skill | Use it for | Entry point |
| --- | --- | --- |
| `$reel-analytics-sync` | Fetch current available metrics and preserve local history | [Sync skill](../../.agents/skills/reel-analytics-sync/SKILL.md) |
| `$reel-analytics-insights` | Explain saved performance, comparisons, and limitations | [Insights skill](../../.agents/skills/reel-analytics-insights/SKILL.md) |
| `$reel-analytics-experiments` | Record hypotheses, plan comparisons, and assess later results | [Experiments skill](../../.agents/skills/reel-analytics-experiments/SKILL.md) |

Example requests: “Use `$reel-analytics-sync` to refresh our saved Instagram results”; “Use `$reel-analytics-insights` to explain the latest cached performance”; “Use `$reel-analytics-experiments` to record a test of shorter opening questions.”

## Interpretation contract

Every conclusion states the account, reporting time, snapshot time, coverage, and missing metrics. Saved figures are observations as of collection, not a claim about what Instagram shows now. An unavailable metric stays unavailable; it is not a zero.

Counts such as views and reach are usually cumulative per post. Use the latest eligible observation for each post when summing; do not sum that post's historical snapshots. Compare posts at similar ages where history permits. An unmatched early snapshot can support a description, but not a fair ranking against a much older post.

Separate measured facts, possible explanations, and proposed tests. Small or uneven samples do not establish causes, predict virality, or identify a reliable best posting time. Existing editorial scores are selection judgments, separate from audience measurements.

Analytics work does not approve, publish, retry posts, change the posting schedule, or spend money. Proposed editorial tests still pass through the existing production and review workflow. Preserve the user's recorded permission declaration for explicitly supplied sources without asking for it again.

## Fresh-chat kickoff

Read the handoff, run offline `status`, and produce an offline report from the existing cache. If no usable snapshots exist, say what is missing and run a sync when the user's request authorizes fetching analytics. Record the report path and next measurement in the handoff. Confirm implementation and live collection results from the current files and command output; this brief is an operating contract, not a live service status page.

## Initial checked baseline

On 27 November 2026 at approximately 23:34 IST, an explicit live collection succeeded for all four tracked published Reels and all nine metrics, with no errors. Four legacy observations retain their original dates; four new observations bring the history to eight snapshots. The saved results contain 613 views and 2 likes, with explicit zeros for comments, saves, and shares. Post ages differ, so this is a baseline rather than evidence of a winning format or posting time.

Read the [first saved interpretation](reports/20261127T180432Z/insights.md) and its linked evidence bundle. This is a dated snapshot; run offline status for the latest cached state. Next measurement: wait for actual captured observations at 36 hours ±6 hours for each of these four posts, then compare descriptively. No new analysis automation or experiment was scheduled.

## Data-readiness assessment — 28 November 2026, about 23:27 IST

Offline [evidence bundle and interpretation](reports/20261128-data-readiness/insights.md) registered in the main catalogue: computed report11 and authored insights12, linked to the real account, all21 snapshots and eight exact Reel/version/job records. Current totals12 sources/12 reports/10 recommendations. No new Meta call, review/publish/schedule change or experiment was made.

Eight published Reels and21 snapshots support an initial baseline and one promising near-age comparison: leverage Reel37/v39/job6 had754 views at2.463h (snapshot13), versus mystery-deaths Reel42/v44/job8 at151 views at2.469h (snapshot14). Leverage later had1,431 views at8.473h (snapshot16), up677 across about six hours. Topic/length/slot/caption exposure remain confounded; six of eight posts share one interview.

Latest saved totals:2,368 views,9likes,1save,0comments/shares. Seven captures are from17:29–17:30IST; newest131 capture21:35:51IST was only1m44s old and its zero is not a performance verdict. Only two posts have captures at30–42h. Watch-time units and follower conversion remain unavailable/unverified; two account follower captures both show1 across about six hours, no audience-quality conclusion. Next trigger: actual36h±6h observations and replicated explanations; newest131 reaches36h Monday30Nov09:34IST, before the existing Monday10am research run. Preserve missingness and do not backfill age windows. Independent read-only numerical/interpretation/date audit passed.
