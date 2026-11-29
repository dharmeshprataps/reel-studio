"""Focused captions-first Q&A discovery, exact cuts, and render-only revisions."""
from __future__ import annotations

import copy
import json
import math
import os
import time
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path

from .alignment import align_refined_range
from .cache import ArtifactCache, atomic_json, cache_key
from .optimized import audio_cache_identity, resolve_profile, transcription_cache_identity
from .pipeline import PipelineError, RIGHTS, _run, ffmpeg_executable, probe, sha256_file
from .qa_caption_alignment import align_caption_text
from .qa_reel import (TEMPLATE_VERSION, DEFAULT_QUESTION_LAYOUT, LEGACY_QUESTION_LAYOUT,
                      _canonical_question, _question_layout_version, _crop_pixels, render_qa_reel)
from .transcription import refine_audio_range, transcribe_audio, transcript_srt, validate_transcript
from .youtube import download_youtube, download_youtube_audio, inspect_youtube, normalize_youtube_url
from .youtube_captions import fetch_youtube_captions


def select_qa_moments(*args, **kwargs):
    from .qa_selection import select_qa_moments as select
    return select(*args, **kwargs)


def _number(value, label, *, positive=False):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or (positive and value == 0):
        raise PipelineError(f"{label} must be a finite {'positive' if positive else 'nonnegative'} number")
    return float(value)


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise PipelineError(f"{label} must be nonempty text")
    return value.strip()


def _profile(value):
    if not isinstance(value, dict) or type(value.get("schema_version")) is not int or value.get("schema_version") != 1:
        raise PipelineError("Q&A profile requires schema_version 1")
    result = copy.deepcopy(value)
    if result.get("template_version", TEMPLATE_VERSION) != TEMPLATE_VERSION:
        raise PipelineError("Q&A profile must use the approved qa-v2-reference template")
    result["question_layout"] = _question_layout_version(result.get("question_layout", DEFAULT_QUESTION_LAYOUT))
    result["speaker_name"] = _text(result.get("speaker_name"), "profile speaker_name")
    for field in ("publication_date", "interview_date"):
        if result.get(field):
            try:
                date.fromisoformat(result[field])
            except (TypeError, ValueError) as exc:
                raise PipelineError(f"profile {field} must be an ISO date") from exc
    rights = result.get("rights")
    if not isinstance(rights, dict) or rights.get("status") not in RIGHTS:
        raise PipelineError("profile rights requires a supported status")
    rights["evidence"] = _text(rights.get("evidence"), "profile rights evidence")
    _crop_pixels(result.get("crop"), 10000, 10000)
    return result


def _load_transcript(path, duration=None):
    path = Path(path).expanduser().resolve()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PipelineError(f"Cannot read transcript: {path}") from exc
    # Validation intentionally normalizes only recognized fields. Retain explicit
    # provider/timing provenance around it, including segment-only caption cues.
    normalized = validate_transcript(raw, duration=duration)
    return {**raw, **normalized}


def _record(path, **extra):
    path = Path(path).resolve()
    return {"path": str(path), "sha256": sha256_file(path), **extra}


def _save_transcript(directory, transcript):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    atomic_json(directory / "transcript.json", transcript)
    (directory / "transcript.srt").write_text(transcript_srt(transcript), encoding="utf-8")
    return _record(directory / "transcript.json", subtitles_path=str(directory / "transcript.srt"))


def _new_run(output_dir, **details):
    root = Path(output_dir).expanduser().resolve()
    try:
        root.mkdir(parents=True, exist_ok=False)
    except FileExistsError as exc:
        raise PipelineError("Output directory exists; choose a fresh directory") from exc
    report = {"schema_version": 1, "template_version": TEMPLATE_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(), "status": "running",
        "publication_status": "not_published", "needs_visual_review": True,
        "timings": {}, "clips": [], **details}
    atomic_json(root / "run.json", report)
    return root, report


def _sync_library(root, report, library_db, progress=None):
    if library_db is None:
        return
    try:
        from .library import LibraryStore
        report["library"] = LibraryStore(library_db).import_run(root)
    except Exception as exc:
        report["library_sync_error"] = str(exc)
        if progress:
            progress("library", f"Tracking update failed; retry library import for {root}: {exc}")
    atomic_json(root / "run.json", report)


@contextmanager
def _stage(root, report, name, progress=None):
    started = time.perf_counter()
    if progress:
        progress(name, name.replace("_", " ").capitalize())
    try:
        yield
    finally:
        report["timings"][name] = round(time.perf_counter() - started, 3)
        atomic_json(root / "run.json", report)


