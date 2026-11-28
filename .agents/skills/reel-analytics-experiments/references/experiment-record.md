# Local experiment events

Path relative to the workspace: `subprojects/analytics-insights/experiments/experiments.jsonl`.

One UTF-8 JSON object per line. Validate the object before appending; serialize a complete line in a locked append operation and flush it. If another analytics task can write concurrently, use a process lock around reading the latest state and appending. Do not rewrite the whole file or edit an old line. Read it as an event stream; the last valid event for an experiment represents its current recorded state. A malformed line should be reported and preserved for explicit repair, not silently discarded.

Each event carries the full current record so it can be understood independently:

| Field | Meaning |
| --- | --- |
| `schema_version` | `1` for this format |
| `event_id` | New unique ID for this appended event |
| `experiment_id` | Stable unique ID shared by all events for one hypothesis |
| `status` | `planned`, `running`, `measured`, `continued`, `revised`, `stopped`, or `corrected` |
| `created_at` | UTC ISO 8601 timestamp when the experiment was first recorded |
| `recorded_at` | UTC ISO 8601 timestamp for this event |
| `owner` | User or work-area name responsible for following up |
| `hypothesis` | Proposed relationship, labeled exploratory when appropriate |
| `basis` | Saved report path, snapshot time/IDs, and initial observation; include actual catalogue account/report/recommendation IDs when the idea derives from registered knowledge |
| `cohort` | Planned eligibility, group definitions, known Reel/media IDs and exclusions |
| `primary_metric` | Metric name, units, denominator, and aggregation rule |
| `comparison_window` | Post age/window and tolerance, not merely calendar date |
| `evidence_plan` | Intended comparable observations, missing-data handling and decision rule |
| `confounders` | Known alternative explanations or factors that differ |
| `observations` | Actual values, sample sizes, missingness and evidence paths; empty before results |
| `decision` | `pending`, `continue`, `revise`, `stop`, or `inconclusive`, plus reason |
| `next_measurement` | UTC time or an explicit trigger, who acts and what to measure; null when complete |
| `supersedes_event_id` | Previous event ID when this is a correction, otherwise null |

Use JSON null for unknown scalar values. Do not use a numeric zero for unknown performance. Keep planned criteria distinct from actual observations. Do not copy API payloads into this log; link the scrubbed local evidence bundle.

The main catalogue's knowledge layer stores sources, reports/conclusions and recommendations; this experiment JSONL stream is not imported by `reel_knowledge.py sync-workspace`. Preserve any referenced catalogue IDs exactly as returned, alongside paths and capture times. Do not invent a DB experiment ID or mark a recommendation `implemented` merely because an experiment was planned. A later experiment integration must migrate these real references rather than infer them from prose.

A follow-up may reveal that publication age, missing metrics or unequal topics made the result inconclusive. Retain the original plan and record that limitation rather than choosing new criteria that flatter the outcome. A changed hypothesis gets a `revised` event with the change explained; a different editorial question gets a new experiment ID.
