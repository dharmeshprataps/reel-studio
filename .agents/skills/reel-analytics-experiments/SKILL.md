---
name: reel-analytics-experiments
description: Record and evaluate local editorial hypotheses for Reel Studio using cached performance evidence. Use to plan a comparison, save what to measure next, or assess a completed test without changing publishing or schedules.
---

# Reel Analytics Experiments

Turn observations into modest, reviewable editorial tests and preserve what was learned locally. Read `subprojects/analytics-insights/BRIEF.md` and [the experiment record](references/experiment-record.md).

## Plan before measuring

Read the relevant saved analytics bundle. Separate the observation from a possible explanation; record competing explanations. For a new hypothesis, append a `planned` event before collecting the test outcomes. Never present a test created after seeing results as a preregistered experiment.

If the idea comes from a registered insight or strategy recommendation, read its current main-catalogue record first with `scripts/reel_knowledge.py reports` or `recommendations`. Preserve the returned account/report/recommendation IDs in the experiment's `basis` alongside its artifact and snapshot references. A strategy recommendation is not an experiment merely because it proposes a test.

Choose a primary metric with its denominator and units, comparable posts, a post-age measurement window, a minimum evidence plan, and a decision rule. Change one editorial factor where practical while preserving the complete answer, qualifications, source credit and existing Q&A layout. Topic, speaker, source, duration and publishing hour are possible confounders; document what cannot be held similar. A simple exploratory comparison is acceptable if labeled exploratory.

Prefer “worth another comparable batch,” “inconclusive,” or “not supported yet” over declaring a winner from a few posts. A high number on one Reel is an observation, not proof of an editing rule or a prediction of virality. Do not invent a universal significance threshold or minimum sample size; explain the evidence plan chosen for this test.

## Save local events

Append JSON objects to `subprojects/analytics-insights/experiments/experiments.jsonl` following the reference. Create that directory/file only when there is an actual experiment to record. Preserve prior events; a later result or correction is a new event with the same experiment ID. Store no credentials, secrets, or raw Meta request URLs.

Formal experiment events remain in this JSONL artifact. The current knowledge importer registers sources, reports/conclusions and strategy recommendations; it does not import the experiment event stream. Do not claim a relational experiment record or portal experiment state simply because its underlying report is registered. Keep its main-catalogue references explicit so a later dedicated experiment integration can validate them.

Use the existing offline analytics CLI for results:

```sh
.venv/bin/python scripts/reel_analytics.py report
```

Match outcomes to saved post IDs, capture times and the planned age window. Missing observations stay missing. Cite the evidence bundle, counts, exclusions and competing explanations in a new result event. If the planned window was missed, record the deviation and limit the conclusion. Do not relabel later cumulative values as exact earlier outcomes.

Every active test has an owner, a next measurement time or trigger, and a concrete next action. Append decisions such as continue, revise or stop with a reason and evidence. When correcting a mistaken result, link the earlier event instead of erasing it.

## Scope

This skill writes local hypotheses and analysis only. Planning does not approve or render new Reels, publish posts, spend money, enable an automation, or change the five-per-day schedule. Route a requested production change through the existing Q&A and review workflow. Preserve the user's existing source permission declaration without requesting it again. Live measurement refresh uses `$reel-analytics-sync` only when fetching is requested; routine evaluation stays offline.

Deliver the saved experiment ID/path, the proposed comparison in plain language, what would count as useful evidence, and when to inspect results next. A saved next-measurement timestamp is a plan, not a scheduled reminder.