def _credit(profile, source):
    parts = [profile.get("publisher") or source.get("uploader"), profile.get("show")]
    stamp = profile.get("interview_date") or profile.get("publication_date") or source.get("upload_date")
    if stamp:
        try:
            parsed = date.fromisoformat(stamp) if "-" in stamp else datetime.strptime(stamp, "%Y%m%d").date()
            label = "Interview" if profile.get("interview_date") else "Published"
            parts.append(f"{label} {parsed.day} {parsed.strftime('%b %Y')}")
        except (TypeError, ValueError):
            pass
    return " · ".join(str(part) for part in parts if part) or "YouTube · " + source["video_id"]


def _video(url, source_file, cache):
    provided_hash = sha256_file(source_file) if source_file else None
    key = cache_key({"recipe": "video-v1", "url": url, "max_height": 1080, "provided_file_hash": provided_hash})
    video = cache.get("video", key)
    if video is None:
        video = {"path": str(Path(source_file).resolve())} if source_file else download_youtube(
            url, cache.allocate("video", key), max_duration=7200, max_height=1080)
        video.update(sha256=sha256_file(video["path"]), media=probe(video["path"]))
        cache.put("video", key, video, [video["path"]])
    if not video["media"]["has_audio"]:
        raise PipelineError("Q&A source needs original audio")
    return video


def _audio(url, source_file, cache):
    if source_file:
        return {"path": str(Path(source_file).resolve()), "sha256": sha256_file(source_file)}
    key = audio_cache_identity(url)
    audio = cache.get("audio", key)
    if audio is None:
        audio = download_youtube_audio(url, cache.allocate("audio", key), max_duration=7200)
        audio["sha256"] = sha256_file(audio["path"])
        cache.put("audio", key, audio, [audio["path"]])
    return audio


def _cached_source(url, cache):
    key = cache_key({"recipe": "video-v1", "url": url, "max_height": 1080, "provided_file_hash": None})
    return cache.get("video", key) or cache.get("audio", audio_cache_identity(url)) or {}


def _caption_track(url, language, cache):
    from . import youtube_captions as implementation
    key = cache_key({"recipe": "youtube-json3-v1", "url": url, "language": language,
                     "implementation": sha256_file(implementation.__file__)})
    caption = cache.get("youtube_captions", key)
    if caption is None:
        caption = fetch_youtube_captions(url, cache.allocate("youtube_captions", key), language=language)
        if caption["available"]:
            caption = {**caption, **_record(caption["path"]), "origin": "youtube_captions"}
            files = [caption["path"], caption["subtitles_path"]]
            if caption.get("raw_path"):
                files.append(caption["raw_path"])
            cache.put("youtube_captions", key, caption, files)
    return {"available": True, **caption} if caption.get("path") else caption


def _speech(audio, cache, *, duration, language, start=None, end=None, model="small", progress=None):
    os.environ.setdefault("HF_HOME", str(Path.cwd() / ".cache" / "huggingface"))
    device, compute = resolve_profile("auto", "auto")
    decode = {"beam_size": 1, "temperature": 0.0, "condition_on_previous_text": False,
              "multilingual": language is None}
    if start is None:
        key = transcription_cache_identity(audio["sha256"], model, language, device, compute,
            decode_profile={**decode, "source_start": 0.0})
        stage = "transcription"
    else:
        key = cache_key({"recipe": "qa-neighborhood-asr-v1", "audio_hash": audio["sha256"],
            "start": start, "end": end, "model": model, "language": language,
            "device": device, "compute_type": compute, "decode_profile": decode})
        stage = "qa_neighborhood"
    record = cache.get(stage, key)
    if record:
        return _load_transcript(record["path"], duration), record
    directory = cache.allocate(stage, key)
    if start is None:
        transcript = transcribe_audio(audio["path"], directory, model=model, language=language, device=device,
            compute_type=compute, source_duration=duration, progress=progress, **decode)
    else:
        transcript = refine_audio_range(audio["path"], directory, start=start, end=end,
            source_duration=duration, model=model, language=language, device=device,
            compute_type=compute, progress=progress, **decode)
    record = _record(directory / "transcript.json", origin="local_asr", model=model)
    cache.put(stage, key, record, [record["path"]])
    return transcript, record


