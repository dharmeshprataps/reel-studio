"""Current-provenance render assembly with independently reusable media assets."""
from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from . import captions as captions_module
from . import pipeline as pipeline_module
from .cache import atomic_json, cache_key
from .captions import write_clip_captions
from .pipeline import PipelineError, RIGHTS, TARGETS, _number, _safe_id, ffmpeg_executable, render, sha256_file


def _fresh_directory(root, name):
    attempt = 1
    while True:
        path = root / (name if attempt == 1 else f"{name}-{attempt}")
        try:
            path.mkdir()
            return path
        except FileExistsError:
            attempt += 1


def _unused_path(root, name):
    attempt = 1
    path = root / name
    while path.exists():
        attempt += 1
        path = root / f"{name}-{attempt}"
    return path


def _file_identity(path):
    path = Path(path).resolve()
    return {"path": str(path), "sha256": sha256_file(path)}


def _encoder_identity():
    executable = ffmpeg_executable()
    found = shutil.which(executable)
    return _file_identity(found) if found else {"path": executable, "available": False}


def _cached_clips(value, identifiers):
    """A corrupt metadata payload is a miss, never a silently truncated zip."""
    if not isinstance(value, dict) or value.get("status") != "rendered" or not isinstance(value.get("clips"), list):
        return None
    clips = value["clips"]
    if len(clips) != len(identifiers) or any(not isinstance(clip, dict) for clip in clips):
        return None
    ids = [clip.get("id") for clip in clips]
    if any(not isinstance(identifier, str) for identifier in ids) or len(set(ids)) != len(ids) or set(ids) != set(identifiers):
        return None
    if any(not isinstance(clip.get("path"), str) or not Path(clip["path"]).is_file() for clip in clips):
        return None
    return {clip["id"]: clip for clip in clips}


def _technical_metadata(clip):
    # Selection and provenance fields belong exclusively to the current run.
    return {key: clip[key] for key in ("path", "sha256", "media", "status", "publication_status",
            "captions_burned", "audio_normalized", "layout") if key in clip}


