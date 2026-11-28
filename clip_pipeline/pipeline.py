"""Validate explicit clip jobs and render local assets using installed FFmpeg."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import __version__


class PipelineError(ValueError):
    """A job cannot be processed as requested."""


TARGETS = {"youtube", "instagram", "tiktok"}
RIGHTS = {"owned", "licensed", "permission", "unverified"}
SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\Z")
VIDEO_FILTER = (
    "scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2:reset_sar=1,"
    "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
)


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise PipelineError(f"{label} must be a nonempty string")
    return value


def _safe_id(value, label):
    if not isinstance(value, str) or not SAFE_ID.fullmatch(value):
        raise PipelineError(f"{label} must use 1–80 letters, digits, underscores or hyphens, starting with a letter or digit")
    return value


def _number(value, label):
    try:
        valid = not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)
    except OverflowError:
        valid = False
    if not valid:
        raise PipelineError(f"{label} must be a finite number of seconds")
    return float(value)


def _run(command, timeout=None, cwd=None):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False, cwd=cwd)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PipelineError(f"Could not run {command[0]}: {exc}") from exc
    if result.returncode:
        detail = result.stderr.strip()[-2000:] or result.stdout.strip()[-2000:]
        raise PipelineError(f"{command[0]} failed: {detail}")
    return result.stdout


def ffmpeg_executable():
    """Allow an explicit project-capable binary without changing the host PATH."""
    override = os.environ.get("CLIP_PIPELINE_FFMPEG")
    if override:
        path = Path(override).expanduser().resolve()
        if not path.is_file() or not os.access(path, os.X_OK):
            raise PipelineError("CLIP_PIPELINE_FFMPEG must name an executable local file")
        return str(path)
    return "ffmpeg"


def _render_options(job):
    options = job.get("render", {})
    if not isinstance(options, dict) or set(options) - {"layout", "burn_captions", "normalize_audio"}:
        raise PipelineError("render supports layout, burn_captions and normalize_audio only")
    layout = options.get("layout", "fit")
    if layout not in {"fit", "blur", "stack"}:
        raise PipelineError("render.layout must be fit, blur or stack")
    for key in ("burn_captions", "normalize_audio"):
        if key in options and type(options[key]) is not bool:
            raise PipelineError(f"render.{key} must be boolean")
    return {"layout": layout, "burn_captions": options.get("burn_captions", False), "normalize_audio": options.get("normalize_audio", False)}


def _local_caption_path(value, job_path, label):
    raw = _text(value, label)
    if "://" in raw or "\x00" in raw or ".." in Path(raw).parts:
        raise PipelineError(f"{label} must be a local file without parent traversal")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = job_path.parent / path
    path = path.resolve()
    if not path.is_file():
        raise PipelineError(f"{label} does not exist: {path}")
    return str(path)


def _validate_overlay(path):
    """Only admit our local PNG timeline format, never arbitrary concat directives."""
    manifest = Path(path)
    lines = manifest.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "ffconcat version 1.0":
        raise PipelineError("Caption overlay must be a generated FFconcat PNG timeline")
    file_count = 0
    for line in lines[1:]:
        if not line.strip():
            continue
        match = re.fullmatch(r"file '(blank\.png|cue-\d{4}\.png)'", line)
        if match:
            image = manifest.parent / match.group(1)
            if not image.is_file() or image.is_symlink() or image.resolve().parent != manifest.parent.resolve():
                raise PipelineError("Caption overlay image is missing or outside its generated directory")
            file_count += 1
            continue
        match = re.fullmatch(r"duration ([0-9]+(?:\.[0-9]+)?)", line)
        if not match or not math.isfinite(float(match.group(1))) or float(match.group(1)) <= 0:
            raise PipelineError("Caption overlay contains unsupported directives or invalid durations")
    if not file_count:
        raise PipelineError("Caption overlay has no image frames")


def _layout_graph(layout):
    if layout == "fit":
        return f"[0:v:0]{VIDEO_FILTER}[base]"
    if layout == "blur":
        return (
            "[0:v:0]split=2[bg][fg];"
            "[bg]scale=270:480:force_original_aspect_ratio=increase:force_divisible_by=2:reset_sar=1,"
            "crop=270:480,boxblur=12:2,scale=1080:1920,setsar=1[background];"
            "[fg]scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2:reset_sar=1,setsar=1[foreground];"
            "[background][foreground]overlay=(W-w)/2:(H-h)/2[base]"
        )
    return (
        "[0:v:0]split=2[left][right];"
        "[left]crop=trunc(iw/4)*2:ih:0:0,scale=1080:960:force_original_aspect_ratio=decrease:force_divisible_by=2:reset_sar=1,"
        "pad=1080:960:(ow-iw)/2:(oh-ih)/2,setsar=1[top];"
        "[right]crop=trunc(iw/4)*2:ih:iw/2:0,scale=1080:960:force_original_aspect_ratio=decrease:force_divisible_by=2:reset_sar=1,"
        "pad=1080:960:(ow-iw)/2:(oh-ih)/2,setsar=1[bottom];[top][bottom]vstack=inputs=2[base]"
    )


def probe(path):
    try:
        info = json.loads(_run([
            "ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-show_entries",
            "format=duration:stream=codec_type,codec_name,duration,width,height",
            "-of", "json", str(path),
        ], timeout=30))
        videos = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
        if not videos:
            raise PipelineError("Source must contain a video stream")
        duration_value = videos[0].get("duration", info.get("format", {}).get("duration"))
        duration = float(duration_value)
        if not math.isfinite(duration) or duration <= 0:
            raise PipelineError("Media duration must be finite and positive")
        return {
            "duration": duration,
            "width": videos[0].get("width"),
            "height": videos[0].get("height"),
            "video_codec": videos[0].get("codec_name"),
            "has_audio": any(s.get("codec_type") == "audio" for s in info.get("streams", [])),
            "audio_codecs": [s.get("codec_name") for s in info.get("streams", []) if s.get("codec_type") == "audio"],
        }
    except (TypeError, KeyError, json.JSONDecodeError, ValueError) as exc:
        if isinstance(exc, PipelineError):
            raise
        raise PipelineError(f"Could not interpret media metadata: {exc}") from exc


def load_job(job_path):
    """Validate the explicit job and its source; perform no rendering or network calls."""
    job_path = Path(job_path).expanduser().resolve()
    try:
        job = json.loads(job_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PipelineError(f"Could not read job: {exc}") from exc
    if not isinstance(job, dict) or type(job.get("version")) is not int or job["version"] != 1:
        raise PipelineError("Job version must be 1")
    render_options = _render_options(job)
    source = job.get("source")
    if not isinstance(source, dict):
        raise PipelineError("source must be an object")
    _safe_id(source.get("id"), "source.id")
    rights = source.get("rights")
    if not isinstance(rights, dict) or not isinstance(rights.get("status"), str) or rights["status"] not in RIGHTS:
        raise PipelineError("source.rights.status must be owned, licensed, permission or unverified")
    _text(rights.get("evidence"), "source.rights.evidence")
    raw_path = _text(source.get("path"), "source.path")
    if "://" in raw_path or "\x00" in raw_path:
        raise PipelineError("source.path must be a local file path")
    source_path = Path(raw_path).expanduser()
    if ".." in source_path.parts:
        raise PipelineError("source.path must not contain parent-directory traversal (..)")
    if not source_path.is_absolute():
        source_path = job_path.parent / source_path
    source_path = source_path.resolve()
    if not source_path.is_file():
        raise PipelineError(f"Source file does not exist: {source_path}")
    clips = job.get("clips")
    if not isinstance(clips, list) or not clips:
        raise PipelineError("clips must be a nonempty array")
    seen = set()
    for clip in clips:
        if not isinstance(clip, dict):
            raise PipelineError("Each clip must be an object")
        clip_id = _safe_id(clip.get("id"), "clip.id")
        if clip_id in seen:
            raise PipelineError(f"Duplicate clip id: {clip_id}")
        seen.add(clip_id)
        start = _number(clip.get("start"), f"{clip_id}.start")
        end = _number(clip.get("end"), f"{clip_id}.end")
        if start < 0 or end <= start:
            raise PipelineError(f"{clip_id}: require 0 <= start < end")
        _text(clip.get("title"), f"{clip_id}.title")
        targets = clip.get("targets")
        if not isinstance(targets, list) or not targets or any(not isinstance(t, str) or t not in TARGETS for t in targets):
            raise PipelineError(f"{clip_id}.targets must contain youtube, instagram and/or tiktok")
        if len(targets) != len(set(targets)):
            raise PipelineError(f"{clip_id}.targets must not contain duplicates")
        for field in ("subtitles_ass", "caption_overlay"):
            if field in clip:
                clip[field] = _local_caption_path(clip[field], job_path, f"{clip_id}.{field}")
        if clip.get("caption_overlay"):
            _validate_overlay(clip["caption_overlay"])
        if render_options["burn_captions"] and not (clip.get("caption_overlay") or clip.get("subtitles_ass")):
            raise PipelineError(f"{clip_id} requires generated caption_overlay or subtitles_ass when burning captions")
    media = probe(source_path)
    for clip in clips:
        if clip["end"] > media["duration"]:
            raise PipelineError(f"{clip['id']}: end exceeds source duration {media['duration']:.3f}s")
    return job, source_path, media


def plan(job_path):
    job, source_path, media = load_job(job_path)
    return {
        "status": "planned", "mode": "local_only", "source_id": job["source"]["id"],
        "source_path": str(source_path), "media": media,
        "rights": job["source"]["rights"],
        "reuse_permission_recorded": job["source"]["rights"]["status"] != "unverified",
        "original_url": job["source"].get("original_url"),
        "notice": "Explicit timestamps only. No clip discovery, downloading or publishing is performed. Target names are metadata; platform acceptance has not been checked.",
        "clips": [{**clip, "duration": clip["end"] - clip["start"], "filename": f"{clip['id']}.mp4"} for clip in job["clips"]],
        "render": {"width": 1080, "height": 1920, **_render_options(job), "video_codec": "h264", "audio_codec": "aac_if_present"},
    }


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def render(job_path, output_dir):
    render_plan = plan(job_path)
    output_dir = Path(output_dir).expanduser().absolute()
    # A new directory makes overwrites and ambiguous reruns explicit, including symlinks.
    try:
        output_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError as exc:
        raise PipelineError(f"Output directory already exists; choose a new directory: {output_dir}") from exc
    source_hash = sha256_file(render_plan["source_path"])
    summary = {
        "schema_version": 1, "pipeline_version": __version__,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "rendered", "mode": "local_only", "source_id": render_plan["source_id"],
        "source_path": render_plan["source_path"], "source_sha256": source_hash,
        "rights": render_plan["rights"], "clips": [],
        "original_url": render_plan["original_url"],
        "reuse_permission_recorded": render_plan["reuse_permission_recorded"],
        "render": render_plan["render"],
        "notice": "Local assets only. No content has been uploaded or published.",
    }
    for clip in render_plan["clips"]:
        destination = output_dir / clip["filename"]
        partial = output_dir / f".{clip['id']}.partial.mp4"
        result = {**clip, "status": "failed", "publication_status": "not_published"}
        try:
            command = [
                ffmpeg_executable(), "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
                "-ss", str(clip["start"]), "-protocol_whitelist", "file,pipe", "-i", render_plan["source_path"],
            ]
            options = render_plan["render"]
            graph = _layout_graph(options["layout"])
            with tempfile.TemporaryDirectory(prefix="clip-pipeline-render-") as caption_work:
                if options["burn_captions"] and clip.get("caption_overlay"):
                    command.extend(["-protocol_whitelist", "file,pipe", "-f", "concat", "-safe", "1", "-i", clip["caption_overlay"]])
                    graph += ";[base][1:v:0]overlay=0:0:format=auto:eof_action=pass[final]"
                elif options["burn_captions"]:
                    filters = _run([ffmpeg_executable(), "-hide_banner", "-filters"], timeout=10)
                    if not re.search(r"\bass\s+V->V", filters):
                        raise PipelineError("This FFmpeg lacks libass; use the generated PNG caption_overlay or a libass-capable CLIP_PIPELINE_FFMPEG")
                    # A fixed local filename and cwd avoid injecting any user path into filter syntax.
                    shutil.copyfile(clip["subtitles_ass"], Path(caption_work) / "caption.ass")
                    graph += ";[base]ass=filename=caption.ass[final]"
                else:
                    graph += ";[base]null[final]"
                command.extend(["-t", str(clip["duration"]), "-filter_complex", graph, "-map", "[final]", "-map", "0:a:0?",
                "-r", "30", "-c:v", "libx264", "-preset", "fast",
                "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                ])
                if options["normalize_audio"] and render_plan["media"]["has_audio"]:
                    command.extend(["-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "48000"])
                command.extend(["-movflags", "+faststart", "-map_metadata", "-1", str(partial)])
                _run(command, cwd=caption_work)
            actual = probe(partial)
            if actual["width"] != 1080 or actual["height"] != 1920 or actual["video_codec"] != "h264":
                raise PipelineError("Rendered video does not match the expected dimensions/codec")
            if render_plan["media"]["has_audio"] and actual["audio_codecs"] != ["aac"]:
                raise PipelineError("Rendered video is missing the expected AAC audio stream")
            if abs(actual["duration"] - clip["duration"]) > max(0.15, clip["duration"] * 0.01):
                raise PipelineError("Rendered duration differs unexpectedly from the requested clip")
            # Exclusive creation avoids replacement even if another process creates the final filename.
            with destination.open("xb") as target, partial.open("rb") as source:
                shutil.copyfileobj(source, target)
            partial.unlink()
            result.update(status="rendered", path=str(destination), sha256=sha256_file(destination), media=actual,
                          captions_burned=options["burn_captions"], audio_normalized=options["normalize_audio"] and render_plan["media"]["has_audio"], layout=options["layout"])
        except (PipelineError, OSError) as exc:
            result["error"] = str(exc)
            summary["status"] = "partial_failure"
        summary["clips"].append(result)
    with (output_dir / "manifest.json").open("x", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2, allow_nan=False)
        handle.write("\n")
    summary["manifest_path"] = str(output_dir / "manifest.json")
    return summary


def doctor():
    tools = {}
    for name in ("ffmpeg", "ffprobe"):
        path = shutil.which(name)
        tools[name] = {"available": bool(path), "path": path}
        if path:
            try:
                tools[name]["version"] = _run([path, "-version"], timeout=10).splitlines()[0]
            except PipelineError as exc:
                tools[name].update(available=False, error=str(exc))
    return {"pipeline_version": __version__, "ready": all(t["available"] for t in tools.values()), "tools": tools, "mode": "local_only"}