def _qa_check(video_path, directory):
    """Decode every frame, then save actual sample frames for human inspection."""
    media = probe(video_path)
    if (media["width"], media["height"], media["video_codec"]) != (1080, 1920, "h264"):
        raise PipelineError("Q&A output must be a 1080 × 1920 H.264 MP4")
    if not media["has_audio"] or media["audio_codecs"] != ["aac"]:
        raise PipelineError("Q&A output requires AAC audio")
    ffmpeg = ffmpeg_executable()
    _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-xerror",
        "-protocol_whitelist", "file,pipe", "-i", str(video_path), "-map", "0:v:0",
        "-map", "0:a:0", "-f", "null", "-"], timeout=600)
    frames = []
    for index, stamp in enumerate((min(.15, media["duration"] / 4), media["duration"] / 2,
                                    max(0, media["duration"] - .15)), 1):
        target = Path(directory) / f"qa-frame-{index}.jpg"
        _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-n", "-ss", str(stamp),
            "-protocol_whitelist", "file,pipe", "-i", str(video_path), "-frames:v", "1", "-q:v", "2", str(target)])
        frames.append({"time": stamp, "path": str(target)})
    from PIL import Image
    sheet = Image.new("RGB", (810, 480))
    for index, frame in enumerate(frames):
        with Image.open(frame["path"]) as original:
            sheet.paste(original.resize((270, 480)), (index * 270, 0))
    contact = Path(directory) / "qa-contact-sheet.jpg"
    sheet.save(contact, quality=92)
    result = {"full_decode_passed": True, "media": media, "sample_frames": frames,
        "contact_sheet_path": str(contact), "needs_visual_review": True,
        "audio_listened_by_human": False, "visual_inspected_by_human": False}
    atomic_json(Path(directory) / "qa.json", result)
    return result


def _render_one(video, transcript, directory, recipe):
    transcript_record = _save_transcript(directory.parent / (directory.name + "-transcript"), transcript)
    recipe = {**recipe, "schema_version": 1, "template_version": TEMPLATE_VERSION,
        "question_layout": _question_layout_version(recipe.get("question_layout", DEFAULT_QUESTION_LAYOUT)),
        "video_path": video["path"], "source_sha256": video.get("sha256") or sha256_file(video["path"]),
        "transcript_path": transcript_record["path"], "transcript_sha256": transcript_record["sha256"],
        "publication_status": "not_published"}
    manifest = render_qa_reel(video["path"], transcript, directory, start=recipe["start"], end=recipe["end"],
        question=recipe["question"], credit=recipe["credit"], crop=recipe.get("crop"),
        speaker_name=recipe.get("speaker_name"), highlight_phrase=recipe.get("highlight_phrase"),
        subtitle_corrections=recipe.get("subtitle_corrections"), question_layout=recipe["question_layout"],
        crop_schedule=recipe.get("crop_schedule", recipe.get("profile", {}).get("crop_schedule")))
    checks = _qa_check(manifest["video_path"], directory)
    recipe.pop("question_layout_resolved", None)
    if manifest.get("text_layout", {}).get("question"):
        recipe["question_layout_resolved"] = manifest["text_layout"]["question"]
    recipe.update(output_video_path=manifest["video_path"], output_sha256=manifest["video_sha256"], machine_checks=checks)
    atomic_json(directory / "recipe.json", recipe)
    return {"id": directory.name, "video_path": manifest["video_path"], "recipe_path": str(directory / "recipe.json"),
            "start": recipe["start"], "end": recipe["end"], "question": recipe["question"],
            "machine_checks": checks, "needs_visual_review": True}