def render_selected(video, audio, selected, transcripts, output_root, *, layout, burn_captions,
                    normalize_audio, rights_status, rights_evidence, targets, canonical_url, cache):
    """Render or copy reusable MP4s, rebinding all metadata to this current run.

    The shared cache stores rendered media and grouped SRTs. New per-run caption
    assets and job manifests preserve this run's refined text and provenance.
    """
    root = Path(output_root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    if not isinstance(selected, list) or not selected:
        raise PipelineError("Render stage requires selected clip objects")
    if not isinstance(rights_status, str) or rights_status not in RIGHTS or not isinstance(rights_evidence, str) or not rights_evidence.strip():
        raise PipelineError("Render stage requires a supported source status and evidence reference")
    if not isinstance(targets, list) or not targets or any(not isinstance(target, str) or target not in TARGETS for target in targets) or len(set(targets)) != len(targets):
        raise PipelineError("Render stage requires unique supported targets")
    if layout not in {"fit", "blur", "stack"} or type(burn_captions) is not bool or type(normalize_audio) is not bool:
        raise PipelineError("Invalid render-stage options")
    identifiers = []
    for clip in selected:
        if not isinstance(clip, dict):
            raise PipelineError("Selected clips must be objects")
        identifier = _safe_id(clip.get("id"), "clip.id")
        if identifier in identifiers:
            raise PipelineError("Selected clip IDs must be unique")
        identifiers.append(identifier)
        start, end = _number(clip.get("start"), "clip.start"), _number(clip.get("end"), "clip.end")
        if not 0 <= start < end:
            raise PipelineError("Selected clip requires 0 <= start < end")
        if identifier not in transcripts:
            raise PipelineError(f"No caption transcript provided for {identifier}")

    # A fresh caption attempt avoids collisions on interrupted or cross-cache runs.
    caption_dir = _fresh_directory(root, "captions")
    prepared = []
    caption_records = {}
    fonts = {}
    for proposal in selected:
        identifier = proposal["id"]
        metadata = write_clip_captions(transcripts[identifier], proposal["start"], proposal["end"], caption_dir / f"{identifier}.ass")
        caption_records[identifier] = metadata
        font = metadata.get("font_path")
        if font and font not in fonts:
            fonts[font] = _file_identity(font)
        prepared.append({**proposal, "targets": list(targets), "caption_overlay": metadata["overlay_path"],
                         "subtitles_ass": metadata["ass_path"], "subtitles_path": metadata["srt_path"],
                         "caption_cues": metadata["cue_count"], "caption_timing_basis": metadata.get("timing_basis")})
    options = {"layout": layout, "burn_captions": burn_captions, "normalize_audio": normalize_audio}
    source_id = "youtube-" + str(audio["video_id"])
    _safe_id(source_id, "source.id")
    job = {"version": 1, "source": {"id": source_id, "video_id": audio["video_id"],
            "path": video["path"], "original_url": canonical_url,
            "rights": {"status": rights_status, "evidence": rights_evidence}},
           "render": options, "clips": prepared}
    job_path = root / "job.json"
    atomic_json(job_path, job)

    key = cache_key({"recipe": "portrait-word-captions-v2", "pipeline_version": __version__,
        "video_hash": video["sha256"], "options": options,
        "pipeline_implementation": sha256_file(pipeline_module.__file__),
        "caption_implementation": sha256_file(captions_module.__file__),
        "fonts": sorted(fonts.values(), key=lambda item: item["path"]), "encoder": _encoder_identity(),
        "clips": [{"id": clip["id"], "start": clip["start"], "end": clip["end"], "text": clip.get("text"),
                   "ass_hash": sha256_file(clip["subtitles_ass"]), "srt_hash": sha256_file(clip["subtitles_path"])} for clip in prepared]})
    cached = cache.get("render", key)
    indexed = _cached_clips(cached, identifiers) if cached is not None else None
    cache_hit = indexed is not None
    if cache_hit:
        directory = _fresh_directory(root, "clips")
        rendered = {"status": "rendered", "clips": [], "manifest_path": str(directory / "manifest.json")}
        for current in prepared:
            previous = indexed[current["id"]]
            destination = directory / f"{current['id']}.mp4"
            with destination.open("xb") as target, Path(previous["path"]).open("rb") as source:
                shutil.copyfileobj(source, target)
            rendered["clips"].append({**_technical_metadata(previous), **current, "path": str(destination)})
    else:
        rendered = render(job_path, _unused_path(root, "clips"))
        if rendered.get("status") != "rendered":
            raise PipelineError(f"Some clips failed rendering; inspect {rendered.get('manifest_path', root)}")
        actual_ids = [clip.get("id") for clip in rendered.get("clips", [])]
        if len(actual_ids) != len(identifiers) or set(actual_ids) != set(identifiers):
            raise PipelineError("Renderer returned unexpected clip IDs")
        # Keep output order identical to current selection, without relying on zip.
        generated = {clip["id"]: clip for clip in rendered["clips"]}
        rendered["clips"] = [{**_technical_metadata(generated[clip["id"]]), **clip,
                              "path": generated[clip["id"]]["path"]} for clip in prepared]
        if cached is not None:
            rendered["cache_rejected"] = "Cached render clip metadata did not match the selected IDs"

    files = []
    for clip in rendered["clips"]:
        path = Path(clip["path"])
        sidecar = path.with_suffix(".srt")
        grouped = Path(caption_records[clip["id"]]["srt_path"])
        with sidecar.open("xb") as target, grouped.open("rb") as source:
            shutil.copyfileobj(source, target)
        clip.update(status="rendered", publication_status="not_published", targets=list(targets),
                    duration=float(clip["end"]) - float(clip["start"]), filename=path.name,
                    sha256=sha256_file(path), subtitles_path=str(sidecar), subtitles_sha256=sha256_file(sidecar),
                    captions_burned=burn_captions, audio_normalized=normalize_audio and video.get("media", {}).get("has_audio", True),
                    layout=layout)
        files.extend([str(path), str(sidecar)])
    # Content may be reused; current source assertions and selected metadata may not.
    rendered.update(schema_version=1, pipeline_version=__version__, created_at=datetime.now(timezone.utc).isoformat(),
        status="rendered", mode="local_only", source_id=source_id, source_path=video["path"],
        source_sha256=video["sha256"], original_url=canonical_url,
        rights={"status": rights_status, "evidence": rights_evidence}, reuse_permission_recorded=rights_status != "unverified",
        render={"width": 1080, "height": 1920, **options, "video_codec": "h264", "audio_codec": "aac_if_present"},
        notice="Local draft assets. Media may be reused from cache; source assertions and clip metadata belong to this run.",
        render_cache_key=key, render_cache_hit=cache_hit)
    atomic_json(rendered["manifest_path"], rendered)
    cache.put("render", key, rendered, files)
    return rendered, cache_hit
