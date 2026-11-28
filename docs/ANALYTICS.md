# Local analytics and insights

The Analytics & Insights work area preserves Instagram Reel results on this Mac and produces repeatable reports from that evidence. Its entry point is [the area brief](../subprojects/analytics-insights/BRIEF.md). It shares the existing `data/reel-library.sqlite3` catalogue and Keychain-backed Instagram connection; it does not run another publisher.

## Commands

Run from the Reel Studio workspace with the existing environment:

```sh
.venv/bin/python scripts/reel_analytics.py status --json
.venv/bin/python scripts/reel_analytics.py sync --json
.venv/bin/python scripts/reel_analytics.py report
.venv/bin/python scripts/reel_analytics.py profile-status --json
.venv/bin/python scripts/reel_analytics.py profile-sync --json
```

`status`, `profile-status`, `report` (alias `analyze`), and `export` use local data and make no Meta or Keychain calls. `sync` is the explicit collection step and now includes account-profile observations by default; `sync --media-only` preserves a media-only run. `profile-sync` collects account observations alone. Both collection paths use the existing grant and a six-hour recent-attempt cache. `--force --json` requests a new observation regardless of cache age. Use `--help` for the current argument contract.

## Profile audience measurements — added 28 November 2026

The main catalogue now includes append-only `reel_analytics_account_snapshots` and `reel_analytics_account_metrics`. They preserve account identity, actual capture time, Graph version, availability/reason, units, definition and exact requested metric window. Raw provider bodies, URLs and credentials are not saved. Status is offline and never obtains a token.

