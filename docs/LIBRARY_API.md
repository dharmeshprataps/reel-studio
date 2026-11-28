# Local video and Reel library

The library records which YouTube videos have been queued or processed, how many distinct Reels were rendered from each, their saved versions, and the shared URLs you supply. It uses Python's standard-library SQLite and HTTP server; no hosted database, account connection, tunnel, or publishing service is required.

The persistent database defaults to `data/reel-library.sqlite3`. The **Reel Studio admin portal** is at **http://127.0.0.1:8878/** (also `/admin`) and accepts loopback bindings only. Port 3002 is not used.

The **Insights & strategy** view at `/#knowledge` reads registered analytics reports, authored conclusions, research sources and recommendations from that same catalogue. Its read API includes `/api/knowledge/overview`, `/sources`, `/reports`, `/recommendations` under the `/api/knowledge` prefix, report details/artifacts, and reverse links at `/api/reels/ID/knowledge`. See [the shared management data model](MANAGEMENT_DATA_MODEL.md) for the full routes, evidence relationships and offline import workflow.

The portal also has an optional **Instagram publishing** view at `/#instagram`, with official Meta authorization, macOS Keychain credential storage, version-specific approval, and a five-slot daily queue. Publishing starts disabled and requires account setup and eligible Reels. See [INSTAGRAM_PUBLISHING.md](INSTAGRAM_PUBLISHING.md) for the setup, API, additional SQLite tables, and current verification limits. The core library and Q&A rendering commands still work without an Instagram connection.

Double-click `scripts/start_reel_library.command` in Finder to start the service in the background and open the portal. The process is detached from the terminal; it stays available after the terminal or agent turn ends. This does not install login automation. Logs and the managed PID record are saved under `data/reel-library-service.*`.

The core library has four views, alongside the optional Instagram view:

- **Overview:** source, distinct-Reel, render-version and shared-link totals, plus the caption review queue.
- **Reel library:** real local thumbnails, question/speaker/source search, source/status/caption-note filters, pagination, inline video playback, source ranges, credits and saved versions.
- **Source videos:** saved processing states, separate proposal/Reel/version counts, and per-source run history. Saving a new URL creates a record for a future pipeline run.
- **Shared links:** add or edit post and cloud-review URLs with a provider and label. These URLs are stored records, not automatically verified uploads.

Each Reel review page shows SHA-bound sampled-frame/subtitle review separately from full audio audition. Notes come from the active render recipe. A status control records draft/reviewed/approved/published/archived/blocked decisions; changing that record does not perform review or publication.

