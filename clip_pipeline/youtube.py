"""Public YouTube URL ingestion using an explicitly installed yt-dlp executable."""

from __future__ import annotations

import importlib.util
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .pipeline import PipelineError


VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}\Z")
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}


def normalize_youtube_url(url):
    """Accept one concrete YouTube video and discard tracking/playlist parameters."""
    if not isinstance(url, str) or not url.strip() or any(ord(c) < 33 for c in url):
        raise PipelineError("Provide a public https:// YouTube video URL")
    try:
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port is not None:
            raise ValueError("scheme, credentials or port")
        host = parsed.hostname
        video_id = None
        if host == "youtu.be":
            pieces = parsed.path.strip("/").split("/")
            if len(pieces) == 1:
                video_id = pieces[0]
        elif host in YOUTUBE_HOSTS:
            if parsed.path == "/watch":
                values = parse_qs(parsed.query).get("v", [])
                if len(values) == 1:
                    video_id = values[0]
            else:
                pieces = parsed.path.strip("/").split("/")
                if len(pieces) == 2 and pieces[0] in {"shorts", "live"}:
                    video_id = pieces[1]
        if not video_id or not VIDEO_ID.fullmatch(video_id):
            raise ValueError("no single video ID")
    except (ValueError, UnicodeError) as exc:
        raise PipelineError("Use one public YouTube watch, youtu.be, Shorts or live-recording URL; playlists are unsupported") from exc
    return f"https://www.youtube.com/watch?v={video_id}"


def _yt_dlp_command():
    if importlib.util.find_spec("yt_dlp") is not None:
        return [sys.executable, "-m", "yt_dlp"]
    executable = shutil.which("yt-dlp")
    if executable:
        return [executable]
    raise PipelineError(
        "YouTube ingestion needs yt-dlp. Install the project's youtube extra "
        "in your environment, or install yt-dlp on PATH."
    )


def _safe_error(message):
    message = re.sub(r"\x1b\[[0-9;]*m", "", message)
    # Do not retain signed download query strings in visible job errors.
    return re.sub(r"(https?://[^\s?]+)\?[^\s]*", r"\1?[redacted]", message)[-1600:]


def _run_downloader(command, *, timeout):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise PipelineError("YouTube request timed out; no access restrictions were bypassed. Retry the job later.") from exc
    except OSError as exc:
        raise PipelineError(f"Could not start yt-dlp: {exc}") from exc
    if result.returncode:
        message = _safe_error(result.stderr.strip() or result.stdout.strip())
        raise PipelineError(f"YouTube download/extraction failed: {message}")
    return result.stdout


def _positive_number(value, label):
    try:
        valid = type(value) in (int, float) and math.isfinite(value) and value > 0
    except OverflowError:
        valid = False
    if not valid:
        raise PipelineError(f"{label} must be a finite positive number")
    return float(value)


def _validate_info(info, video_id, max_duration):
    if not isinstance(info, dict) or info.get("id") != video_id or info.get("_type", "video") not in {"video", None}:
        raise PipelineError("YouTube extraction did not return the requested single video")
    if info.get("is_live") or info.get("live_status") in {"is_live", "is_upcoming", "post_live"}:
        raise PipelineError("Live, upcoming, and still-processing streams are unsupported; use a finished recording")
    duration = _positive_number(info.get("duration"), "Source video duration")
    if duration > max_duration:
        raise PipelineError(f"Video is {duration:.1f}s, above the configured {max_duration:.1f}s source limit")
    formats = info.get("formats") or [info]
    if not isinstance(formats, list) or not all(isinstance(f, dict) for f in formats):
        raise PipelineError("YouTube extraction returned invalid media formats")
    if not any(f.get("vcodec") not in {None, "none"} for f in formats):
        raise PipelineError("This source has no downloadable video stream")
    if not any(f.get("acodec") not in {None, "none"} for f in formats):
        raise PipelineError("This source has no downloadable audio stream for transcription")
    return duration


def _common_command():
    common = [*_yt_dlp_command(), "--ignore-config", "--no-playlist", "--no-warnings", "--socket-timeout", "30", "--retries", "2"]
    node = shutil.which("node")
    if node:
        common.extend(["--js-runtimes", f"node:{node}"])
    return common


def _inspect_info(url, max_duration):
    canonical = normalize_youtube_url(url)
    limit = _positive_number(max_duration, "max_duration")
    try:
        info = json.loads(_run_downloader([
            *_common_command(), "--dump-single-json", "--skip-download", "--", canonical,
        ], timeout=120))
    except json.JSONDecodeError as exc:
        raise PipelineError("yt-dlp returned invalid source metadata") from exc
    _validate_info(info, canonical.rsplit("=", 1)[1], limit)
    return canonical, info


def _curated_info(canonical, info):
    """Retain source identity/context without signed media URLs or cookies."""
    return {
        "canonical_url": canonical,
        "video_id": info["id"],
        "title": str(info.get("title") or info["id"]),
        "uploader": info.get("uploader") or info.get("channel"),
        "duration": float(info["duration"]),
        "language": info.get("language"),
        "upload_date": info.get("upload_date"),
        "release_date": info.get("release_date"),
        "subtitle_languages": sorted((info.get("subtitles") or {}).keys()),
        "automatic_caption_languages": sorted((info.get("automatic_captions") or {}).keys()),
    }


