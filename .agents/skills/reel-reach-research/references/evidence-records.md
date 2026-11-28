# Source and recommendation evidence

The management catalogue is the existing `data/reel-library.sqlite3` database. Registered source/report versions, conclusions, recommendations and their relations are queried through `scripts/reel_knowledge.py`. The article index at `subprojects/reach-research/sources/sources.json` remains the local import/exchange artifact. Read its structure and preserve existing IDs, fields and history. This reference defines the meaning of evidence and the structured import, not a competing database.

The initial catalogue is an object with `schema_version`, `checked_at`, `discovery`, and a `sources` array. Source records use `id`, `url`, `read_url`, `title`, `publisher`, `published_at`, `updated_at`, `checked_at`, `evidence_type`, `source_claims`, `limitations`, `channel_implication`, `local_note`, `content_hash`, `newness`, and `retrieval`. Keep `url` as the cited/canonical source and `read_url` as retrieval provenance when they differ. Preserve `discovery` coverage failures and `retrieval` HTTP/content-check results.

At baseline, a source may be classified `new_to_library` while `newness.recent_publication` identifies a verified publication inside the recorded `window_days`. That flag is not evidence of complete recent-article discovery and does not imply that the source appeared after a previous successful run. Keep the run-level baseline/cutoff distinction explicit.

## Article records

Keep enough provenance to distinguish publication, discovery and later revision:

- Stable source ID, canonical URL, title and publisher/author.
- Actual publication date and update date when disclosed; unknown values remain unknown.
- Retrieval/check time, first discovery time when recorded, local note path, and a content hash for the normalized substantive content when available. A missing hash is not an unchanged-page result.
- Evidence type: official platform guidance, original observational study, experiment, or commentary. Record the actual study period, sample, methods and limits for empirical claims.
- Concise claims tied to the source page, relevant caveats, and access/content-readiness status. Preserve a changed claim's previous version in the dated notes/reports rather than rewriting the old conclusion as though it were always known.

Identify each run's discovery boundary: queries or checked indexes/feeds, check time and timezone, pages inspected, failed/incomplete targets, and the prior successful check if known. A partial search is not an exhaustive scan of newly published articles.

Classify novelty accurately:

| Classification | Meaning |
| --- | --- |
| Baseline | First collection; no prior library comparison exists |
| Newly published | A verified publication date is after the stated prior check/cutoff |
| New to library | Previously unrecorded source, including older or undated sources |
| Updated | Previously recorded page or guidance changed; explain the relevant change |
| Rechecked unchanged | A successful substantive-content comparison found no change |
| Unverified / inaccessible | Date, substantive content or comparison could not be established |

Do not change an earlier publication date because a publisher updates a page. Cosmetic navigation or footer changes are not evidence that Instagram's ranking system changed.

## Recommendation records

A report table can use these columns; detailed explanations may follow it:

| Field | Required meaning |
| --- | --- |
| Recommendation / priority | A concrete change, verification task, or measurement |
| External evidence | Source ID/URL, relevant claim, date, and evidence type |
| Our evidence | Post/render IDs, actual asset inspection limits, metric snapshot IDs and capture times |
| Applicability / confidence | Why the external evidence transfers to this case, with uncertainty and competing explanations |
| Proposed action | What would change, preserving the existing Q&A and review contract |
| Measurement | Metric, numerator/denominator if a rate, comparable post-age window, and missing-data handling |
| Status / next trigger | Current decision and what evidence or action would move it forward |

An official recommendation criterion can support a verification task; it does not prove that this account failed that criterion. A study association can justify an exploratory comparison; it does not establish a causal editing rule. An observed increase in this account can motivate a hypothesis; it does not validate the article's explanation.

For counts, use the latest eligible lifetime observation once per media. Preserve capture times and missingness. Do not present summed per-Reel reach as unique account reach, unknown watch-time units as seconds, or later cumulative values as exact earlier-age outcomes. Use the existing analytics skills for calculation and interpretation details.

## Structured recommendation sidecar

Save `recommendations.json` in the same dated research-report directory, including when there are no new recommendations: the explicit account field still scopes the report. Use the actual connected account ID from the catalogue, the workspace-relative report path, stable source IDs from `sources.json`, and real metric snapshot IDs. The importer validates that linked Reels, exact versions, jobs and snapshots belong together on that account. For account-level recommendations with no specific Reel, use an empty `reel_links` array rather than inventing a relation.

```json
{
  "schema_version": 1,
  "account_id": "ACTUAL_ACCOUNT_ID",
  "report_path": "subprojects/reach-research/reports/RUN/strategy-feedback.md",
  "recommendations": [
    {
      "id": "RR-01",
      "title": "A concrete recommendation",
      "status": "needs_verification",
      "confidence": "What is established and what remains uncertain",
      "action": "The proposed action; no publication authorization implied",
      "measurement": "Metric, denominator and comparable post-age window",
      "evidence": "Actual observation with capture time and inspection limits",
      "source_ids": [],
      "snapshot_ids": [],
      "reel_links": []
    }
  ]
}
```

The example is a shape, not evidence to import. Replace its account/report values and attach only supported links. A Reel-specific link uses `{"reel_id": 35, "version_id": 37, "job_id": 5}` only when those are the actual matching records. `action`, `measurement` and `evidence` may be text or structured JSON. Optional `priority` accepts `P0`–`P3` (or integers 0–3). Supported status values are `proposed`, `needs_verification`, `being_evaluated`, `supported`, `inconclusive`, `superseded`, `rejected`, and `implemented`; these are recommendation states, never Reel approvals.

Keep the same sidecar ID for the same recommendation within an account. A later report can revise evidence while preserving history. The sidecar's status seeds a new recommendation; imports preserve the current managed status for an existing recommendation, including when sidecar metadata changes. Use the explicit knowledge status operation with a reason when a real state transition is warranted; check current CLI help for its supported arguments. Do not edit a stale artifact to undo a later DB decision. The importer does not scrape recommendation tables from Markdown. Human prose and this sidecar should agree about the intended evidence; when their historical status differs from current managed state, label that distinction rather than rewriting an old report.

Run `.venv/bin/python scripts/reel_knowledge.py sync-workspace` after saving the artifacts and inspect its result. This links the source/report versions and recommendation evidence in the main database without a web or Meta call. Read back `recommendations`, `recommendation ID`, or `reel REEL_ID` to confirm the relationships. All commands emit JSON; global `--db` and `--workspace-root` options, when needed for an isolated fixture, precede the command. Routine work uses the existing workspace and database.