Review links use `/#review/REEL_ID` (for example http://127.0.0.1:8878/#review/113). The review screen uses normal document scrolling on mobile, rather than a native review dialog. Its title, cached details and controls render first; video loading starts after the initial page paint with a player-only spinner. Record details hydrate independently, with timeout/error/retry handling. Video loading/buffering has its own overlay, Retry button and direct MP4 link. Video does not autoplay. New selections cancel stale detail requests, and source/status filters remain available when returning to the library.

The **Review priorities** view at `/#priorities` opens the latest saved insight-led order; `/#priorities/PLAN_ID` preserves a particular version. Links such as `/#review/59?plan=1` keep that order's rationale, parameters, qualifications and previous/next navigation alongside the ordinary review. Current status and changed render versions are shown without silently rearranging saved positions. See [review priorities and parameter history](REVIEW_PRIORITIES.md) for the append-only ledger and read endpoints.

The controller supports explicit lifecycle actions:

```sh
.venv/bin/python scripts/reel_library_service.py start --json
.venv/bin/python scripts/reel_library_service.py status --json
.venv/bin/python scripts/reel_library_service.py stop --json
.venv/bin/python scripts/reel_library_service.py open
```

It only stops a saved PID whose command matches this project and absolute database. A foreign process occupying port 8878 is reported, never killed. For foreground operation, the original command remains available:

```sh
.venv/bin/python -m clip_pipeline library serve
```

Keep a foreground process running while using the page, or use the background controller above. Restarting preserves database records. Paths point to local files; keep the original render folders available. The database is an index, not a second copy of every MP4.

## Import and everyday use

Q&A CLI runs can register their persisted results through the library integration. Use `--library-db PATH` for another database or `--no-library` to skip registration. Explicitly import an existing Q&A run directory, its `run.json`, or a saved `recipe.json`:

```sh
.venv/bin/python -m clip_pipeline library import output/qa-pipeline-reviewed
.venv/bin/python -m clip_pipeline library import output/jgQH_kplVsc-qa-02-reference/recipe.json
.venv/bin/python -m clip_pipeline library videos
.venv/bin/python -m clip_pipeline library reels --video-id 1
.venv/bin/python -m clip_pipeline library link 1 \
  'https://drive.google.com/file/d/YOUR_FILE_ID/view' \
  --provider google-drive --label 'Review copy'
```

Replace example IDs and URLs with actual values. Import only the delivered/selected outputs you intend to track; an indiscriminate import of test/debug directories would also register their renders. Importing does not upload files, create share URLs, verify publisher rights, or change a Reel's review/publication status.

## Counting rules

| Record | Identity and meaning |
| --- | --- |
| Video | Unique YouTube video ID; tracking parameters and alternate accepted YouTube URLs normalize to one canonical URL |
| Run | Unique imported `run.json` path; reimport updates its history record without duplicating its candidates |
| Candidate | A proposed Q&A moment within a run, whether or not rendered; `candidate_count` uses the largest discovery-run shortlist for that video, while `candidate_occurrence_count` retains total proposals across all runs |
| Logical Reel | A source moment initially matched by video ID plus millisecond interval; explicit revisions retain their parent's logical identity even when boundaries change |
| Version | A render identified by logical Reel and MP4 SHA256; visual or boundary revisions add versions, not additional Reels |
| Revision relation | A known `revision_of` recipe/MP4 connects versions; the logical Reel exposes its latest version's question/range/media, while each version retains its own original range |
| Shared link | One URL per Reel; several providers or destinations can coexist; adding a link does not imply publishing |

Reimporting an unchanged recipe or run is idempotent. Known recipe paths and MP4 hashes are matched within the source before creating an identity. Reimporting an older parent does not roll the Reel back from its latest revision. A parent recipe referenced by a local revision can be imported recursively to establish its relation; missing parent artifacts leave the supplied relation in recipe metadata without inventing a render. Cyclic or cross-source revision relations are rejected. `imported_versions` counts newly inserted versions from that import, so an unchanged run reimport returns zero.

Video statuses are `queued`, `processing`, `analyzed`, `completed`, `partial`, `blocked`, and `failed`. A discovery-only report with no renders becomes `analyzed`. Failed reports retain their error; a run with some valid renders and failures becomes `partial`. Status and run history record the imported information, not an independent claim that every possible moment in the source was exhausted.

Reel review statuses are `draft`, `reviewed`, `approved`, `published`, `archived`, and `blocked`. Imports start at `draft` and preserve an existing review status. A status action records a decision; the backend does not inspect media. Portal actions default to reviewer `user`; scripted actions can explicitly supply `review_actor: "assistant"` and a `review_note`. The status, current render approval/withdrawal, and attributed review event are saved atomically. Import and publication timestamps do not count as reviews. See [daily review tracking](DAILY_REEL_REVIEW.md) for the five-distinct-Reel goal and helper.

## HTTP endpoints

Request and response bodies are JSON except the homepage and MP4 route. Mutations require `Content-Type: application/json`, a valid body no larger than 1 MiB, a matching loopback `Host`, and same-origin browser `Origin`/`Referer` when present. CLI clients may omit those browser headers. No CORS access is enabled. Import JSON files are limited to 8 MiB and must be local paths.

| Method | Path | Body / response |
| --- | --- | --- |
| `GET` | `/health` | `{ "status": "ok", "local_only": true }` |
| `GET` | `/api/overview` | Persistent totals, saved source/Reel-status counts, and recorded review counts; no live worker supervision |
| `GET` | `/api/videos` | `{ "videos": [...] }`, with counts/status/error/metadata |
| `GET` | `/api/videos/{id}` | Video plus its Reels and imported run history; 404 when missing |
| `POST` | `/api/videos` or `/api/videos/upsert` | `{ "url": "https://youtu.be/...", "title": "...", "status": "queued" }`; returns the upserted video |
| `GET` | `/api/reels` | `{ "reels": [...] }`; optional `?video_id=1` |
| `GET` | `/api/reels/{id}` | Reel, versions, and shared links; 404 when missing |
| `POST` | `/api/runs/import` | `{ "path": "/absolute/local/run-or-recipe" }`; returns video/run/Reel IDs, new-version count, status, and import errors |
| `POST` | `/api/reels/{id}/links` | `{ "url": "https://...", "provider": "drive", "label": "Review copy" }` |
| `PUT` | `/api/links/{id}` | Update `url`, `provider`, or `label`; unspecified fields are retained |
| `POST` | `/api/reels/{id}/review` | Portal status save: `{ "status": "reviewed", "version_id": CURRENT_VERSION }`; exact displayed version required by the UI |
| `PATCH` | `/api/reels/{id}` | Legacy status route using the same review/approval validation; accepts `status`, optional `version_id`, `review_actor` and `review_note` |
| `GET` | `/api/reels/{id}/media` | Latest registered local MP4, with single byte-range support |
| `GET` | `/api/reels/{id}/media?download=1` | Same MP4 with an attachment filename |
| `GET` | `/api/reels/{id}/thumbnail` | Current registered recipe's local `qa-frame-2.jpg`, or 404; no stale-version fallback or arbitrary path |

IDs are database integers. Local file paths are returned to this local client for traceability. The media endpoint accepts a Reel ID, never an arbitrary path, and verifies the registered MP4's current SHA256 before serving it. A missing or changed file is rejected. `Range: bytes=START-END`, open-ended ranges, and suffix ranges return 206; unsatisfiable or multiple ranges return 416. No filesystem browsing route exists.

The portal uses POST for review decisions while retaining the legacy PATCH endpoint. Both use the same atomic decision, render-approval and user-event operation and same-origin guards. A non-JSON browser response reports the request method/HTTP status without exposing the body; mutations are never automatically retried because a decision may already have persisted. Reload an already-open portal after this asset update.

Reel list/detail responses add `speaker_name`, `credit` and a compact `review_summary`: normalized caption notes, native-camera flags, sampled review evidence and full-audio status. Sampled review is recorded only when its evidence hash matches the active MP4. Missing review evidence is unknown, not an implicit clean review. Whole recipe JSON is excluded from the list response. Admin HTML/CSS/JavaScript are packaged self-hosted assets and load under the portal's same-origin content policy.

Shared links must use HTTP or HTTPS and cannot contain embedded credentials. The backend stores the supplied URL without fetching it. It labels literal private/loopback IPs and localhost/local hostnames with `is_local_url`; the page shows those as local URLs. Other URLs are user-supplied destinations, not verified public uploads. The local preview address is not a public share link.

## Python API

```python
from clip_pipeline.library import LibraryStore
from clip_pipeline.library_server import create_server, serve_library

store = LibraryStore("data/reel-library.sqlite3")
video = store.upsert_video("https://youtu.be/jgQH_kplVsc", status="queued")
summary = store.import_run("output/qa-pipeline-reviewed")
reels = store.list_reels(video_id=video["id"])
store.add_shared_link(reels[0]["id"], "https://example.com/shared.mp4", provider="manual", label="Review")

# Blocking server; binding outside loopback is rejected.
serve_library("data/reel-library.sqlite3", host="127.0.0.1", port=8878)
```

`get_video`, `get_reel`, `list_videos`, `list_reels`, `import_recipe`, `update_shared_link`, `update_reel_status`, and `media_file` are also available. `create_server(store, host, port)` returns a `ThreadingHTTPServer` for managed startup/shutdown. Each store operation uses its own SQLite connection, with foreign keys enabled and persistent WAL journaling. Client input/artifact failures raise `LibraryError`, a `ValueError` subclass.

## Verification

The library tests exercise canonical source deduplication, restart persistence, repeated imports, distinct Reel/version counts, explicit revisions and parent imports, discovery-only and failed runs, multiple provider links, URL validation/local-link labeling, media integrity, HTTP CRUD, same-origin/Host rejection, body limits, range/download responses, and filesystem-route protection. They use temporary databases and byte fixtures, without starting the production port or importing debug output into the real database:

```sh
.venv/bin/python -m unittest discover -s tests -p 'test_library*.py' -v
node --test tests/test_admin_ui.mjs tests/test_admin_review.mjs
```

These checks validate indexing and local delivery. Existing Q&A rendering and editorial/audio review remain separate.
