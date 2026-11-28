"""Persisted YouTube → transcript → editorial ranking → local clips workflow."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import math
import shutil
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .pipeline import PipelineError, RIGHTS, TARGETS, doctor, probe, render, sha256_file
from .selection import select_clips
from .transcription import transcribe_video, transcript_srt, validate_transcript
from .youtube import download_youtube, normalize_youtube_url


def _save(path, data):
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def _read(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PipelineError(f"Could not read saved JSON {path}: {exc}") from exc


def _stage_directory(root, name):
    """Allocate a fresh directory; retain interrupted stage artifacts for diagnosis."""
    candidate = root / name
    attempt = 1
    while candidate.exists():
        attempt += 1
        candidate = root / f"{name}-{attempt}"
    return candidate


def _positive(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise PipelineError(f"{label} must be a finite positive number")


def _check_file(record, path_key="path", hash_key="sha256"):
    path = Path(record[path_key])
    if not path.is_file() or sha256_file(path) != record[hash_key]:
        raise PipelineError(f"Saved artifact is missing or changed: {path}. Use a fresh output directory.")


def _clip_subtitles(transcript, start, end):
    segments = []
    for segment in transcript["segments"]:
        left, right = max(start, segment["start"]), min(end, segment["end"])
        if right > left:
            text = segment["text"]
            if (left > segment["start"] or right < segment["end"]) and segment.get("words"):
                words = [word for word in segment["words"] if left <= (word["start"] + word["end"]) / 2 < right]
                if not words:
                    continue
                text = " ".join(word["word"].strip() for word in words)
                left, right = max(left, words[0]["start"]), min(right, max(word["end"] for word in words))
            segments.append({"id": len(segments), "start": left - start, "end": right - start, "text": text, "words": []})
    return transcript_srt({"segments": segments})


def environment_status():
    result = doctor()
    dependencies = {}
    for module, distribution in [("yt_dlp", "yt-dlp"), ("faster_whisper", "faster-whisper")]:
        available = importlib.util.find_spec(module) is not None
        item = {"available": available}
        if available:
            try:
                item["version"] = importlib.metadata.version(distribution)
            except importlib.metadata.PackageNotFoundError:
                pass
        dependencies[distribution] = item
    result.update(optional_dependencies=dependencies, javascript_runtime=shutil.which("deno") or shutil.which("node"),
                  workflow_dependencies_ready=result["ready"] and all(x["available"] for x in dependencies.values()),
                  selection="Local Ollama model/service is checked when selection runs.")
    return result


def run_legacy_pipeline(url, output_dir, *, source_file=None, transcript_path=None, transcribe_model="small", language=None,
                 transcribe_device="cpu", compute_type="int8", selector="ollama", llm_model="qwen2.5:3b", ollama_url="http://127.0.0.1:11434",
                 min_seconds=20, max_seconds=60, max_clips=3, max_source_duration=7200, max_height=1080,
                 rights_status="unverified", rights_evidence=None, targets=None, resume=False, progress=None):
    canonical = normalize_youtube_url(url)
    for value, label in [(min_seconds, "min_seconds"), (max_seconds, "max_seconds"), (max_source_duration, "max_source_duration")]:
        _positive(value, label)
    if max_seconds < min_seconds:
        raise PipelineError("max_seconds must be at least min_seconds")
    if type(max_clips) is not int or not 1 <= max_clips <= 20:
        raise PipelineError("max_clips must be an integer from 1 to 20")
    if type(max_height) is not int or not 144 <= max_height <= 4320:
        raise PipelineError("max_height must be an integer from 144 to 4320")
    if selector not in {"ollama", "heuristic"}:
        raise PipelineError("selector must be ollama or heuristic")
    if not isinstance(rights_status, str) or rights_status not in RIGHTS:
        raise PipelineError("Unsupported source rights status")
    evidence = rights_evidence or ("Reuse permission has not been recorded." if rights_status == "unverified" else "")
    if not isinstance(evidence, str) or not evidence.strip():
        raise PipelineError("Provide a source rights evidence reference for the selected rights status")
    targets = list(TARGETS) if targets is None else targets
    if not isinstance(targets, list) or not targets or any(not isinstance(t, str) or t not in TARGETS for t in targets) or len(set(targets)) != len(targets):
        raise PipelineError("targets must be unique youtube, instagram and/or tiktok names")
    targets = sorted(targets)
    root = Path(output_dir).expanduser().resolve()
    config = {
        "url": canonical, "source_file": str(Path(source_file).expanduser().resolve()) if source_file else None,
        "transcript_path": str(Path(transcript_path).expanduser().resolve()) if transcript_path else None,
        "transcribe_model": transcribe_model, "language": language, "transcribe_device": transcribe_device, "compute_type": compute_type,
        "selector": selector, "llm_model": llm_model,
        "ollama_url": ollama_url, "min_seconds": min_seconds, "max_seconds": max_seconds, "max_clips": max_clips,
        "max_source_duration": max_source_duration, "max_height": max_height,
        "rights_status": rights_status, "rights_evidence": evidence, "targets": targets,
    }
    report_path = root / "run.json"
    if resume:
        report = _read(report_path)
        if report.get("config") != config or report.get("pipeline_version") != __version__:
            raise PipelineError("Resume requires the same workflow options and pipeline version; use a new output directory for changes")
    else:
        try:
            root.mkdir(parents=True, exist_ok=False)
        except FileExistsError as exc:
            raise PipelineError("Output directory already exists. Use --resume with the same options or choose a new directory") from exc
        report = {"schema_version": 1, "pipeline_version": __version__, "created_at": datetime.now(timezone.utc).isoformat(),
                  "config": config, "completed": {}, "publication_status": "not_published"}

    def announce(stage, message):
        report.update(status="running", stage=stage, error=None)
        _save(report_path, report)
        if progress:
            progress(stage, message)

    try:
        announce("source", "Resolving source video")
        if "source" in report["completed"]:
            source = report["completed"]["source"]
            _check_file(source)
        else:
            if source_file:
                path = Path(config["source_file"])
                if not path.is_file():
                    raise PipelineError(f"Local source file does not exist: {path}")
                source = {"path": str(path), "canonical_url": canonical, "video_id": canonical.split("v=")[1],
                          "title": path.stem, "acquisition": "provided_local_file"}
                metadata_path = path.parent / "source.json"
                if metadata_path.is_file():
                    saved_source = _read(metadata_path)
                    if saved_source.get("canonical_url") == canonical and saved_source.get("path") == str(path):
                        source.update({key: saved_source[key] for key in ("title", "uploader") if key in saved_source})
                        source["metadata_path"] = str(metadata_path)
            else:
                source = download_youtube(canonical, _stage_directory(root, "download"),
                                          max_duration=max_source_duration, max_height=max_height)
            media = probe(source["path"])
            if not media["has_audio"]:
                raise PipelineError("Source has no audio stream to transcribe")
            if media["duration"] > max_source_duration:
                raise PipelineError("Source exceeds max_source_duration")
            source.update(media=media, sha256=sha256_file(source["path"]))
            report["completed"]["source"] = source
            _save(report_path, report)
        duration = source["media"]["duration"]

        announce("transcription", "Producing timestamped text from source audio")
        if "transcription" in report["completed"]:
            artifact = report["completed"]["transcription"]
            _check_file(artifact)
            transcript = validate_transcript(_read(artifact["path"]), duration=duration)
        else:
            directory = _stage_directory(root, "transcription")
            if transcript_path:
                transcript = validate_transcript(_read(config["transcript_path"]), duration=duration)
                transcript["provenance"] = {"method": "imported_timed_transcript", "path": config["transcript_path"]}
                directory.mkdir()
                _save(directory / "transcript.json", transcript)
                (directory / "transcript.srt").write_text(transcript_srt(transcript), encoding="utf-8")
            else:
                transcript = transcribe_video(source["path"], directory, model=transcribe_model, language=language,
                                              device=transcribe_device, compute_type=compute_type)
            artifact = {"path": str(directory / "transcript.json"), "sha256": sha256_file(directory / "transcript.json"),
                        "subtitles_path": str(directory / "transcript.srt"), "segment_count": len(transcript["segments"]),
                        "language": transcript.get("language")}
            report["completed"]["transcription"] = artifact
            _save(report_path, report)

        announce("selection", "Ranking transcript moments for editorial appeal")
        selection_path = root / "selection.json"
        if "selection" in report["completed"]:
            artifact = report["completed"]["selection"]
            _check_file(artifact)
            selection = _read(artifact["path"])
        else:
            selection = select_clips(transcript, min_seconds=min_seconds, max_seconds=max_seconds,
                                     max_clips=max_clips, provider=selector, model=llm_model, base_url=ollama_url)
            if not selection.get("selected"):
                raise PipelineError("No suitable clip candidates met the configured duration and selection rules")
            _save(selection_path, selection)
            report["completed"]["selection"] = {"path": str(selection_path), "sha256": sha256_file(selection_path),
                                                 "method": selection["method"], "selected_count": len(selection["selected"])}
            _save(report_path, report)

        announce("render", "Rendering selected clips and clip-relative subtitle files")
        if "render" in report["completed"]:
            rendered = report["completed"]["render"]
            for clip in rendered["clips"]:
                _check_file(clip)
                _check_file(clip, "subtitles_path", "subtitles_sha256")
        else:
            job = {"version": 1,
                   "source": {"id": source["video_id"], "path": source["path"], "original_url": canonical,
                              "rights": {"status": rights_status, "evidence": evidence}},
                   "clips": [{**clip, "targets": targets} for clip in selection["selected"]]}
            job_path = root / "job.json"
            _save(job_path, job)
            rendered = render(job_path, _stage_directory(root, "clips"))
            if rendered["status"] != "rendered":
                report["render_attempt"] = rendered
                raise PipelineError(f"One or more clips failed rendering; inspect {rendered['manifest_path']}")
            for clip in rendered["clips"]:
                subtitle_path = Path(clip["path"]).with_suffix(".srt")
                subtitle_path.write_text(_clip_subtitles(transcript, clip["start"], clip["end"]), encoding="utf-8")
                clip["subtitles_path"] = str(subtitle_path)
                clip["subtitles_sha256"] = sha256_file(subtitle_path)
            _save(Path(rendered["manifest_path"]), rendered)
            report["completed"]["render"] = rendered
        report.update(status="completed", stage="completed", error=None, report_path=str(report_path),
                      reuse_permission_recorded=rights_status != "unverified",
                      notice="Scores are editorial estimates, not predictions of views. Clips and sidecar subtitles are local drafts; live publishing is a separate integration.")
        _save(report_path, report)
        return report
    except Exception as exc:
        report.update(status="failed", error=str(exc), report_path=str(report_path))
        _save(report_path, report)
        if isinstance(exc, (PipelineError, OSError)):
            raise PipelineError(f"{exc} (run details: {report_path})") from exc
        raise


def run_pipeline(*args, **kwargs):
    """Run the audio-first, independently cached pipeline."""
    from .optimized import run_pipeline as optimized_run
    return optimized_run(*args, **kwargs)