- `followers_count` is a point-in-time account total, verified against the [IG User reference](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/).
- `net_follower_change` is the signed difference between two actual follower-total captures with their timestamps. It may include reporting corrections or deactivations; it is not official daily net follows or attribution to a profile edit.
- `profile_links_taps` counts profile contact-component taps over the recorded requested UTC day. It is not profile visits.
- `follows_and_unfollows` is combined follow/unfollow activity, not a net count. The [account Insights reference](https://developers.facebook.com/documentation/instagram-platform/api-reference/instagram-user/insights) says it is unavailable below 100 followers; the collector retains that reason rather than recording zero.
- `profile_visits`, `attributed_follows`, and `returning_viewers` remain explicitly unavailable in this collector. Meta's [changelog](https://developers.facebook.com/docs/instagram-platform/changelog/) deprecated the `profile_views` time-series metric across all versions on 8 January 2025. No current replacement for profile visits was verified, so no follows-per-visit rate is fabricated.

Account Insights use the last complete UTC day and preserve the requested bounds. Repeated captures of the same window are revisions/observations, not new days to sum. Followers use actual capture time instead of that Insights window. API responses may lag; unavailable data is not zero.

After the updated service is loaded, the existing six-hour collector and **Refresh results** action also refresh account observations. No new background worker or automation is installed. The Instagram portal shows the cached **Profile audience measurements** panel. The account-only collector has its own nonblocking lease and six-hour TTL, so a second request does not race or repeat a recent attempt. A media authorization/provider stop prevents the combined sync from fanning out into account calls.

First successful read-only baseline: **28 November 2026, 11:26:05 IST**, account snapshot **1**, **1 follower**, and **0 profile contact taps** for the requested **27 November 00:00–28 November 00:00 UTC** window. Net change needs a later real follower capture. Follow/unfollow activity was unavailable below 100 followers; profile visits and attribution remain unavailable. This is the first API baseline, not necessarily a pre-edit control. Credential-free evidence: `output/profile-implementation/account-metrics-baseline.json`. Existing media reports remain media-only evidence bundles; use `profile-status` for this separate account history.

Reports are saved in a new directory under `subprojects/analytics-insights/reports/`. `report --output-dir NEW` selects another new destination. The bundle contains:

| File | Purpose |
| --- | --- |
| `report.md` | Readable baseline, comparisons, observations, limitations, and next measurements |
| `report.json` | Structured results with coverage, observation times, availability, and evidence |
| `reels.csv` | Per-post results linked to the local Reel and Instagram media |
| `metrics.csv` | Historical metric observations for audit and further analysis |

`export` writes the same evidence bundle. Creating a report does not refresh metrics. Its generation time and the observations' collection times have different meanings.

## Collection and local history

The existing publisher checks metrics every six hours while publishing is enabled. That path and the portal's **Refresh results** action use this same history collector. A process restart reuses recent snapshots rather than fetching them all again. No second polling automation is required. While the service is stopped, publishing is paused, or the Mac is unavailable, periodic collection does not run; explicit `sync` remains available with the existing authorization.

The collector reads only confirmed published jobs on the active account, bounded to 200 posts per sync. It requests each supported metric separately so a rejected metric can leave the others usable. Authentication and throttling failures stop further fan-out. Collection runs retain safe structured outcomes, including partial failures. Tokens remain in Keychain and are not stored in the analytics database or reports.

The initial metric catalogue is `views`, `reach`, `likes`, `comments`, `saved`, `shares`, `total_interactions`, `ig_reels_avg_watch_time`, and `ig_reels_video_view_total_time`. These are media-level lifetime observations. An empty response is unavailable, not a measured zero; Meta documents reporting delays of up to 48 hours. Current documentation does not establish numeric units for the two watch-time fields, so the implementation preserves their raw values without labeling them seconds or calculating retention. These definitions were checked on 27 November 2026 against the [official media insights reference](https://developers.facebook.com/documentation/instagram-platform/reference/instagram-media/insights).

The existing `instagram_metrics` table remains the latest-value cache used by the queue's existing performance adjustment. Historical evidence lives separately:

| Table | Stored evidence |
| --- | --- |
| `reel_analytics_run_events` | Start/finish events, account, timestamps, and safe collection summary |
| `reel_analytics_snapshots` | Account/job/Reel/media identity, collection time, origin, API version, availability, publication-age basis, and projected safe response |
| `reel_analytics_metrics` | Metric name, numeric value or missing state, period, unit, definition, and structured error code |
| `reel_analytics_migrations` | One-time legacy-import provenance |

These tables reject updates and deletions. The importer preserves each pre-existing latest row's original `fetched_at` time as one legacy observation. It cannot reconstruct observations that were overwritten before this subproject existed. The service mirrors newly available results to the legacy latest-value cache without altering the editorial ranking formula.

## Interpretation

Reports select the latest usable value per media and metric, retaining that value's own observation time. A later failed attempt does not make an older value fresh. Repeated cumulative snapshots are history, not additional views to sum. Differences between compatible snapshots describe observed change across collection times, not an official daily or hourly metric.

Present metric coverage, publication ages, and raw counts alongside rates. The custom four-action rate uses `(likes + comments + saved + shares) / views` or `/ reach`, and requires all numerator components and a positive denominator. Do not add `total_interactions` to those same actions. A sum of per-Reel reach includes overlapping audiences and must never be labeled unique account reach.

Four early posts can establish a baseline, but they do not establish a best topic, hook, speaker, or posting time. Distinguish measured observations from possible explanations and proposed tests. Compare similar post ages before making performance judgments; a later lifetime reading cannot supply a missing first-24-hour measurement.

The initial implementation covers this publisher's tracked Reels. Follower growth, account-wide unique reach, demographics, platform comparisons, and historical posts outside this ledger are not collected. Account insights have separate definitions and windows; they must be implemented explicitly rather than inferred by summing Reel observations. See [Meta's account insights reference](https://developers.facebook.com/documentation/instagram-platform/api-reference/instagram-user/insights) when extending that scope.

## Reusable skills

- [reel-analytics-sync](../.agents/skills/reel-analytics-sync/SKILL.md): collect and verify local evidence.
- [reel-analytics-insights](../.agents/skills/reel-analytics-insights/SKILL.md): interpret saved results with clear denominators and limitations.
- [reel-analytics-experiments](../.agents/skills/reel-analytics-experiments/SKILL.md): preserve hypotheses, measurement plans, later outcomes, and corrections.

These skills are project-local. New sessions can invoke them by name when discovered, or read their explicit file paths. An experiment's saved next-measurement time is a plan, not a reminder or automation. Analytics work does not approve clips, publish posts, retry deliveries, change the schedule, or authorize paid promotion.
