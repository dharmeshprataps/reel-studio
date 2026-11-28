"""Public, untranslated YouTube captions with explicit timing provenance."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .pipeline import PipelineError
from .transcription import transcript_srt, validate_transcript
from .youtube import _common_command, _curated_info, _inspect_info, _run_downloader


def choose_caption_track(info, language=None):
    """Prefer matching manual captions, then the original automatic track only."""
    manual = info.get("subtitles") or {}
    automatic = info.get("automatic_captions") or {}
    original = info.get("language")
    originals = [key[:-5] for key in automatic if key.endswith("-orig")]
    same_language = [value for value in originals if original and value.split("-", 1)[0] == original.split("-", 1)[0]]
    if original and original not in originals and original.split("-", 1)[0] in same_language:
        original = original.split("-", 1)[0]
    elif original and original not in originals and len(same_language) == 1:
        original = same_language[0]
    elif len(originals) == 1 and (not original or original.split("-", 1)[0] == originals[0].split("-", 1)[0]):
        original = originals[0]
    wanted = list(dict.fromkeys(key for value in (language, original) if value
                               for key in (value, value.split("-", 1)[0])))
    for kind, tracks, keys in (
        ("manual", manual, wanted),
        ("automatic", automatic, [f"{original}-orig", original] if original else []),
    ):
        for key in keys:
            for track in tracks.get(key, []):
                # YouTube exposes translated automatic tracks alongside originals.
                query = parse_qs(urlsplit(track.get("url", "")).query)
                if track.get("ext") == "json3" and "tlang" not in query:
                    return {"kind": kind, "track_language": key,
                            "language": key.removesuffix("-orig"), "original_language": original}
    return None


def _milliseconds(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise PipelineError("Caption timestamp must be finite and nonnegative")
    return float(value) / 1000


def normalize_json3(data, *, duration, language, kind, source_url=None):
    """Normalize cue times; only expose word starts actually supplied by JSON3.

    Provider word ends are unavailable: ends are estimated from the next start.
    Segment-only manual captions keep words empty rather than inventing alignment.
    """
    if not isinstance(data, dict) or not isinstance(data.get("events"), list):
        raise PipelineError("YouTube captions are not a JSON3 event document")
    cues = []
    seen_words, seen_cues, redraws = set(), set(), {}
    for event in data["events"]:
        if not isinstance(event, dict):
            raise PipelineError("Caption event must be an object")
        fragments = event.get("segs") or []
        if not isinstance(fragments, list) or any(not isinstance(part, dict) for part in fragments):
            raise PipelineError("Caption fragments must be objects")
        text = " ".join("".join(str(part.get("utf8", "")) for part in fragments).split())
        if not text:
            continue
        start = _milliseconds(event.get("tStartMs", 0))
        end = min(float(duration), start + _milliseconds(event.get("dDurationMs", 0)))
        if start >= duration or end <= start:
            continue
        pieces = text.split()
        # Display windows overlap even for genuine repeated speech. Only equal
        # source timestamps identify duplicates, never text overlap alone.
        cue_identity = (start, text)
        if cue_identity in seen_cues:
            continue
        seen_cues.add(cue_identity)
        previous = redraws.get(start, [])
        repeated = len(previous) if previous and pieces[:len(previous)] == previous else 0
        redraws[start] = pieces
        words = []
        speech = [part for part in fragments if str(part.get("utf8", "")).strip()]
        word_offsets = len(speech) > 1 and all(
            len(str(part.get("utf8", "")).split()) == 1 and (index == 0 or "tOffsetMs" in part)
            for index, part in enumerate(speech))
        if word_offsets:
            for part in speech:
                word_start = start + _milliseconds(part.get("tOffsetMs", 0))
                if word_start < end:
                    words.append({"start": word_start, "end": end, "word": str(part["utf8"]).strip()})
            words = [word for word in words if (word["start"], word["word"]) not in seen_words]
            seen_words.update((word["start"], word["word"]) for word in words)
            if not words:
                continue
            pieces = [word["word"] for word in words]
        else:
            pieces = pieces[repeated:]
            if not pieces:
                continue
        if words:
            start = words[0]["start"]
        cues.append({"start": start, "end": end, "text": " ".join(pieces), "words": words})
    cues.sort(key=lambda cue: cue["start"])
    for index, cue in enumerate(cues):
        if cue["words"]:
            next_start = cues[index + 1]["start"] if index + 1 < len(cues) else cue["end"]
            cue["end"] = max(cue["words"][-1]["start"] + 0.001, min(cue["end"], next_start))
            for offset, word in enumerate(cue["words"]):
                word["end"] = cue["words"][offset + 1]["start"] if offset + 1 < len(cue["words"]) else cue["end"]
    transcript = validate_transcript({"schema_version": 1, "language": language, "duration": duration,
        "model": "youtube-captions", "segments": cues}, duration=duration)
    transcript["provenance"] = {"provider": "youtube", "caption_kind": kind, "source_url": source_url,
        "translated": False, "segment_timing": "provider_cues",
        "word_start_timing": "provider_offsets_when_available",
        "word_end_timing": "estimated_from_next_start",
        "segment_only_cues": sum(not cue["words"] for cue in cues)}
    return transcript


def fetch_youtube_captions(url, output_dir, *, language=None, max_duration=7200):
    """Fetch a public original/manual JSON3 track, or an explicit ASR fallback reason.

    Uses the existing bounded yt-dlp launcher; no cookies or access bypasses.
    Signed caption URLs remain inside yt-dlp and are never persisted in reports.
    """
    directory = Path(output_dir).expanduser().resolve()
    try:
        canonical, info = _inspect_info(url, max_duration)
        track = choose_caption_track(info, language)
        if not track:
            return {"available": False, "reason": "No matching manual or original-language automatic JSON3 captions available",
                    "source": _curated_info(canonical, info)}
        directory.mkdir(parents=True, exist_ok=False)
        _run_downloader([*_common_command(), "--skip-download", "--no-overwrites",
            "--write-subs" if track["kind"] == "manual" else "--write-auto-subs",
            "--sub-langs", "^" + re.escape(track["track_language"]) + "$", "--sub-format", "json3",
            "--output", str(directory / "captions.%(ext)s"), "--", canonical], timeout=120)
        files = list(directory.glob("*.json3"))
        if len(files) != 1:
            raise PipelineError("YouTube did not provide exactly one requested caption file")
        transcript = normalize_json3(json.loads(files[0].read_text()), duration=float(info["duration"]),
            language=track["language"], kind=track["kind"], source_url=canonical)
        target = directory / "transcript.json"
        target.write_text(json.dumps(transcript, ensure_ascii=False, indent=2) + "\n")
        subtitles = directory / "transcript.srt"
        subtitles.write_text(transcript_srt(transcript))
        return {"available": True, **track, "path": str(target), "subtitles_path": str(subtitles),
                "raw_path": str(files[0]), "provenance": transcript["provenance"], "source": _curated_info(canonical, info)}
    except (PipelineError, ValueError, OSError) as exc:
        return {"available": False, "reason": f"Public caption retrieval unavailable: {exc}"}