def run_qa_pipeline(url, output_dir, *, profile, source_file=None, transcript_path=None, start=None, end=None,
                    question=None, highlight_phrase=None, max_clips=1, max_seconds=60, model="qwen3:8b",
                    ollama_url="http://127.0.0.1:11434", language=None, cache_dir=None, refine=True, progress=None,
                    discover_only=False, library_db=None, crop_schedule=None, question_layout=None):
    canonical = normalize_youtube_url(url)
    profile = _profile(profile)
    if question_layout is not None:
        profile["question_layout"] = _question_layout_version(question_layout)
    if crop_schedule is not None:
        profile["crop_schedule"] = copy.deepcopy(crop_schedule)
    language = language or profile.get("language")
    if type(max_clips) is not int or not 1 <= max_clips <= 20:
        raise PipelineError("max_clips must be from 1 to 20")
    _number(max_seconds, "max_seconds", positive=True)
    exact = any(value is not None for value in (start, end, question))
    if exact:
        if any(value is None for value in (start, end, question)):
            raise PipelineError("Exact mode requires start, end and question together")
        start, end = _number(start, "start"), _number(end, "end")
        question = _text(question, "question")
        if end <= start:
            raise PipelineError("Require start < end")
        if highlight_phrase is not None:
            highlight_phrase = _canonical_question(highlight_phrase)
        if highlight_phrase is not None and (not highlight_phrase or highlight_phrase not in _canonical_question(question)):
            raise PipelineError("highlight_phrase must occur in question")
        if discover_only:
            raise PipelineError("--discover-only is for discovery, not an exact cut")
    elif highlight_phrase is not None:
        raise PipelineError("A supplied highlight_phrase requires an exact question")
    for value, label in ((source_file, "source file"), (transcript_path, "transcript")):
        if value and not Path(value).expanduser().is_file():
            raise PipelineError(f"Missing {label}: {value}")
    cache = ArtifactCache(cache_dir or Path.cwd() / ".cache" / "clip_pipeline")
    root, report = _new_run(output_dir, mode="exact" if exact else "discovery", profile=profile,
        source_url=canonical, transcript_origin=None, caption_fallback_reason=None, discover_only=bool(discover_only),
        question_layout=profile["question_layout"])
    def speech_progress(update):
        report["last_progress"] = {"stage": "transcript", **update}
        atomic_json(root / "run.json", report)
        if progress:
            progress("transcript", f"Recognized {update['source_seconds']:.0f}/{update['source_duration']:.0f} source seconds")
    try:
        with _stage(root, report, "transcript", progress):
            transcript, video, audio, source = None, None, None, None
            if transcript_path:
                transcript = _load_transcript(transcript_path)
                report["transcript_origin"] = "provided_transcript"
            else:
                captions = _caption_track(canonical, language, cache)
                source = captions.get("source")
                if captions["available"]:
                    try:
                        transcript = _load_transcript(captions["path"])
                        report["transcript_origin"] = "youtube_captions"
                        report["caption_provenance"] = transcript.get("provenance", captions.get("provenance"))
                    except PipelineError as exc:
                        report["caption_fallback_reason"] = f"Cached/public captions unusable: {exc}"
                else:
                    report["caption_fallback_reason"] = captions["reason"]
            if source_file:
                media = probe(source_file)
                known = source or profile.get("source_metadata") or _cached_source(canonical, cache)
                source = {**known, "canonical_url": canonical, "video_id": canonical.rsplit("=", 1)[1],
                    "duration": media["duration"], "title": profile.get("source_title") or known.get("title") or Path(source_file).stem,
                    "uploader": profile.get("publisher") or known.get("uploader"),
                    "upload_date": profile.get("publication_date") or known.get("upload_date")}
            elif not source:
                source = copy.deepcopy(profile.get("source_metadata")) or _cached_source(canonical, cache) or inspect_youtube(canonical)
                if source.get("video_id") not in (None, canonical.rsplit("=", 1)[1]):
                    raise PipelineError("Episode metadata belongs to a different YouTube video")
                if "duration" not in source and source.get("media"):
                    source = {**source, "duration": source["media"]["duration"]}
            duration = _number(source["duration"], "source duration", positive=True)
            if exact and end > duration + .01:
                raise PipelineError("Selected answer ends after the source")
            if transcript is None:
                if exact:
                    video = _video(canonical, source_file, cache)
                    local_audio = {"path": video["path"], "sha256": video["sha256"]}
                    transcript, _ = _speech(local_audio, cache, duration=duration, language=language,
                        start=max(0, start - 8), end=min(duration, end + 8), progress=speech_progress)
                    report["transcript_origin"] = "local_asr_neighborhood"
                else:
                    audio = _audio(canonical, source_file, cache)
                    transcript, _ = _speech(audio, cache, duration=duration, language=language, progress=speech_progress)
                    report["transcript_origin"] = "local_asr"
            validate_transcript(transcript, duration=duration)
            _save_transcript(root / "transcription", transcript)
            atomic_json(root / "source.json", source)
            report["source"] = source
            report["credit_date_status"] = ("interview_date" if profile.get("interview_date") else "publication_date"
                if profile.get("publication_date") or source.get("upload_date") else "unknown_needs_review")
        with _stage(root, report, "selection", progress):
            if exact:
                selected = [{"id": "qa-001", "start": start, "end": end, "question": question,
                    "highlight_phrase": highlight_phrase, "answer_speaker": profile["speaker_name"],
                    "qualifications": [], "needs_boundary_check": True,
                    "boundary_check": {"method": "user_supplied_exact_range", "range_changed": False}}]
                shortlist = {"candidates": selected, "selected": selected, "metrics": {"request_count": 0}}
            else:
                def selection_progress(update):
                    if progress:
                        number, count = update.get("window_index"), update.get("window_count")
                        if update.get("event") == "qa_window_completed":
                            progress("selection", f"Q&A window {number}/{count}: {update.get('accepted_count', 0)} accepted; cached={update.get('cache_hit', False)}")
                        else:
                            progress("selection", f"Reading Q&A window {number}/{count}")
                shortlist = select_qa_moments(transcript, speaker_name=profile["speaker_name"],
                    source_title=source.get("title"), model=model, base_url=ollama_url, max_clips=max_clips,
                    max_seconds=max_seconds, checkpoint_dir=cache.root / "qa-selection", progress=selection_progress)
                selected = copy.deepcopy(shortlist.get("selected", []))[:max_clips]
                if not selected:
                    raise PipelineError("No complete question-and-answer moment met the editorial rules")
            atomic_json(root / "shortlist.json", shortlist)
        if discover_only:
            report.update(status="discovered", review_status="needs_editorial_review",
                          candidate_count=len(shortlist.get("candidates", [])))
            return report
        with _stage(root, report, "render", progress):
            video = video or _video(canonical, source_file, cache)
            if abs(video["media"]["duration"] - duration) > 2:
                raise PipelineError("Audio/transcript and video timelines differ by more than two seconds")
            for index, moment in enumerate(selected, 1):
                a, b = _number(moment["start"], "answer start"), _number(moment["end"], "answer end")
                if not a < b <= video["media"]["duration"] + .01:
                    raise PipelineError("Selected Q&A range lies outside the source")
                if not exact and b - a > max_seconds + .01:
                    raise PipelineError("Selected Q&A exceeds max_seconds")
                retained = transcript
                if refine and not exact:
                    audio = audio or _audio(canonical, source_file, cache)
                    refine_language = language or transcript.get("language")
                    if refine_language in {"mixed", "unknown"}:
                        refine_language = None
                    left, right = max(0, a - 8), min(duration, b + 8)
                    retained, _ = _speech(audio, cache, duration=duration, language=refine_language,
                        start=left, end=right, model="medium", progress=speech_progress)
                    if report["transcript_origin"] == "youtube_captions" or transcript.get("provenance", {}).get("provider") == "youtube":
                        # Captions remain the text source. Recognition improves local
                        # timing; it must not overwrite correct caption wording.
                        retained = align_caption_text(transcript, retained, start=left, end=right)
                        moment["needs_caption_review"] = retained["needs_caption_review"]
                    uncertain = "estimated" in moment.get("timing_basis", "") or "mixed" in moment.get("timing_basis", "")
                    anchored = align_refined_range(moment, retained, .01, max_seconds, max_shift=8 if uncertain else 2)
                    moment.update(anchored)
                    evidence = anchored["boundary_adjustment"]
                    moment["needs_boundary_check"] = not (evidence["start_anchor"] and evidence["end_anchor"])
                moment["endpoint_verified_against_audio"] = False
                recipe = {**moment, "profile": profile, "source_url": canonical, "source": source,
                    "speaker_name": profile["speaker_name"], "credit": _credit(profile, source),
                    "question_layout": profile["question_layout"],
                    "crop": profile.get("crop"), "crop_schedule": profile.get("crop_schedule"), "rights": profile["rights"],
                    "publisher": profile.get("publisher") or source.get("uploader"), "show": profile.get("show"),
                    "publication_date": profile.get("publication_date") or source.get("upload_date"),
                    "interview_date": profile.get("interview_date"), "transcript_origin": report["transcript_origin"],
                    "credit_date_status": report["credit_date_status"],
                    "subtitle_origin": "youtube_captions_with_local_timing" if retained.get("provenance", {}).get("content_origin") == "source_captions" else
                        ("selected_neighborhood_asr" if refine and not exact else report["transcript_origin"]),
                    "timing_provenance": retained.get("provenance") or retained.get("decoding_profile"),
                    "speaker_role_basis": "profile and transcript context; no acoustic speaker identification"}
                result = _render_one(video, retained, root / "clips" / f"qa-{index:03d}", recipe)
                report["clips"].append(result)
        report.update(status="completed", review_status="needs_visual_review")
    except KeyboardInterrupt:
        report.update(status="interrupted", error="Run interrupted; completed cached stages remain available")
        raise
    except Exception as exc:
        report.update(status="failed", error=str(exc))
        raise
    finally:
        report["cache"] = {"hits": cache.hits, "misses": cache.misses, "invalid": cache.invalid}
        atomic_json(root / "run.json", report)
        _sync_library(root, report, library_db, progress)
    return report


