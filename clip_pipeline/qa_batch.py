"""Sequential local verification and rendering of an explicitly reviewed batch."""
from __future__ import annotations

import copy
import json
import math
import re
from pathlib import Path

from .alignment import align_refined_range
from .cache import ArtifactCache, atomic_json, cache_key
from .library import LibraryStore
from .pipeline import PipelineError, probe, sha256_file
from .qa_caption_alignment import align_caption_text
from .qa_workflow import _load_transcript, _speech, run_qa_pipeline

CONTRACTIONS = {"cannot": "can not", "can't": "can not", "won't": "will not", "don't": "do not",
    "doesn't": "does not", "didn't": "did not", "isn't": "is not", "aren't": "are not",
    "wasn't": "was not", "weren't": "were not", "haven't": "have not", "hasn't": "has not",
    "hadn't": "had not", "wouldn't": "would not", "couldn't": "could not", "shouldn't": "should not",
    "it's": "it is", "that's": "that is", "there's": "there is", "here's": "here is",
    "what's": "what is", "we're": "we are", "they're": "they are", "you're": "you are",
    "i'm": "i am", "we've": "we have", "they've": "they have", "you've": "you have",
    "i've": "i have", "we'll": "we will", "they'll": "they will", "you'll": "you will"}


def _tokens(text):
    parts = re.findall(r"[^\W_]+(?:['’][^\W_]+)*", str(text).casefold().replace("’", "'"))
    return [token for part in parts for token in CONTRACTIONS.get(part, part).split()]


def _words(transcript):
    return sorted([dict(word) for segment in transcript.get("segments", []) for word in segment.get("words", [])],
                  key=lambda word: (word["start"], word["end"]))


def _canonical_anchor(quote, words, original, side, max_shift=8, allow_short=False):
    target = _tokens(quote)
    tokens = [{"token": token, "index": i, "start": word["start"], "end": word["end"]}
              for i, word in enumerate(words) for token in _tokens(word["word"])]
    for size in range(min(8, len(target)), 1, -1):
        anchor = target[:size] if side == "start" else target[-size:]
        matches = []
        for index in range(len(tokens) - size + 1):
            group = tokens[index:index + size]
            boundary = group[0] if side == "start" else group[-1]
            if [item["token"] for item in group] == anchor and abs(boundary[side] - original) <= max_shift:
                matches.append((abs(boundary[side] - original), boundary[side], boundary["index"]))
        if matches:
            _, value, index = min(matches)
            return {"value": value, "word_index": index, "tokens": anchor,
                    "method": "canonical_contraction_tokens_on_source_words"}
    if side == "start" and (len(target) == 1 or allow_short) and target:
        matches = [item for item in tokens if item["token"] == target[0] and abs(item["start"] - original) <= 1]
        if len(matches) == 1:
            match = matches[0]
            return {"value": match["start"], "word_index": match["index"], "tokens": [target[0]],
                    "method": "unique_short_opening_within_one_second"}
    return None


def _boundaries(candidate, recognized, max_seconds):
    opening = candidate.get("asr_opening_quote") or candidate["opening_quote"]
    closing = candidate.get("asr_closing_quote") or candidate["closing_quote"]
    proposal = {**candidate, "proposal_text": opening + " " + closing}
    aligned = align_refined_range(proposal, recognized, .01, max_seconds, max_shift=8)
    evidence = aligned["boundary_adjustment"]
    words = _words(recognized)
    left = evidence["start_anchor"] or _canonical_anchor(opening, words, candidate["start"], "start", allow_short=candidate.get("allow_short_opening", False))
    right = evidence["end_anchor"] or _canonical_anchor(closing, words, candidate["end"], "end")
    if not left or not right:
        return None, {"reason": "Opening or closing source-word anchor was not found", "start_anchor": left, "end_anchor": right}
    a, b = left["value"], right["value"]
    if candidate.get("preserve_exact_range"):
        a, b = candidate["start"], candidate["end"]
    duration = recognized["duration"]
    if not 0 <= a < b <= duration or b - a > max_seconds:
        return None, {"reason": "Anchored interval is outside source/duration bounds", "start_anchor": left, "end_anchor": right}
    unpadded = {"start": a, "end": b}
    if not candidate.get("preserve_exact_range") and candidate.get("pad_silence", True):
        previous = max((w["end"] for w in words if w["start"] < a), default=0)
        following = min((w["start"] for w in words if w["end"] > b), default=duration)
        # A source-word gap is only a timing estimate; never extend into a word.
        a = max(previous, a - .1, 0) if previous <= a else a
        b = min(following, b + .15, duration) if following >= b else b
        if b - a > max_seconds:
            a, b = unpadded["start"], unpadded["end"]
    return (a, b), {"start_anchor": left, "end_anchor": right, "unpadded_range": unpadded,
        "asr_anchor_quotes": {"opening": opening, "closing": closing},
        "final_range": {"start": a, "end": b}, "padding_basis": "adjacent source-word gaps; not measured silence",
        "preserve_exact_range": bool(candidate.get("preserve_exact_range")), "max_shift_seconds": 8}


