"""Persistent local index of YouTube sources, logical Reels, versions and links."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .youtube import normalize_youtube_url

DEFAULT_DB = "data/reel-library.sqlite3"
SOURCE_STATUSES = {"queued", "processing", "analyzed", "completed", "partial", "blocked", "failed"}
REEL_STATUSES = {"draft", "reviewed", "approved", "published", "archived", "blocked"}


class LibraryError(ValueError):
    """Invalid local library input or unavailable registered artifact."""


def _now():
    return datetime.now(timezone.utc).isoformat()


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _hash(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _local_path(value, base=None):
    if not isinstance(value, (str, Path)) or not str(value).strip() or "://" in str(value):
        raise LibraryError("Require a local filesystem path, not a URL")
    path = Path(value).expanduser()
    return ((Path(base) / path) if base and not path.is_absolute() else path).resolve()


def _read(path):
    try:
        if path.stat().st_size > 8 * 1024 * 1024:
            raise LibraryError("Import JSON exceeds 8 MiB")
        result = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(result, dict):
            raise LibraryError("Import JSON must be an object")
        return result
    except (OSError, ValueError) as exc:
        raise LibraryError(f"Cannot read local import JSON: {exc}") from exc


def _milliseconds(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise LibraryError("Source times must be finite nonnegative seconds")
    return round(value * 1000)


def _shared_url(value):
    if not isinstance(value, str) or len(value) > 4096 or any(ord(c) < 33 for c in value):
        raise LibraryError("Shared link must be an HTTP or HTTPS URL")
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError
        parsed.port
    except ValueError as exc:
        raise LibraryError("Shared link must be an HTTP or HTTPS URL without embedded credentials") from exc
    host = parsed.hostname.lower()
    local = host == "localhost" or host.endswith((".localhost", ".local"))
    try:
        local = local or not ipaddress.ip_address(host).is_global
    except ValueError:
        pass
    return value, host, bool(local)


def _review_text(value, limit=2000):
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _review_summary(recipe, sha):
    """Expose actionable latest-version notes without returning a whole recipe."""
    evidence = recipe.get("assistant_review_evidence")
    evidence = evidence if isinstance(evidence, dict) else {}
    raw_notes = evidence.get("caption_issues") or []
    if isinstance(raw_notes, str):
        raw_notes = [raw_notes]
    notes = []
    for note in raw_notes[:50] if isinstance(raw_notes, list) else []:
        if isinstance(note, str):
            item = {"severity": "note", "text": _review_text(note), "detail": ""}
        elif isinstance(note, dict):
            text = next((_review_text(note.get(key)) for key in ("text", "note", "message") if _review_text(note.get(key))), "")
            detail = next((_review_text(note.get(key)) for key in ("action", "reason", "evidence") if _review_text(note.get(key))), "")
            item = {"severity": _review_text(note.get("severity"), 80) or "note", "text": text or detail,
                    "detail": detail if text else ""}
        else:
            continue
        if item["text"]:
            notes.append(item)
    raw_flags = evidence.get("native_camera_flags") or []
    if isinstance(raw_flags, str):
        raw_flags = [raw_flags]
    flags = [_review_text(flag) for flag in raw_flags[:50] if _review_text(flag)] if isinstance(raw_flags, list) else []
    matches = bool(sha and evidence.get("video_sha256") == sha)
    checks = recipe.get("machine_checks")
    checks = checks if isinstance(checks, dict) else {}
    audio = recipe.get("full_audio_audition_claimed", checks.get("audio_listened_by_human", False)) is True
    return {"sampled_visual_reviewed": matches, "evidence_matches_version": matches,
            "full_audio_audition": audio, "notes": notes, "native_camera_flags": flags,
            "caption_note_count": len(notes), "has_notes": bool(notes or flags)}


class LibraryStore:
    def __init__(self, dbpath=DEFAULT_DB):
        self.dbpath = _local_path(dbpath)
        self.dbpath.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS videos (
                  id INTEGER PRIMARY KEY, youtube_id TEXT NOT NULL UNIQUE, url TEXT NOT NULL,
                  title TEXT, uploader TEXT, duration REAL, status TEXT NOT NULL DEFAULT 'queued',
                  last_error TEXT, metadata_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS runs (
                  id INTEGER PRIMARY KEY, video_id INTEGER NOT NULL REFERENCES videos(id),
                  import_key TEXT NOT NULL UNIQUE, status TEXT NOT NULL, error TEXT, mode TEXT NOT NULL DEFAULT 'discovery',
                  candidate_count INTEGER NOT NULL DEFAULT 0, metadata_json TEXT NOT NULL,
                  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS candidates (
                  id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id), candidate_key TEXT NOT NULL,
                  question TEXT, start_ms INTEGER, end_ms INTEGER, metadata_json TEXT NOT NULL,
                  UNIQUE(run_id,candidate_key));
                CREATE TABLE IF NOT EXISTS reels (
                  id INTEGER PRIMARY KEY, video_id INTEGER NOT NULL REFERENCES videos(id),
                  start_ms INTEGER NOT NULL, end_ms INTEGER NOT NULL, question TEXT NOT NULL,
                  status TEXT NOT NULL DEFAULT 'draft', revision_of_id INTEGER REFERENCES reels(id),
                  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE(video_id,start_ms,end_ms));
                CREATE TABLE IF NOT EXISTS versions (
                  id INTEGER PRIMARY KEY, reel_id INTEGER NOT NULL REFERENCES reels(id), run_id INTEGER REFERENCES runs(id),
                  revision_of_id INTEGER REFERENCES versions(id), question TEXT NOT NULL,
                  local_video_path TEXT NOT NULL, recipe_path TEXT NOT NULL, captions_path TEXT,
                  sha256 TEXT NOT NULL, recipe_json TEXT NOT NULL, created_at TEXT NOT NULL,
                  UNIQUE(reel_id,sha256));
                CREATE TABLE IF NOT EXISTS shared_links (
                  id INTEGER PRIMARY KEY, reel_id INTEGER NOT NULL REFERENCES reels(id), url TEXT NOT NULL,
                  provider TEXT NOT NULL, label TEXT, is_local_url INTEGER NOT NULL DEFAULT 0,
                  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE(reel_id,url));
            """)
            if "mode" not in {row["name"] for row in db.execute("PRAGMA table_info(runs)")}:
                db.execute("ALTER TABLE runs ADD COLUMN mode TEXT NOT NULL DEFAULT 'discovery'")
                for row in db.execute("SELECT id,metadata_json FROM runs").fetchall():
                    db.execute("UPDATE runs SET mode=? WHERE id=?", (json.loads(row["metadata_json"]).get("mode", "discovery"), row["id"]))

    @contextmanager
    def _db(self):
        try:
            db = sqlite3.connect(self.dbpath, timeout=30)
        except sqlite3.Error as exc:
            raise LibraryError(f"Cannot open library database: {exc}") from exc
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        except sqlite3.Error as exc:
            raise LibraryError(f"Library database operation failed: {exc}") from exc
        finally:
            db.close()

    def upsert_video(self, url, **metadata):
        try:
            canonical = normalize_youtube_url(url)
        except Exception as exc:
            raise LibraryError(f"Invalid YouTube URL: {exc}") from exc
        youtube_id = canonical.rsplit("=", 1)[1]
        status = metadata.get("status")
        if status is not None and (not isinstance(status, str) or status not in SOURCE_STATUSES):
            raise LibraryError("Invalid source status")
        for field in ("title", "uploader", "error"):
            if metadata.get(field) is not None and not isinstance(metadata[field], str):
                raise LibraryError(f"{field} must be text")
        if metadata.get("duration") is not None and (type(metadata["duration"]) not in (int, float) or not math.isfinite(metadata["duration"]) or metadata["duration"] <= 0):
            raise LibraryError("duration must be finite positive seconds")
        with self._db() as db:
            old = db.execute("SELECT * FROM videos WHERE youtube_id=?", (youtube_id,)).fetchone()
            combined = {**(json.loads(old["metadata_json"]) if old else {}), **metadata}
            stamp = _now()
            values = (canonical, metadata.get("title", old["title"] if old else None),
                      metadata.get("uploader", old["uploader"] if old else None),
                      metadata.get("duration", old["duration"] if old else None),
                      status or (old["status"] if old else "queued"),
                      metadata.get("error", old["last_error"] if old else None), _json(combined), stamp)
            if old:
                db.execute("UPDATE videos SET url=?,title=?,uploader=?,duration=?,status=?,last_error=?,metadata_json=?,updated_at=? WHERE id=?", (*values, old["id"]))
                identifier = old["id"]
            else:
                identifier = db.execute("INSERT INTO videos(url,title,uploader,duration,status,last_error,metadata_json,updated_at,youtube_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)", (*values, youtube_id, stamp)).lastrowid
        return self.get_video(identifier)

    def list_videos(self):
        with self._db() as db:
            rows = db.execute("""SELECT v.*,
                coalesce((SELECT max(n.candidate_count) FROM runs n WHERE n.video_id=v.id AND n.mode NOT IN ('exact','revision')),0) candidate_count,
                (SELECT count(*) FROM candidates c JOIN runs n ON n.id=c.run_id WHERE n.video_id=v.id) candidate_occurrence_count,
                (SELECT count(*) FROM reels r WHERE r.video_id=v.id AND EXISTS(SELECT 1 FROM versions x WHERE x.reel_id=r.id)) rendered_reel_count,
                (SELECT count(*) FROM versions x JOIN reels r ON r.id=x.reel_id WHERE r.video_id=v.id) version_count,
                (SELECT count(*) FROM shared_links l JOIN reels r ON r.id=l.reel_id WHERE r.video_id=v.id) shared_link_count
                FROM videos v ORDER BY v.updated_at DESC,v.id DESC""").fetchall()
        return [{**dict(row), "metadata": json.loads(row["metadata_json"])} for row in rows]

    def get_video(self, identifier):
        result = next((row for row in self.list_videos() if row["id"] == identifier), None)
        if result is not None:
            result["reels"] = self.list_reels(identifier)
            with self._db() as db:
                result["runs"] = [dict(r) for r in db.execute("SELECT * FROM runs WHERE video_id=? ORDER BY id DESC", (identifier,))]
        return result

    def list_reels(self, video_id=None):
        query = """SELECT r.*, x.id version_id,x.local_video_path,x.recipe_path,x.captions_path,x.sha256,x.recipe_json,
            (SELECT count(*) FROM versions v WHERE v.reel_id=r.id) version_count
            FROM reels r LEFT JOIN versions x ON x.id=(SELECT max(id) FROM versions WHERE reel_id=r.id)"""
        with self._db() as db:
            rows = db.execute(query + (" WHERE r.video_id=?" if video_id is not None else "") + " ORDER BY r.id DESC", (() if video_id is None else (video_id,))).fetchall()
            results = []
            for row in rows:
                item = dict(row)
                recipe = json.loads(item.pop("recipe_json") or "{}")
                item.update(speaker_name=_review_text(recipe.get("speaker_name"), 500) or None,
                            credit=_review_text(recipe.get("credit"), 2000) or None,
                            review_summary=_review_summary(recipe, row["sha256"]))
                item.update(start=row["start_ms"] / 1000, end=row["end_ms"] / 1000,
                            shared_links=[dict(link) for link in db.execute("SELECT * FROM shared_links WHERE reel_id=? ORDER BY id", (row["id"],))])
                results.append(item)
        return results

    def get_overview(self):
        """Summarize saved records; processing statuses do not inspect workers."""
        videos = self.list_videos()
        reels = [reel for reel in self.list_reels() if reel["version_count"] > 0]
        return {"sources": len(videos), "distinct_reels": len(reels),
                "versions": sum(reel["version_count"] for reel in reels),
                "shared_links": sum(len(reel["shared_links"]) for reel in reels),
                "source_statuses": {status: sum(video["status"] == status for video in videos) for status in sorted(SOURCE_STATUSES)},
                "reel_statuses": {status: sum(reel["status"] == status for reel in reels) for status in sorted(REEL_STATUSES)},
                "clips_with_review_notes": sum(reel["review_summary"]["has_notes"] for reel in reels),
                "clips_with_caption_notes": sum(bool(reel["review_summary"]["notes"]) for reel in reels),
                "sampled_visual_reviewed": sum(reel["review_summary"]["sampled_visual_reviewed"] for reel in reels),
                "full_audio_auditioned": sum(reel["review_summary"]["full_audio_audition"] for reel in reels)}

    def get_reel(self, identifier):
        item = next((row for row in self.list_reels() if row["id"] == identifier), None)
        if item is not None:
            with self._db() as db:
                item["versions"] = []
                for row in db.execute("SELECT id,reel_id,run_id,revision_of_id,question,local_video_path,recipe_path,captions_path,sha256,created_at,recipe_json FROM versions WHERE reel_id=? ORDER BY id DESC", (identifier,)):
                    version = dict(row)
                    recipe = json.loads(version.pop("recipe_json"))
                    version.update(start=recipe.get("start"), end=recipe.get("end"))
                    item["versions"].append(version)
        return item

    def update_reel_status(self, reel_id, status):
        if not isinstance(status, str) or status not in REEL_STATUSES or self.get_reel(reel_id) is None:
            raise LibraryError("Unknown Reel or invalid review status")
        with self._db() as db:
            db.execute("UPDATE reels SET status=?,updated_at=? WHERE id=?", (status, _now(), reel_id))
        return self.get_reel(reel_id)

    def add_shared_link(self, reel_id, url, provider=None, label=None):
        if self.get_reel(reel_id) is None:
            raise LibraryError("Unknown Reel")
        url, host, local = _shared_url(url)
        if any(v is not None and (not isinstance(v, str) or len(v) > 500) for v in (provider, label)):
            raise LibraryError("Link provider and label must be short text")
        stamp = _now()
        with self._db() as db:
            db.execute("INSERT INTO shared_links(reel_id,url,provider,label,is_local_url,created_at,updated_at) VALUES(?,?,?,?,?,?,?) ON CONFLICT(reel_id,url) DO UPDATE SET provider=excluded.provider,label=excluded.label,updated_at=excluded.updated_at", (reel_id, url, provider or host, label, int(local), stamp, stamp))
            return dict(db.execute("SELECT * FROM shared_links WHERE reel_id=? AND url=?", (reel_id, url)).fetchone())

    def update_shared_link(self, link_id, url=None, provider=None, label=None):
        if any(v is not None and (not isinstance(v, str) or len(v) > 500) for v in (provider, label)):
            raise LibraryError("Link provider and label must be short text")
        with self._db() as db:
            row = db.execute("SELECT * FROM shared_links WHERE id=?", (link_id,)).fetchone()
            if row is None:
                raise LibraryError("Unknown shared link")
            value, host, local = _shared_url(url if url is not None else row["url"])
            try:
                db.execute("UPDATE shared_links SET url=?,provider=?,label=?,is_local_url=?,updated_at=? WHERE id=?", (value, provider if provider is not None else row["provider"], label if label is not None else row["label"], int(local), _now(), link_id))
            except sqlite3.IntegrityError as exc:
                raise LibraryError("That link is already registered for this Reel") from exc
            return dict(db.execute("SELECT * FROM shared_links WHERE id=?", (link_id,)).fetchone())

    def import_recipe(self, path, *, run_id=None, source_url=None, video_path=None, _seen=None):
        path = _local_path(path)
        seen = set() if _seen is None else _seen
        if path in seen:
            raise LibraryError("Cyclic recipe revision relation")
        seen.add(path)
        recipe = _read(path)
        source = recipe.get("source") or {}
        if not isinstance(source, dict):
            raise LibraryError("Recipe source metadata must be an object")
        url = source_url or recipe.get("source_url") or source.get("canonical_url")
        recorded_url = recipe.get("source_url") or source.get("canonical_url")
        if source_url and recorded_url:
            try:
                same_source = normalize_youtube_url(source_url) == normalize_youtube_url(recorded_url)
            except Exception as exc:
                raise LibraryError(f"Invalid recipe source URL: {exc}") from exc
            if not same_source:
                raise LibraryError("Recipe belongs to a different YouTube source")
        video = self.upsert_video(url, **{k: v for k, v in source.items() if k not in {"url", "status"}})
        try:
            start, end = _milliseconds(recipe.get("start")), _milliseconds(recipe.get("end"))
            question = recipe.get("question")
            if end <= start or not isinstance(question, str) or not question.strip():
                raise LibraryError("A Reel needs a question and a positive source interval")
            manifest = _read(path.parent / "manifest.json") if (path.parent / "manifest.json").is_file() else {}
            output = _local_path(video_path or recipe.get("output_video_path") or manifest.get("video_path") or "reel.mp4", path.parent)
            if output.suffix.lower() != ".mp4" or not output.is_file():
                raise LibraryError("Rendered Reel must be an existing local MP4")
            sha = _hash(output)
            expected = recipe.get("output_sha256") or manifest.get("video_sha256")
            if expected and expected != sha:
                raise LibraryError("Rendered MP4 no longer matches its recorded SHA256")
            captions = path.parent / "captions.srt"
            previous = recipe.get("revision_of")
            if previous:
                previous = _local_path(previous, path.parent)
                with self._db() as db:
                    known = db.execute("SELECT x.id,r.video_id FROM versions x JOIN reels r ON r.id=x.reel_id WHERE x.recipe_path=? OR x.local_video_path=?", (str(previous), str(previous))).fetchone()
                    if known and known["video_id"] != video["id"]:
                        raise LibraryError("Revision parent belongs to a different YouTube source")
                parent_recipe = previous if previous.suffix.lower() == ".json" else previous.parent / "recipe.json"
                if not known and parent_recipe.is_file():
                    self.import_recipe(parent_recipe, source_url=url, _seen=seen)
            with self._db() as db:
                prior = None
                if previous:
                    previous = str(previous)
                    prior = db.execute("SELECT x.id,x.reel_id,r.video_id FROM versions x JOIN reels r ON r.id=x.reel_id WHERE x.recipe_path=? OR x.local_video_path=? ORDER BY x.id DESC LIMIT 1", (previous, previous)).fetchone()
                    if prior and prior["video_id"] != video["id"]:
                        raise LibraryError("Revision parent belongs to a different YouTube source")
                known = db.execute("SELECT x.id,x.reel_id,x.sha256 FROM versions x JOIN reels r ON r.id=x.reel_id WHERE r.video_id=? AND (x.recipe_path=? OR x.sha256=?) ORDER BY x.id DESC LIMIT 1", (video["id"], str(path), sha)).fetchone()
                stamp = _now()
                if prior or known:
                    reel_id = prior["reel_id"] if prior else known["reel_id"]
                else:
                    db.execute("INSERT INTO reels(video_id,start_ms,end_ms,question,created_at,updated_at) VALUES(?,?,?,?,?,?) ON CONFLICT(video_id,start_ms,end_ms) DO NOTHING", (video["id"], start, end, question, stamp, stamp))
                    reel_id = db.execute("SELECT id FROM reels WHERE video_id=? AND start_ms=? AND end_ms=?", (video["id"], start, end)).fetchone()[0]
                existing = db.execute("SELECT id FROM versions WHERE reel_id=? AND sha256=?", (reel_id, sha)).fetchone()
                db.execute("INSERT INTO versions(reel_id,run_id,revision_of_id,question,local_video_path,recipe_path,captions_path,sha256,recipe_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(reel_id,sha256) DO UPDATE SET local_video_path=excluded.local_video_path,recipe_path=excluded.recipe_path,captions_path=excluded.captions_path,recipe_json=excluded.recipe_json", (reel_id, run_id, prior["id"] if prior else None, question, str(output), str(path), str(captions) if captions.is_file() else None, sha, _json(recipe), stamp))
                version_id = db.execute("SELECT id FROM versions WHERE reel_id=? AND sha256=?", (reel_id, sha)).fetchone()[0]
                latest = db.execute("SELECT max(id) FROM versions WHERE reel_id=?", (reel_id,)).fetchone()[0]
                if version_id == latest:
                    db.execute("UPDATE reels SET start_ms=?,end_ms=?,question=?,updated_at=? WHERE id=?", (start, end, question, stamp, reel_id))
            self.upsert_video(url, status="completed", error=None)
            return {"video_id": video["id"], "reel_id": reel_id, "version_id": version_id, "created_version": existing is None, "status": "imported"}
        except (OSError, ValueError) as exc:
            self.upsert_video(url, status="blocked", error=str(exc))
            if isinstance(exc, LibraryError):
                raise
            raise LibraryError(str(exc)) from exc

    def import_run(self, path):
        path = _local_path(path)
        path = path / "run.json" if path.is_dir() else path
        if path.name != "run.json":
            item = self.import_recipe(path)
            return {**item, "run_id": None, "reel_ids": [item["reel_id"]], "imported_versions": int(item["created_version"])}
        report = _read(path)
        source = report.get("source") or {}
        clips, config = report.get("clips") or [], report.get("config") or {}
        if not isinstance(source, dict) or not isinstance(config, dict) or not isinstance(clips, list) or any(not isinstance(c, dict) for c in clips):
            raise LibraryError("Run source/config must be objects and clips must be an array of objects")
        url = report.get("source_url") or source.get("canonical_url") or config.get("url")
        if not url and clips:
            first = clips[0]
            recipe = first.get("recipe_path") or str(path.parent / "clips" / str(first.get("id", "qa-001")) / "recipe.json")
            retained = _read(_local_path(recipe, path.parent))
            url = retained.get("source_url") or retained.get("source", {}).get("canonical_url")
            source = retained.get("source") or source
        video = self.upsert_video(url, **{k: v for k, v in source.items() if k not in {"url", "status"}})
        candidates = report.get("candidates")
        shortlist = path.parent / "shortlist.json"
        if candidates is None and shortlist.is_file():
            selection = _read(shortlist)
            candidates = selection.get("candidates", selection.get("selected", []))
        candidates = candidates or []
        if not isinstance(candidates, list) or any(not isinstance(c, dict) for c in candidates):
            raise LibraryError("Run candidates must be an array of objects")
        if len({str(c.get("id", i)) for i, c in enumerate(candidates)}) != len(candidates):
            raise LibraryError("Run candidate IDs must be unique")
        stamp = _now()
        with self._db() as db:
            db.execute("INSERT INTO runs(video_id,import_key,status,error,mode,candidate_count,metadata_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(import_key) DO UPDATE SET status=excluded.status,error=excluded.error,mode=excluded.mode,candidate_count=excluded.candidate_count,metadata_json=excluded.metadata_json,updated_at=excluded.updated_at", (video["id"], str(path), report.get("status", "partial"), report.get("error"), report.get("mode", "discovery"), len(candidates), _json(report), stamp, stamp))
            run_id = db.execute("SELECT id FROM runs WHERE import_key=?", (str(path),)).fetchone()[0]
            db.execute("DELETE FROM candidates WHERE run_id=?", (run_id,))
            for index, candidate in enumerate(candidates):
                db.execute("INSERT INTO candidates(run_id,candidate_key,question,start_ms,end_ms,metadata_json) VALUES(?,?,?,?,?,?)", (run_id, str(candidate.get("id", index)), candidate.get("question") or candidate.get("title"), _milliseconds(candidate["start"]) if "start" in candidate else None, _milliseconds(candidate["end"]) if "end" in candidate else None, _json(candidate)))
        imported, errors, version_ids = [], [], set()
        for clip in clips:
            try:
                recipe = clip.get("recipe_path") or str(path.parent / "clips" / str(clip.get("id", "qa-001")) / "recipe.json")
                result = self.import_recipe(_local_path(recipe, path.parent), run_id=run_id, source_url=url, video_path=clip.get("video_path"))
                imported.append(result["reel_id"])
                if result["created_version"]:
                    version_ids.add(result["version_id"])
            except (OSError, ValueError) as exc:
                errors.append(str(exc))
        reported = report.get("status")
        failed = reported in {"failed", "blocked"} or errors
        status = ("partial" if imported else ("failed" if reported == "failed" else "blocked")) if failed else ("completed" if imported else "analyzed" if reported == "discovered" else reported if reported in {"queued", "processing"} else "partial")
        error = "; ".join(filter(None, [report.get("error"), *errors])) or None
        with self._db() as db:
            db.execute("UPDATE runs SET status=?,error=?,updated_at=? WHERE id=?", (status, error, _now(), run_id))
        self.upsert_video(url, status=status, error=error)
        return {"video_id": video["id"], "run_id": run_id, "reel_ids": sorted(set(imported)), "imported_versions": len(version_ids), "status": status, "errors": errors}

    def media_file(self, reel_id):
        reel = self.get_reel(reel_id)
        if not reel or not reel.get("local_video_path"):
            raise LibraryError("No registered render for this Reel")
        path = Path(reel["local_video_path"])
        if path.suffix.lower() != ".mp4" or not path.is_file() or _hash(path) != reel["sha256"]:
            raise LibraryError("Registered media is missing or changed")
        return path, reel["sha256"]