def revise_qa_reel(recipe_path, output_dir, *, question=None, highlight_phrase=None, crop=None,
                   speaker_name=None, credit=None, transcript_path=None, start=None, end=None, progress=None,
                   library_db=None, crop_schedule=None, question_layout=None):
    recipe_path = Path(recipe_path).expanduser().resolve()
    try:
        recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PipelineError("Cannot read Q&A recipe") from exc
    if not isinstance(recipe, dict):
        raise PipelineError("Q&A recipe must be an object")
    if recipe.get("template_version") != TEMPLATE_VERSION:
        raise PipelineError("Revision requires the approved qa-v2-reference template")
    # Resolve missing legacy fields before entering a render path whose default is new.
    recipe["question_layout"] = _question_layout_version(question_layout if question_layout is not None
        else recipe.get("question_layout", LEGACY_QUESTION_LAYOUT))
    for key, value in {"question": question, "highlight_phrase": highlight_phrase, "crop": crop, "crop_schedule": crop_schedule,
        "speaker_name": speaker_name, "credit": credit, "start": start, "end": end}.items():
        if value is not None:
            recipe[key] = value
    if crop_schedule is not None:
        recipe["profile"] = {**recipe.get("profile", {}), "crop_schedule": copy.deepcopy(crop_schedule)}
    if question is not None and highlight_phrase is None and recipe.get("highlight_phrase") and recipe["highlight_phrase"] not in _canonical_question(question):
        recipe["highlight_phrase"] = None
    if recipe.get("highlight_phrase") == "":
        recipe["highlight_phrase"] = None
    recipe["start"], recipe["end"] = _number(recipe["start"], "start"), _number(recipe["end"], "end")
    if recipe["end"] <= recipe["start"]:
        raise PipelineError("Require start < end")
    _text(recipe.get("question"), "question")
    if recipe.get("highlight_phrase"):
        recipe["highlight_phrase"] = _canonical_question(recipe["highlight_phrase"])
    if recipe.get("highlight_phrase") and recipe["highlight_phrase"] not in _canonical_question(recipe["question"]):
        raise PipelineError("highlight_phrase must occur in the revised question")
    _crop_pixels(recipe.get("crop"), 10000, 10000)
    def local_path(value):
        if not isinstance(value, (str, Path)) or not str(value).strip():
            raise PipelineError("Recipe must name saved local source and transcript files")
        path = Path(value).expanduser()
        return path.resolve() if path.is_absolute() else (recipe_path.parent / path).resolve()
    source = local_path(recipe.get("video_path") or recipe.get("source_path"))
    if not source.is_file():
        raise PipelineError("Revision requires the saved local source video")
    transcript = _load_transcript(local_path(transcript_path or recipe.get("transcript_path") or recipe.get("selected_transcript_path")))
    video = {"path": str(source), "sha256": sha256_file(source), "media": probe(source)}
    if recipe["end"] > video["media"]["duration"] + .01:
        raise PipelineError("Revised answer ends after the source")
    root, report = _new_run(output_dir, mode="revision", revision_of=str(recipe_path),
        source_url=recipe.get("source_url") or recipe.get("source", {}).get("canonical_url"),
        question_layout=recipe["question_layout"])
    try:
        with _stage(root, report, "render", progress):
            recipe["revision_of"] = str(recipe_path)
            recipe.pop("machine_checks", None)
            report["clips"].append(_render_one(video, transcript, root / "clips" / "qa-001", recipe))
            _save_transcript(root / "transcription", transcript)
            atomic_json(root / "source.json", recipe.get("source") or {"path": str(source), "canonical_url": recipe.get("source_url")})
        report.update(status="completed", review_status="needs_visual_review")
    except Exception as exc:
        report.update(status="failed", error=str(exc))
        raise
    finally:
        atomic_json(root / "run.json", report)
        _sync_library(root, report, library_db, progress)
    return report
