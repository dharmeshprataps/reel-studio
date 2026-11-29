# Reel Studio management data

Reel production, publication, analytics, saved insights and reach strategy use the same **`data/reel-library.sqlite3`** catalogue. The subprojects are focused workflows over that catalogue. They do not operate separate databases.

## Connected records

| Record | Main tables | Links |
| --- | --- | --- |
| Source videos and edits | `videos`, `reels`, `versions` | Original video, logical moment, exact rendered version and local media |
| Publication | `instagram_accounts`, `instagram_jobs`, `shared_links` | Account, approved render, delivery state, published media and URL |
| Audience results | `reel_analytics_snapshots`, `reel_analytics_metrics`, `reel_analytics_run_events` | Account, published job/Reel, captured metrics, collection time and availability |
| Research articles | `knowledge_sources`, `knowledge_source_versions`, `knowledge_account_sources` | Stable source identity, source-note/metadata versions and account applicability |
| Reports and conclusions | `knowledge_reports`, `knowledge_report_versions` | Account, report kind, saved text, file provenance, metadata and immutable versions |
| Recommendations | `knowledge_recommendations`, `knowledge_recommendation_events` | Stable account-scoped ID, priority, status, action, confidence, measurement plan and decision history |
| Evidence | `knowledge_report_*` and `knowledge_recommendation_*` relation tables | Actual source versions, metric snapshot IDs, Reel IDs, exact render versions and publishing jobs |
| Review strategies and orders | `review_priority_plans`, `review_priority_entries`, `review_priority_snapshots` | Immutable parameter definitions and positions, predecessor/change reasons, exact render hashes, report versions, recommendation events and metric evidence |

For example, the subtitle recommendation for Reel 31 links to its published version 33, job 3 and metric snapshot 6. The recommendation about the five-slot plan can also link to failed job 4; a delivery failure remains distinct from an audience outcome.

Foreign keys and import validation reject missing or mismatched account, Reel, version, job and snapshot references. Source articles are reusable records; account-source relations establish their scope. A recommendation status is its own management decision and is not a Reel approval or publication state.

## Artifacts and the database

Markdown, JSON and CSV remain useful readable artifacts. The portal reads registered content and relationships from the database. Stored report text is an imported snapshot: changing a file on disk does not change that registered version until it is deliberately imported again.

An explicit new report version includes its content, metadata and resolved evidence bindings. Older versions retain their original evidence. Rescanning unchanged archived reports must not attach newly checked article versions to old conclusions. Recommendation imports are idempotent; a past sidecar cannot undo a later managed status decision.

Research uses `sources/sources.json` as an import/exchange artifact. A research report folder includes `recommendations.json` with its account, associated report path, stable recommendation IDs and explicit evidence links. Human prose is not scraped for guessed recommendation records. The initial sidecar mirrors the seven documented recommendations RR-01 through RR-07.

## Register and query

From the workspace:

```sh
.venv/bin/python scripts/reel_knowledge.py sync-workspace
.venv/bin/python scripts/reel_knowledge.py status
.venv/bin/python scripts/reel_knowledge.py recommendations
```

These commands are local. They do not contact Meta, retrieve articles, read credentials, approve Reels or advance the publisher. A repeat import of unchanged evidence does not create duplicate records.

The analytics CLI registers standard project reports as they are created. Authored `insights.md` and research output are imported after writing, following their updated skills. A custom analytics export outside the project's report directory remains an export and reports that it was not registered.

The existing Monday research heartbeat reads the updated workflow, writes its source/report/structured recommendation artifacts, imports them into this catalogue, then reads back the registered results. It uses the existing schedule rather than starting another worker.

## Portal and API

Open **http://127.0.0.1:8878/#knowledge** or choose **Insights & strategy** in the portal. It reads account-scoped recommendations, reports and sources after showing the page shell. Related Reel buttons open the current review; their evidence-version labels preserve the historical version used for a conclusion.

| Read endpoint | Purpose |
| --- | --- |
| `/api/knowledge/overview` | Account, catalogue counts and latest metric observation time |
| `/api/knowledge/sources` | Registered article provenance and versions |
| `/api/knowledge/reports` | Registered reports, kinds and evidence counts |
| `/api/knowledge/reports/ID` | Report metadata and evidence relations |
| `/api/knowledge/reports/ID/artifact` | Stored report text, served as plain text |
| `/api/knowledge/recommendations` | Current managed recommendations |
| `/api/knowledge/recommendations/RR-03` | One account-scoped recommendation and its history |
| `/api/reels/31/knowledge` | Registered reports and recommendations linked to a Reel |

The read API makes no implicit provider requests. Report artifacts come from the registered database snapshot, not an arbitrary filesystem path supplied in a URL. Current metric capture times remain distinct from report-save times.

## Scope

This integration connects the existing insights and strategy work to the management service. Formal experiment events still use their existing JSONL workflow and can cite registered report/recommendation IDs; a separate relational experiment engine is not claimed. This change does not turn a proposed recommendation into an implemented edit or a publishing authorization.

The [review-priority ledger](REVIEW_PRIORITIES.md) makes selected insight-led orders navigable at `/#priorities/PLAN_ID`. It records the parameters and reasons behind a priority separately from live render readiness. New orders append a predecessor, change type and reason; new-evidence changes require additional actual observations. Saved positions and parameter definitions cannot be overwritten, and opening the page never approves or publishes a Reel.

## Engineering control plane

Development work has separate records: private GitHub issues/PRs hold ticket scope and code, Vikunja holds the visual mirror, and `data/development/queue.sqlite3` holds atomic claims, role/worker identities, revisions, attempts and events. Its `development_tickets`, `development_runs` and `development_events` tables are not a second media catalogue. The queue refuses the live Reel database. Private run manifests and a recoverable delivery outbox sit beside it under ignored `data/development/`.

The [development contract](DEVELOPMENT_WORKFLOW.md) links these systems. Curated source references are published in the private repository's `resources/`; accepted decisions are versioned in `docs/decisions/`. Engineering research can refer to existing knowledge IDs without copying private performance bundles into GitHub or changing a Reel approval, strategy baseline or publishing job.