def _caption_slice(aligned, candidate, bounds):
    words = _words(aligned)
    left = _canonical_anchor(candidate["opening_quote"], words, candidate["start"], "start", allow_short=candidate.get("allow_short_opening", False))
    right = _canonical_anchor(candidate["closing_quote"], words, candidate["end"], "end")
    if not left or not right or left["word_index"] > right["word_index"]:
        raise PipelineError("Caption text anchors could not delimit retained speech")
    words = words[left["word_index"]:right["word_index"] + 1]
    a, b = bounds
    for word in words:
        word["start"] = max(a, min(b, word["start"]))
        word["end"] = max(word["start"], min(b, word["end"]))
    result = copy.deepcopy(aligned)
    result["segments"] = [{"id": 0, "start": words[0]["start"], "end": words[-1]["end"],
                           "text": " ".join(w["word"].strip() for w in words), "words": words}]
    return result


def _read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PipelineError(f"Cannot read batch input {path}: {exc}") from exc


def _path(value, base):
    path = Path(value).expanduser()
    return path.resolve() if path.is_absolute() else (base / path).resolve()


def _complete(result):
    try:
        return result.get("status") == "rendered" and all(Path(result[key]).is_file() and sha256_file(result[key]) == result[sha]
            for key, sha in (("video_path", "video_sha256"), ("recipe_path", "recipe_sha256")))
    except (OSError, KeyError):
        return False


