# Comparing saved Reel results

## Measurements and denominators

Keep missing values distinct from measured zero. A missing shares metric is not “no one shared it.” Do not convert API errors or unsupported fields to zeros, and do not silently replace a missing views count with reach. Different metrics can have different last usable observation times.

The current official [media-insights documentation](https://developers.facebook.com/documentation/instagram-platform/reference/instagram-media/insights) defines these media observations as lifetime metrics and notes that results may lag by up to 48 hours. State that lag when interpreting very new posts. The local cache currently collects media-level evidence, not account-wide audience statistics. Metric coverage and definitions can change; use recorded metadata and official documentation when extending collection.

State the denominator whenever presenting a rate. Examples, only with available compatible counts and a positive denominator:

- Share rate by views: `shares / views × 100`.
- Save rate by reach: `saved / reach × 100`.
- Interaction rate by reach: `total_interactions / reach × 100` when that metric and denominator are actually available for a compatible period. If using a custom sum of actions instead, name its components and do not also add `total_interactions`.

For a cohort rate, use `sum(numerators) / sum(denominators)` over the same eligible posts and state the coverage; an unweighted mean of rates answers a different question. Zero denominators produce an unavailable rate, not infinity or zero. A ratio based on one action can swing greatly; show the raw counts beside it.

Watch time requires explicit units from the metric definition. Do not label average watch time as a completion rate or retention curve. Dividing compatible average watch time by clip duration is only a duration-normalized watch-time ratio; replays can affect it and it is not the fraction of viewers who finished. If duration or units are unknown, skip that ratio.

## Historical snapshots

A published Reel may have several cumulative observations. For the latest report, select its latest eligible observation; for a dated report, select the latest observation available at the stated cutoff. Never add snapshots together.

Growth can be described by differences between two compatible snapshots for the same media and metric. State both capture times and elapsed interval. A negative difference can reflect reporting corrections; retain it and investigate rather than clamping it to zero. Capture time is not the time every view occurred, and irregular collection does not support hourly attribution.

Legacy imported rows retain their original capture time and provenance. A sync performed today does not make a legacy observation fresh. A fresh failed attempt does not make an older usable value fresh either.

## Fair comparisons

Use publication time and observation time to calculate each post's age. Compare results at similar elapsed ages, with matching metric definitions, account and periods. Exact first-24-hour performance requires an observation at that age or an explicitly labeled approximation; do not backfill it from a later lifetime count. If the history is insufficient, present descriptive latest counts with ages and avoid a fair-performance ranking claim.

Disclose eligible post count, missing coverage, age range and large differences in source, topic, speaker, length or distribution. Sum of per-post reach is not deduplicated account audience. Views do not necessarily mean unique people.

Small samples support baselines and hypotheses. They do not identify a reliable best hour, prove an editing choice caused growth, or justify a confident forecast. Repeated posts from one interview are also correlated observations. Prefer medians, ranges and concrete counts over a single dramatic percentage when outliers dominate. Do not invent a universal minimum sample size; state how much evidence actually exists and what uncertainty remains.

## Conclusions

Keep three layers distinct:

1. **Observed:** “Reel A has 4 shares from 500 observed views at age 25 hours.”
2. **Interpretation:** “This could mean the answer was especially worth forwarding, but topic and audience exposure also differed.”
3. **Test:** “For the next comparable batch, compare shorter versus longer question wording using share rate at the same post age.”

Those numbers are illustrative, not this account's results. Save real hypotheses before measuring outcomes, retain competing explanations, and specify when to collect again. A proposed test changes no production, review, publishing or schedule setting on its own.