def inspect_youtube(url, *, max_duration=7200):
    """Inspect one available public recording without acquiring its media."""
    canonical, info = _inspect_info(url, max_duration)
    return _curated_info(canonical, info)


def download_youtube_audio(url, work_dir, *, max_duration=7200):
    """Acquire the compressed audio stream before deciding which video to fetch."""
    canonical = normalize_youtube_url(url)
    directory = Path(work_dir).expanduser().resolve()
    directory.mkdir(parents=True, exist_ok=True)
    if any(directory.iterdir()):
        raise PipelineError("Audio download directory is not empty; choose a fresh directory")
    lock = directory / ".download.lock"
    try:
        lock.touch(exist_ok=False)
    except FileExistsError as exc:
        raise PipelineError("Another download already owns this directory") from exc
    try:
        canonical, info = _inspect_info(canonical, max_duration)
        duration = float(info["duration"])
        output = _run_downloader([
            *_common_command(), "--no-overwrites", "--no-continue", "--no-progress", "--restrict-filenames",
            "--format", "bestaudio", "--output", str(directory / "audio.%(ext)s"),
            "--print", "after_move:%(filepath)j", "--", canonical,
        ], timeout=max(300, min(3600, duration * 2)))
        lines = [line for line in output.splitlines() if line.strip()]
        try:
            paths = [json.loads(line) for line in lines]
        except json.JSONDecodeError as exc:
            raise PipelineError("yt-dlp returned an invalid final audio path") from exc
        if len(paths) != 1 or not isinstance(paths[0], str):
            raise PipelineError("yt-dlp did not report exactly one audio file")
        path = Path(paths[0]).resolve()
        if path.parent != directory or not path.name.startswith("audio.") or not path.is_file() or path.stat().st_size == 0:
            raise PipelineError("Downloaded audio is missing, empty or outside its dedicated directory")
        result = {**_curated_info(canonical, info), "path": str(path), "media_kind": "audio",
                  "downloaded_bytes": path.stat().st_size, "metadata_path": str(directory / "source.json")}
        with (directory / "source.json").open("x", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
        return result
    finally:
        lock.unlink(missing_ok=True)


def download_youtube(url, work_dir, *, max_duration=7200, max_height=1080):
    """Download one public video into an empty dedicated directory, without login."""
    canonical_url = normalize_youtube_url(url)
    video_id = canonical_url.rsplit("=", 1)[1]
    max_duration = _positive_number(max_duration, "max_duration")
    if type(max_height) is not int or not 144 <= max_height <= 4320:
        raise PipelineError("max_height must be an integer between 144 and 4320")
    command = _yt_dlp_command()
    directory = Path(work_dir).expanduser().resolve()
    directory.mkdir(parents=True, exist_ok=True)
    if any(directory.iterdir()):
        raise PipelineError("Download directory is not empty; choose a fresh directory to avoid overwriting media")
    lock = directory / ".download.lock"
    try:
        lock.touch(exist_ok=False)
    except FileExistsError as exc:
        raise PipelineError("Another download already owns this directory") from exc
    common = [*command, "--ignore-config", "--no-playlist", "--no-warnings", "--socket-timeout", "30", "--retries", "2"]
    node = shutil.which("node")
    if node:
        # yt-dlp enables only Deno by default; explicitly enable an existing Node.
        # Its packaged yt-dlp-ejs dependency supplies the JavaScript components.
        common.extend(["--js-runtimes", f"node:{node}"])
    try:
        try:
            info = json.loads(_run_downloader([
                *common, "--dump-single-json", "--skip-download", "--", canonical_url,
            ], timeout=120))
        except json.JSONDecodeError as exc:
            raise PipelineError("yt-dlp returned invalid source metadata") from exc
        duration = _validate_info(info, video_id, max_duration)
        output = _run_downloader([
            *common, "--no-overwrites", "--no-continue", "--no-progress", "--restrict-filenames",
            "--format", f"bestvideo[height<={max_height}]+bestaudio/best[height<={max_height}]",
            "--merge-output-format", "mkv", "--output", str(directory / "source.%(ext)s"),
            "--print", "after_move:%(filepath)j", "--", canonical_url,
        ], timeout=max(300, min(7200, duration * 3)))
        paths = []
        for line in output.splitlines():
            if not line.strip():
                continue
            try:
                candidate = json.loads(line)
            except json.JSONDecodeError as exc:
                raise PipelineError("yt-dlp returned an invalid final file path") from exc
            if not isinstance(candidate, str):
                raise PipelineError("yt-dlp returned an invalid final file path")
            paths.append(Path(candidate).resolve())
        if len(paths) != 1:
            raise PipelineError("yt-dlp did not report exactly one downloaded video")
        path = paths[0]
        if path.parent != directory or not path.name.startswith("source.") or not path.is_file() or path.stat().st_size == 0:
            raise PipelineError("Downloaded video is missing, empty or outside the dedicated directory")
        result = {
            "canonical_url": canonical_url,
            "video_id": video_id,
            "title": str(info.get("title") or video_id),
            "uploader": info.get("uploader") or info.get("channel"),
            "duration": duration,
            "path": str(path),
            "metadata_path": str(directory / "source.json"),
        }
        with (directory / "source.json").open("x", encoding="utf-8") as handle:
            json.dump(result, handle, indent=2, allow_nan=False)
            handle.write("\n")
        return result
    finally:
        lock.unlink(missing_ok=True)