def render_reviewed_batch(manifest_path, output_dir, *, library_db="data/reel-library.sqlite3", resume=False, progress=None):
    manifest_path = Path(manifest_path).expanduser().resolve()
    manifest = _read(manifest_path)
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1 or not isinstance(manifest.get("sources"), dict) or not isinstance(manifest.get("clips"), list):
        raise PipelineError("Batch manifest requires schema_version1, sources object and clips array")
    candidates, sources = manifest["clips"], manifest["sources"]
    ids = [c.get("id") for c in candidates if isinstance(c, dict)]
    if len(ids) != len(candidates) or len(set(ids)) != len(ids) or any(not isinstance(i, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,119}", i) for i in ids):
        raise PipelineError("Batch clips require unique safe IDs")
    root = Path(output_dir).expanduser().resolve()
    report_path = root / "batch.json"
    if root.exists():
        if not resume or not report_path.is_file():
            raise PipelineError("Batch output exists; resume a saved batch or choose a new directory")
        report = _read(report_path)
    else:
        root.mkdir(parents=True)
        report = {"schema_version": 1, "status": "running", "manifest_path": str(manifest_path), "clips": []}
    cache = ArtifactCache(manifest.get("cache_dir") or Path.cwd() / ".cache" / "clip_pipeline")
    loaded, previous = {}, {item["id"]: item for item in report["clips"]}
    if not set(previous).issubset(ids):
        raise PipelineError("Resumed manifests may append clips; do not remove recorded jobs")
    report["manifest_sha256"] = sha256_file(manifest_path)
    report.update(status="running", manifest_path=str(manifest_path))
    def save():
        report["clips"] = list(previous.values())
        report["counts"] = {state: sum(c["status"] == state for c in report["clips"]) for state in ("rendered", "held", "failed")}
        atomic_json(report_path, report)
    save()
    for index, candidate in enumerate(candidates, 1):
        identity = candidate["id"]
        source_id = candidate.get("video_id") or candidate.get("source_video_id")
        source = sources.get(source_id)
        fingerprint = cache_key({"candidate": candidate, "source": source})
        old = previous.get(identity, {})
        if _complete(old):
            if old.get("job_fingerprint") != fingerprint:
                raise PipelineError(f"Completed batch job changed: {identity}; use a new output directory")
            if progress:
                progress("batch", f"Skipping verified render {index}/{len(candidates)}: {identity}")
            continue
        result = {"id": identity, "video_id": source_id, "question": candidate.get("question"),
                  "job_fingerprint": fingerprint, "attempt": old.get("attempt", 0) + 1, "status": "processing"}
        previous[identity] = result
        save()
        try:
            if candidate.get("editorial_status") in {"hold", "held", "rejected", "skip", "blocked"}:
                result.update(status="held", reason="Candidate is held by the reviewed manifest")
                continue
            if not isinstance(source, dict):
                raise PipelineError("Candidate names an unknown source")
            if source_id not in loaded:
                video = _path(source["video_path"], manifest_path.parent)
                transcript_path = _path(source["transcript_path"], manifest_path.parent)
                profile_path = _path(source["profile_path"], manifest_path.parent)
                loaded[source_id] = {"path": str(video), "sha256": sha256_file(video), "media": probe(video),
                    "transcript": _load_transcript(transcript_path), "profile": _read(profile_path)}
            data = loaded[source_id]
            a, b = candidate.get("start"), candidate.get("end")
            maximum = manifest.get("max_seconds", 75)
            if any(type(v) not in (int, float) or not math.isfinite(v) for v in (a, b, maximum)) or not 0 <= a < b <= data["media"]["duration"] or b - a > maximum:
                raise PipelineError("Candidate source interval is outside source/duration bounds")
            if any(not isinstance(candidate.get(k), str) or not candidate[k].strip() for k in ("question", "opening_quote", "closing_quote")):
                raise PipelineError("Reviewed candidates require question and verbatim opening/closing anchors")
            profile = copy.deepcopy(data["profile"])
            profile.update(candidate.get("profile_overrides") or {})
            for field in ("speaker_name", "crop"):
                if candidate.get(field) is not None:
                    profile[field] = candidate[field]
            if candidate.get("speaker"):
                profile["speaker_name"] = candidate["speaker"]
            profile["reviewed_candidate"] = candidate
            if source.get("metadata"):
                profile["source_metadata"] = source["metadata"]
            left, right = max(0, a - 8), min(data["media"]["duration"], b + 8)
            if progress:
                progress("batch", f"Verifying {index}/{len(candidates)}: {identity} ({left:.2f}–{right:.2f})")
            def speech_progress(update):
                if progress:
                    progress("batch_asr", f"{identity}: {update.get('source_seconds', 0):.1f} source seconds recognized")
            recognized, recognition = _speech(data, cache, duration=data["media"]["duration"],
                language=profile.get("language"), start=left, end=right, model="medium", progress=speech_progress)
            bounds, evidence = _boundaries(candidate, recognized, maximum)
            result["boundary_verification"] = evidence
            if not bounds:
                result.update(status="held", reason=evidence["reason"])
                continue
            profile["batch_boundary_verification"] = evidence
            profile["batch_manifest"] = str(manifest_path)
            source_text = data["transcript"]
            use_captions = source_text.get("provenance", {}).get("provider") == "youtube" or source_text.get("model") == "youtube-captions" or source_text.get("human_verified") or source.get("human_verified_transcript")
            if use_captions:
                try:
                    retained = _caption_slice(align_caption_text(source_text, recognized, start=left, end=right), candidate, bounds)
                except PipelineError as exc:
                    result.update(status="held", reason=str(exc))
                    continue
            else:
                retained = recognized
            aligned_path = root / "aligned" / f"{identity}-{result['attempt']:02d}.json"
            atomic_json(aligned_path, retained)
            attempt = root / "renders" / identity
            suffix = 1
            while attempt.exists():
                suffix += 1
                attempt = root / "renders" / f"{identity}-{suffix:02d}"
            attempt.parent.mkdir(parents=True, exist_ok=True)
            run = run_qa_pipeline(source["url"], attempt, profile=profile, source_file=data["path"],
                transcript_path=str(aligned_path), start=bounds[0], end=bounds[1], question=candidate["question"],
                highlight_phrase=candidate.get("highlight_phrase"), refine=False, max_clips=1,
                library_db=library_db, progress=progress)
            clip = run["clips"][0]
            recipe_path = Path(clip["recipe_path"])
            recipe = _read(recipe_path)
            recipe.update(reviewed_candidate=candidate, batch_boundary_verification=evidence,
                          batch_manifest=str(manifest_path), endpoint_verified_against_audio=False)
            atomic_json(recipe_path, recipe)
            library = run.get("library")
            library_error = run.get("library_sync_error")
            if library_db is not None:
                try:
                    # Public rendering registers first; refresh the final local
                    # recipe after attaching the batch's editorial evidence.
                    registration = LibraryStore(library_db).import_recipe(recipe_path)
                    library = {**(library or {}), "final_recipe": registration}
                except (OSError, ValueError) as exc:
                    library_error = str(exc)
            result.update(status="rendered", start=bounds[0], end=bounds[1], video_path=str(clip["video_path"]),
                recipe_path=str(recipe_path), video_sha256=sha256_file(clip["video_path"]), recipe_sha256=sha256_file(recipe_path),
                aligned_transcript_path=str(aligned_path), source_sha256=data["sha256"],
                subtitle_origin="source_caption_text/local_asr_timing" if use_captions else "selected_neighborhood_medium_asr",
                library=library, library_sync_error=library_error, needs_visual_review=True)
        except KeyboardInterrupt:
            result.update(status="held", reason="Interrupted before completion; resume to retry")
            report["status"] = "interrupted"
            raise
        except Exception as exc:
            result.update(status="failed", error=str(exc))
        finally:
            save()
    report["status"] = "completed" if not report["counts"]["failed"] and not report["counts"]["held"] else "partial"
    save()
    return report
