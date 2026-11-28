---
name: reel-analytics-sync
description: Refresh Reel Studio's Instagram analytics into its local historical cache using the existing account connection. Use for requests to fetch or refresh results; routine interpretation of saved results uses reel-analytics-insights.
---

# Reel Analytics Sync

Collect available metrics for tracked published Reels and preserve dated local evidence. Work from the existing Reel Studio root; read `subprojects/analytics-insights/BRIEF.md` and root operating instructions first.

## Collection

Start with the offline status command:

```sh
.venv/bin/python scripts/reel_analytics.py status --json
```

Confirm the database, connected account, cached coverage, and last collection result. The live catalogue is `data/reel-library.sqlite3`; account credentials stay in the existing macOS Keychain. Do not read or print tokens, dump secret-bearing configuration, create another account connection, or change the database path to work around an auth error.

For a requested refresh:

```sh
.venv/bin/python scripts/reel_analytics.py sync --json
```

The default six-hour freshness window avoids repeated Meta calls. A fresh cache may be reused. Use `sync --force --json` when the user explicitly needs a new collection now, or a documented recovery requires bypassing that cache. Keep the default bounded limit of 200 published posts unless the requested scope needs another limit. Check `--help` before using flags beyond this contract.

Only `sync` contacts Meta in this analytics workflow. Do not add scraping, another provider, an LLM API key, OAuth changes, or publisher actions. A refresh collects metrics; it never approves, retries, uploads, publishes, or changes the schedule.

## Evaluate the result

Inspect the command's collection summary and per-post or per-metric errors. A successful process exit alone does not establish complete data. Report how many posts were refreshed, skipped as fresh, or failed, and which metric coverage remains unavailable.

Treat missing or denied metrics as unavailable, not zero. A rate limit, expired grant, unsupported metric, or partial response must not erase a previous usable snapshot or be described as a full refresh. Stop an all-failed run with a clear diagnosis and the existing Publishing & Reliability handoff for auth repair; do not loop forced requests. Never include raw request URLs, access tokens, or secret-bearing responses in reports.

Historical snapshots are append-only. Do not overwrite older observations, update the old latest-only cache by hand, or invent collection times for imported legacy rows. Keep the source and original capture time for legacy evidence.

## Deliver

Generate the offline evidence bundle if a report is useful:

```sh
.venv/bin/python scripts/reel_analytics.py report
```

State the account, collection time and timezone, data age, refreshed coverage, errors, and saved report path in plain language. Distinguish data captured now from older values retained after a partial fetch. Interpret performance with `$reel-analytics-insights`; a sync alone is not evidence of why a Reel performed well.
