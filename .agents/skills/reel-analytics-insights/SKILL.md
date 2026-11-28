---
name: reel-analytics-insights
description: Analyze Reel Studio's saved Instagram metrics, compare Reel performance, and explain evidence and limitations without contacting Meta. Use for performance reports and editorial insights from the local cache.
---

# Reel Analytics Insights

Answer performance questions from locally saved evidence. Read `subprojects/analytics-insights/BRIEF.md` and [the comparison rules](references/comparisons.md). Use the existing workspace and database; no Meta call is needed for routine analysis.

The shared `data/reel-library.sqlite3` catalogue is the management record for metric observations, registered reports/conclusions, and strategy links. Markdown, JSON and CSV remain readable report artifacts. Use the knowledge CLI to find registered evidence rather than treating an old file listing as current catalogue state.

## Obtain the evidence

```sh
.venv/bin/python scripts/reel_analytics.py status --json
.venv/bin/python scripts/reel_knowledge.py status
.venv/bin/python scripts/reel_knowledge.py reports
.venv/bin/python scripts/reel_analytics.py report
```

`report` (alias `analyze`) and `export` are offline. Read the generated `report.md` and `report.json`; inspect `reels.csv` and `metrics.csv` when checking individual posts, metric availability, or historical measurements. The default destination is a new directory under `subprojects/analytics-insights/reports/`; use `--output-dir NEW` for a requested destination.

Report the account, report generation time, observation times and coverage before drawing conclusions. If the cache is old, label it “as of” that time. If the requested period lacks observations, say so. Do not silently fetch fresh data, fill gaps with guesses, or claim an old snapshot represents current Instagram performance. For an explicit fresh-data request, use `$reel-analytics-sync` and then return to the saved bundle.

This cache initially covers tracked Reel-level results. Do not infer follower growth, account-wide reach or demographics from it. A seed imported from latest-only records is a baseline, not a recovered historical series.

## Interpret

Use each media item's latest eligible observation once for a total; snapshots are cumulative history, not extra posts. Account reach and the sum of per-Reel reach are different measurements; the latter can count the same person more than once. Preserve metric names, units, period, provenance, missingness and availability from the bundle.

Separate measured audience results from editorial selection scores, approvals and publication success. Describe measured outcomes rather than predicting virality. Prefer a small set of clear comparisons tied to the user's question. Read the comparison reference for rates, age matching, incomplete data and small samples.

Write observations with numbers and evidence first, possible explanations second, and proposed editorial tests third. A plausible reason is a hypothesis until tested. Do not attribute a result to the hook, topic, speaker or posting hour when those factors changed together. If the evidence cannot distinguish explanations, say what next measurement would help.

## Deliver

Save the human- or agent-authored interpretation as `insights.md` alongside the generated evidence bundle. Keep it distinct from the CLI's computed `report.md`; do not overwrite either an existing interpretation or computed report. If `insights.md` already exists, create a new dated analysis directory under `subprojects/analytics-insights/reports/`, save the new interpretation there, and link back to the evidence bundle it uses.

Include the account, author, writing time and timezone, evidence bundle path, capture times and relevant post/snapshot IDs. Separate observations, interpretations and uncertainties, and the next measurement or proposed test. Give a short, nontechnical account of what the saved data shows, what remains uncertain, and the most useful next measurement. Cite the evidence for specific claims and include relevant post links so another chat can reproduce the conclusion. Deliver the absolute `insights.md` path as well as its evidence bundle path.

After saving authored conclusions, register them and their evidence in the existing catalogue:

```sh
.venv/bin/python scripts/reel_knowledge.py sync-workspace
.venv/bin/python scripts/reel_knowledge.py reports
```

Keep registered artifacts under this workspace's analytics/research report directories. For a separate dated `insights.md`, link the original workspace evidence bundle using a relative Markdown link so the importer can validate its actual account and metric snapshots. Inspect the import result; a saved file alone does not prove DB registration. Repeating an unchanged import is idempotent. If registration fails, preserve the file and report that it remains unregistered rather than claiming the management portal includes it. Knowledge registration is offline and does not contact Meta or read Keychain.

Use returned catalogue IDs when connecting a conclusion to a strategy recommendation or an experiment record. Do not invent a Reel/version/job or snapshot association from narrative wording; the DB validates identity and account consistency.

When the sample is too small for trends, give a per-post baseline and call out the coverage gap; four posts do not establish a best posting time. Offer a concrete test that preserves the Q&A format and meaning. Use `$reel-analytics-experiments` to save a hypothesis and decision rule when requested; an ordinary insight report creates no experiment or automation.

Analysis never approves or publishes a Reel, changes the posting schedule, retries a failed job, or authorizes paid distribution. No external model or provider is needed.
