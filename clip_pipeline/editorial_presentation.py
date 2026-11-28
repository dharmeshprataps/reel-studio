"""Compose source-attributed Instagram captions without generating new claims.

Curated context is opt-in and bound to the exact render, source and question.
This module does not alter media, review decisions, jobs or remote accounts.
"""
from __future__ import annotations

import json
import math
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .library import LibraryError


DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "config/instagram_editorial.json"
CAPTION_LIMIT = 2200
DEFAULT_DISCUSSION_PROMPT = "Which part of this answer needs more context or evidence?"


def _text(value, limit):
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if not value or len(value) > limit or any(ord(c) < 32 and c not in "\n\t" for c in value):
        return ""
    return value


def youtube_source_url(value):
    """Keep the public video identity, dropping tracking and other query data."""
    value = _text(value, 2000)
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password or parsed.port not in {None, 443, 80}:
            return ""
        host = (parsed.hostname or "").lower()
        if host == "youtu.be":
            identifier = parsed.path.strip("/")
        elif host in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
            if parsed.path == "/watch":
                values = parse_qs(parsed.query).get("v", [])
                identifier = values[0] if len(values) == 1 else ""
            else:
                match = re.fullmatch(r"/(?:live|shorts)/([A-Za-z0-9_-]{11})/?", parsed.path)
                identifier = match.group(1) if match else ""
        else:
            return ""
    except ValueError:
        return ""
    return "https://www.youtube.com/watch?v=" + identifier if re.fullmatch(r"[A-Za-z0-9_-]{11}", identifier) else ""


def load_editorial_config(path=DEFAULT_CONFIG):
    """Read optional reviewed copy; a missing file keeps question-only context."""
    path = Path(path)
    if not path.is_file():
        return {"schema_version": 1, "enabled": False}
    try:
        config = json.loads(path.read_text())
    except (OSError, ValueError):
        raise LibraryError("Editorial presentation configuration is unreadable") from None
    if not isinstance(config, dict) or config.get("schema_version") != 1:
        raise LibraryError("Editorial presentation configuration needs schema_version 1")
    return config


def _date_label(value):
    if not isinstance(value, str):
        return ""
    for shape, pattern in ((r"\d{8}", "%Y%m%d"), (r"\d{4}-\d{2}-\d{2}", "%Y-%m-%d")):
        if not re.fullmatch(shape, value):
            continue
        try:
            return datetime.strptime(value, pattern).strftime("%d %b %Y").lstrip("0")
        except ValueError:
            pass
    return ""


def _credit(recipe):
    credit = _text(recipe.get("credit"), 2000)
    if not credit:
        credit = " · ".join(filter(None, (_text(recipe.get("publisher"), 300), _text(recipe.get("show"), 300))))
    parts = [credit] if credit else []
    publication = _date_label(recipe.get("publication_date"))
    interview = _date_label(recipe.get("interview_date"))
    if publication and not re.search(r"\bpublished\s+\d{1,4}\b", credit, re.I):
        parts.append("Published " + publication)
    if interview and not re.search(r"\binterview(?:ed)?\s+\d{1,4}\b", credit, re.I):
        parts.append("Interview " + interview)
    return " · ".join(parts)


def _curated(recipe, sha256, config, account_id):
    if config.get("enabled") is not True:
        return None
    scope = config.get("account_id")
    if scope is not None and str(scope) != str(account_id):
        return None
    records = config.get("clips", [])
    records = records if isinstance(records, list) else []
    embedded = recipe.get("editorial_presentation")
    if isinstance(embedded, dict):
        records = [embedded, *records]
    source = youtube_source_url(recipe.get("source_url"))
    question = _text(recipe.get("question"), CAPTION_LIMIT)
    for record in records:
        if not isinstance(record, dict) or record.get("reviewed_context") is not True:
            continue
        if not source or not re.fullmatch(r"[a-f0-9]{64}", sha256 or ""):
            continue
        if (record.get("render_sha256") != sha256 or youtube_source_url(record.get("source_url")) != source
                or record.get("question") != question):
            continue
        context = _text(record.get("context"), 600)
        evidence = record.get("source_evidence")
        if not context or not isinstance(evidence, dict):
            continue
        quote = _text(evidence.get("quote"), 1500)
        interval = evidence.get("source_range")
        if (not quote or not isinstance(interval, list) or len(interval) != 2
                or any(type(x) not in {int, float} or not math.isfinite(x) or x < 0 for x in interval)
                or interval[1] <= interval[0]):
            continue
        return {**record, "context": context, "source_evidence": evidence}
    return None


def build_instagram_presentation(recipe, sha256, *, account_id=None, config=None):
    """Return caption and its provenance, with no implicit geopolitical summary.

    Unknown/stale context falls back to the supplied question, credit, public
    source reference and a discussion prompt. Optional paragraphs are omitted
    whole when necessary; a question or source credit is never silently cut.
    """
    config = load_editorial_config() if config is None else config
    question = _text(recipe.get("question"), CAPTION_LIMIT)
    if not question:
        raise LibraryError("An Instagram caption needs a nonempty question within its length limit")
    speaker = _text(recipe.get("speaker_name"), 500)
    credit = _credit(recipe)
    source = youtube_source_url(recipe.get("source_url"))
    attribution = "\n".join(filter(None, (speaker, "Source: " + credit if credit else "")))
    reference = "Full interview: " + source if source else ""
    mandatory = [question, attribution, reference]
    if len("\n\n".join(filter(None, mandatory))) > CAPTION_LIMIT:
        raise LibraryError("Question and complete source attribution exceed the Instagram caption limit")
    curated = _curated(recipe, sha256, config, account_id)
    context = curated["context"] if curated else ""
    topic = _text(curated.get("topic"), 80) if curated else ""
    series_map = config.get("series") if isinstance(config.get("series"), dict) else {}
    series = _text(series_map.get(topic), 100) if topic else ""
    prompt = (_text(curated.get("discussion_prompt"), 180) if curated else "")
    prompt = prompt or _text(config.get("discussion_prompt"), 180) or DEFAULT_DISCUSSION_PROMPT
    optional = {"series": series, "context": context, "prompt": prompt}

    def compose():
        return "\n\n".join(filter(None, (question, optional["series"], optional["context"], attribution, reference, optional["prompt"])))

    # Preserve every word of an accepted context paragraph or omit it whole.
    for key in ("prompt", "series", "context"):
        if len(compose()) <= CAPTION_LIMIT:
            break
        optional[key] = ""
    context_used = bool(optional["context"])
    return {"caption": compose(), "schema_version": 1,
            "basis": "curated_source_context" if context_used else "question_only",
            "topic": topic if context_used else None,
            "series": optional["series"] or None,
            "context": optional["context"] or None,
            "discussion_prompt": optional["prompt"] or None,
            "source_url": source or None,
            "record_id": curated.get("id") if context_used else None,
            "source_evidence": curated["source_evidence"] if context_used else None}
