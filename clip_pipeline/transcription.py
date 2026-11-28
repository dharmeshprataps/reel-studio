"""Local speech recognition and a provider-neutral, source-timed transcript format."""

from __future__ import annotations

import json
import math
import os
import re
import wave
from functools import lru_cache
from pathlib import Path

from .pipeline import PipelineError, _run, probe


_TIME_TOLERANCE = 0.1
_CONFIDENCE_FIELDS = ("avg_logprob", "no_speech_prob", "compression_ratio")


def _seconds(value, label, *, positive=False):
    try:
        valid = type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        valid = False
    if not valid or value < 0 or (positive and value == 0):
        raise PipelineError(f"{label} must be a finite {'positive' if positive else 'nonnegative'} number")
    return float(value)


def _bounded_time(value, label, duration):
    seconds = _seconds(value, label)
    if seconds > duration + _TIME_TOLERANCE:
        raise PipelineError(f"{label} exceeds source duration {duration:.3f}s")
    return min(seconds, duration)


def validate_transcript(data, duration=None):
    """Return normalized source-timed speech, rejecting invalid or invented ranges.

    Segment starts must be ordered. Overlapping segments and words can occur in
    real ASR output, so overlap is allowed. External transcripts may omit word
    timing; their segment timing remains mandatory. A small end-of-file drift
    of at most 100 ms is clamped to the known media duration.
    """
    if not isinstance(data, dict):
        raise PipelineError("Transcript must be a JSON object")
    if type(data.get("schema_version", 1)) is not int or data.get("schema_version", 1) != 1:
        raise PipelineError("Transcript schema_version must be 1")
    raw_segments = data.get("segments")
    if not isinstance(raw_segments, list) or not raw_segments:
        raise PipelineError("Transcript must contain nonempty timestamped speech segments")
    if duration is not None:
        source_duration = _seconds(duration, "Source duration", positive=True)
    elif "duration" in data:
        source_duration = _seconds(data["duration"], "Transcript duration", positive=True)
    else:
        ends = [_seconds(s.get("end"), "Segment end") for s in raw_segments if isinstance(s, dict)]
        if not ends or max(ends) <= 0:
            raise PipelineError("Transcript must have a positive duration")
        source_duration = max(ends)

    normalized = []
    last_start = -1.0
    for index, segment in enumerate(raw_segments):
        if not isinstance(segment, dict):
            raise PipelineError(f"Transcript segment {index} must be an object")
        start = _bounded_time(segment.get("start"), f"Segment {index} start", source_duration)
        end = _bounded_time(segment.get("end"), f"Segment {index} end", source_duration)
        if end <= start:
            raise PipelineError(f"Segment {index} requires start < end")
        if start < last_start:
            raise PipelineError("Transcript segment starts must be sorted")
        text = segment.get("text")
        if not isinstance(text, str) or not text.strip():
            raise PipelineError(f"Segment {index} text must be nonempty")
        words = segment.get("words", [])
        if words is None:
            words = []
        if not isinstance(words, list):
            raise PipelineError(f"Segment {index} words must be an array")
        normalized_words = []
        word_last_start = -1.0
        for word_index, word in enumerate(words):
            if not isinstance(word, dict):
                raise PipelineError(f"Segment {index} word {word_index} must be an object")
            label = f"Segment {index} word {word_index}"
            word_start = _bounded_time(word.get("start"), label + " start", source_duration)
            word_end = _bounded_time(word.get("end"), label + " end", source_duration)
            if word_start < start - _TIME_TOLERANCE or word_end > end + _TIME_TOLERANCE or word_end < word_start:
                raise PipelineError(f"{label} timing must lie inside its segment")
            if word_start < word_last_start:
                raise PipelineError(f"Segment {index} word starts must be sorted")
            value = word.get("word")
            if not isinstance(value, str) or not value.strip():
                raise PipelineError(f"{label} text must be nonempty")
            normalized_word = {
                "start": min(end, max(start, word_start)),
                "end": min(end, max(start, word_end)), "word": value,
            }
            if "probability" in word:
                probability = _seconds(word["probability"], label + " probability")
                if probability > 1:
                    raise PipelineError(f"{label} probability must be from 0 to 1")
                normalized_word["probability"] = probability
            normalized_words.append(normalized_word)
            word_last_start = word_start
        normalized_segment = {"id": index, "start": start, "end": end, "text": text.strip(), "words": normalized_words}
        for field in _CONFIDENCE_FIELDS:
            if field in segment:
                value = segment[field]
                if type(value) not in (int, float) or not math.isfinite(value):
                    raise PipelineError(f"Segment {index} {field} must be finite")
                if field != "avg_logprob" and value < 0 or field == "no_speech_prob" and value > 1:
                    raise PipelineError(f"Segment {index} {field} is outside its valid range")
                normalized_segment[field] = float(value)
        normalized.append(normalized_segment)
        last_start = start

    language = data.get("language") or "unknown"
    model = data.get("model") or "external"
    if not isinstance(language, str) or not isinstance(model, str):
        raise PipelineError("Transcript language and model must be strings")
    result = {
        "schema_version": 1,
        "language": language,
        "duration": source_duration,
        "model": model,
        "segments": normalized,
        "text": " ".join(segment["text"] for segment in normalized),
    }
    for name in ("device", "compute_type"):
        if name in data:
            if not isinstance(data[name], str) or not data[name].strip():
                raise PipelineError(f"Transcript {name} must be a nonempty string")
            result[name] = data[name]
    if isinstance(data.get("recognition_metadata"), dict):
        metadata = {}
        for name in ("duration", "duration_after_vad", "language_probability"):
            if name in data["recognition_metadata"]:
                value = _seconds(data["recognition_metadata"][name], f"Recognition {name}")
                if name == "language_probability" and value > 1:
                    raise PipelineError("Recognition language_probability must be from 0 to 1")
                metadata[name] = value
        result["recognition_metadata"] = metadata
    if "decoding_profile" in data:
        profile = data["decoding_profile"]
        if not isinstance(profile, dict):
            raise PipelineError("Transcript decoding_profile must be an object")
        beam, temperature, multilingual, condition = _decode_options(profile.get("beam_size", 5), profile.get("temperature"),
            profile.get("multilingual", False), profile.get("condition_on_previous_text", True))
        result["decoding_profile"] = {"beam_size": beam, "temperature": temperature, "multilingual": multilingual,
                                      "condition_on_previous_text": condition}
        if isinstance(profile.get("initial_language"), str):
            result["decoding_profile"]["initial_language"] = profile["initial_language"]
    if "multilingual" in data:
        if type(data["multilingual"]) is not bool:
            raise PipelineError("Transcript multilingual must be boolean")
        result["multilingual"] = data["multilingual"]
    return result


def _timestamp(seconds):
    milliseconds = round(seconds * 1000)
    hours, milliseconds = divmod(milliseconds, 3600000)
    minutes, milliseconds = divmod(milliseconds, 60000)
    whole_seconds, milliseconds = divmod(milliseconds, 1000)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d},{milliseconds:03d}"


def transcript_srt(transcript):
    """Export full-source segment timings as SRT without changing their origin."""
    blocks = []
    for index, segment in enumerate(transcript["segments"], start=1):
        text = " ".join(segment["text"].split())
        blocks.append(f"{index}\n{_timestamp(segment['start'])} --> {_timestamp(segment['end'])}\n{text}\n")
    return "\n".join(blocks)


def _extract_audio(video_path, audio_path):
    media = probe(video_path)
    if not media["has_audio"]:
        raise PipelineError("Source video has no audio stream to transcribe")
    # first_pts=0 retains initial audio delay as silence, so speech times remain
    # relative to the video origin instead of the first spoken/audio sample.
    _run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
        "-protocol_whitelist", "file,pipe", "-i", str(video_path),
        "-map", "0:a:0", "-vn", "-t", str(media["duration"]),
        "-af", "aresample=16000:async=1:first_pts=0", "-ac", "1", "-ar", "16000",
        "-c:a", "pcm_s16le", str(audio_path),
    ], timeout=600)
    try:
        with wave.open(str(audio_path), "rb") as audio:
            if audio.getnframes() <= 0 or audio.getframerate() != 16000 or audio.getnchannels() != 1:
                raise PipelineError("Extracted audio is empty or has an unexpected format")
    except (OSError, wave.Error) as exc:
        raise PipelineError(f"Could not inspect extracted audio: {exc}") from exc
    return media["duration"]


def probe_audio(path):
    """Inspect an audio-only asset without requiring a video stream."""
    try:
        data = json.loads(_run([
            "ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-show_entries",
            "format=duration:stream=codec_type,duration,start_time", "-of", "json", str(path),
        ], timeout=30))
        audio = [stream for stream in data.get("streams", []) if stream.get("codec_type") == "audio"]
        if not audio:
            raise PipelineError("Source media has no audio stream")
        value = audio[0].get("duration")
        if value in (None, "N/A"):
            value = data.get("format", {}).get("duration")
        return {"duration": _seconds(float(value), "Audio duration", positive=True), "has_audio": True}
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        if isinstance(exc, PipelineError):
            raise
        raise PipelineError(f"Could not interpret audio metadata: {exc}") from exc


def _extract_audio_file(source_path, audio_path, source_duration=None):
    duration = probe_audio(source_path)["duration"]
    if source_duration is not None:
        duration = _seconds(source_duration, "Source duration", positive=True)
    _run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
        "-protocol_whitelist", "file,pipe", "-i", str(source_path), "-map", "0:a:0", "-vn", "-t", str(duration),
        "-af", "aresample=16000:async=1:first_pts=0", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(audio_path),
    ], timeout=600)
    with wave.open(str(audio_path), "rb") as audio:
        if audio.getnframes() <= 0 or audio.getframerate() != 16000 or audio.getnchannels() != 1:
            raise PipelineError("Extracted audio is empty or has an unexpected format")
    return duration


def _device_options(device, compute_type):
    if not isinstance(device, str) or device not in {"cpu", "mps"}:
        raise PipelineError("Transcription device must be cpu or explicitly mps (experimental Apple Silicon backend)")
    if not isinstance(compute_type, str) or compute_type not in {"default", "auto", "float32", "float16", "bfloat16", "int16", "int8", "int8_float32", "int8_float16", "int8_bfloat16"}:
        raise PipelineError("Unsupported transcription compute_type")


@lru_cache(maxsize=1)
def _load_model(name, device="cpu", compute_type="int8"):
    _device_options(device, compute_type)
    try:
        from faster_whisper import WhisperModel
        import ctranslate2
    except ImportError as exc:
        raise PipelineError(
            "Local transcription requires faster-whisper. Activate the project environment and run "
            "python -m pip install '.[transcription]'. The first use downloads the selected model."
        ) from exc
    try:
        supported = ctranslate2.get_supported_compute_types(device)
    except (ValueError, RuntimeError) as exc:
        raise PipelineError(f"Transcription device {device} is unavailable in this runtime: {exc}") from exc
    if compute_type not in supported and compute_type not in {"auto", "default"}:
        raise PipelineError(f"Transcription compute_type {compute_type} is unsupported on {device}; supported types: {', '.join(sorted(supported))}")
    return WhisperModel(name, device=device, compute_type=compute_type, cpu_threads=min(4, os.cpu_count() or 1))


def _decode_options(beam_size, temperature, multilingual=False, condition_on_previous_text=True):
    if type(beam_size) is not int or not 1 <= beam_size <= 20:
        raise PipelineError("Transcription beam_size must be an integer from 1 to 20")
    if temperature is not None:
        if type(temperature) not in (int, float) or not math.isfinite(temperature) or not 0 <= temperature <= 1:
            raise PipelineError("Transcription temperature must be from 0 to 1, or None for the library default")
        temperature = float(temperature)
    if type(multilingual) is not bool:
        raise PipelineError("Transcription multilingual must be boolean")
    if type(condition_on_previous_text) is not bool:
        raise PipelineError("Transcription condition_on_previous_text must be boolean")
    return beam_size, temperature, multilingual, condition_on_previous_text


def _transcribe_source(source_path, output_dir, *, model, language, device, compute_type, extract, progress,
                       beam_size=5, temperature=None, multilingual=False, condition_on_previous_text=True):
    source_path = Path(source_path).expanduser().resolve()
    if not source_path.is_file():
        raise PipelineError(f"Source media does not exist: {source_path}")
    if not isinstance(model, str) or not model.strip():
        raise PipelineError("Transcription model must be nonempty")
    if language is not None and (not isinstance(language, str) or not re.fullmatch(r"[a-z]{2,3}", language)):
        raise PipelineError("Transcription language must be a lowercase language code, or omitted for detection")
    _device_options(device, compute_type)
    beam_size, temperature, multilingual, condition_on_previous_text = _decode_options(beam_size, temperature, multilingual, condition_on_previous_text)
    output_dir = Path(output_dir).expanduser().absolute()
    try:
        output_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError as exc:
        raise PipelineError(f"Transcription output directory already exists: {output_dir}") from exc
    audio_path = output_dir / "audio.wav"
    source_duration = extract(source_path, audio_path)
    try:
        recognizer = _load_model(model, device=device, compute_type=compute_type)
        settings = {"language": language, "beam_size": beam_size, "vad_filter": True, "word_timestamps": True,
                    "condition_on_previous_text": condition_on_previous_text}
        if temperature is not None:
            settings["temperature"] = temperature
        if multilingual:
            settings["multilingual"] = True
        segments, info = recognizer.transcribe(str(audio_path), **settings)
        records = []
        last_progress_seconds = 0.0
        for segment in segments:
            if not segment.text.strip():
                continue
            record = {
                # CTranslate2/VAD can return NumPy scalar times. Convert at the
                # provider boundary so strict JSON validation receives built-ins.
                "start": float(segment.start), "end": float(segment.end), "text": segment.text,
                "words": [{"start": float(word.start), "end": float(word.end), "word": word.word,
                           **({"probability": float(word.probability)} if getattr(word, "probability", None) is not None else {})}
                          for word in (segment.words or [])],
            }
            for field in _CONFIDENCE_FIELDS:
                if getattr(segment, field, None) is not None:
                    record[field] = float(getattr(segment, field))
            records.append(record)
            if progress and (record["end"] - last_progress_seconds >= 120 or len(records) % 40 == 0):
                progress({"source_seconds": min(record["end"], source_duration), "source_duration": source_duration,
                          "segment_count": len(records)})
                last_progress_seconds = record["end"]
        metadata = {name: float(getattr(info, name)) for name in ("duration", "duration_after_vad", "language_probability")
                    if getattr(info, name, None) is not None}
        raw_transcript = {
            "schema_version": 1, "status": "unvalidated_diagnostic",
            "model": model, "language": "mixed" if multilingual else info.language, "duration": source_duration,
            "device": device, "compute_type": compute_type,
            "segments": records,
            "recognition_metadata": metadata,
            "multilingual": multilingual,
            "decoding_profile": {"beam_size": beam_size, "temperature": temperature, "multilingual": multilingual,
                                 "initial_language": info.language, "condition_on_previous_text": condition_on_previous_text},
        }
        # Preserve completed ASR before normalization: a bad range must not
        # discard expensive recognition of a long source.
        with (output_dir / "transcript.raw.json").open("x", encoding="utf-8") as handle:
            json.dump(raw_transcript, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
        transcript = validate_transcript(raw_transcript, duration=source_duration)
    except PipelineError:
        raise
    except Exception as exc:
        raise PipelineError(f"Local speech transcription failed: {exc}") from exc
    with (output_dir / "transcript.json").open("x", encoding="utf-8") as handle:
        json.dump(transcript, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
    with (output_dir / "transcript.srt").open("x", encoding="utf-8") as handle:
        handle.write(transcript_srt(transcript))
    return transcript


def transcribe_video(video_path, output_dir, *, model="base", language=None, device="cpu", compute_type="int8", progress=None,
                     beam_size=5, temperature=None, multilingual=False, condition_on_previous_text=True):
    """Transcribe a local video, retaining source timing and diagnostic artifacts."""
    return _transcribe_source(video_path, output_dir, model=model, language=language, device=device,
                              compute_type=compute_type, extract=_extract_audio, progress=progress,
                              beam_size=beam_size, temperature=temperature, multilingual=multilingual,
                              condition_on_previous_text=condition_on_previous_text)


def transcribe_audio(audio_path, output_dir, *, model="small", language=None, device="cpu", compute_type="int8",
                     source_duration=None, progress=None, beam_size=5, temperature=None, multilingual=False,
                     condition_on_previous_text=True):
    """Transcribe compressed audio acquired before the full video is downloaded."""
    def extract(source, destination):
        return _extract_audio_file(source, destination, source_duration=source_duration)
    return _transcribe_source(audio_path, output_dir, model=model, language=language, device=device,
                              compute_type=compute_type, extract=extract, progress=progress,
                              beam_size=beam_size, temperature=temperature, multilingual=multilingual,
                              condition_on_previous_text=condition_on_previous_text)


def refine_audio_range(audio_path, output_dir, *, start, end, source_duration, model="medium", language=None,
                       device="mps", compute_type="float16", progress=None, beam_size=5, temperature=None, multilingual=False,
                       condition_on_previous_text=True):
    """Re-recognize a shortlist range and return timestamps on the full-source clock.

    The caller chooses context padding through start/end. Relative recognition
    and raw diagnostics remain under recognition/; the top-level transcript is
    validated source-absolute speech for merging or boundary review.
    """
    source = Path(audio_path).expanduser().resolve()
    if not source.is_file():
        raise PipelineError(f"Source audio does not exist: {source}")
    start = _seconds(start, "Refinement start")
    end = _seconds(end, "Refinement end", positive=True)
    duration = _seconds(source_duration, "Source duration", positive=True)
    if not start < end <= duration:
        raise PipelineError("Refinement requires 0 <= start < end <= source_duration")
    _decode_options(beam_size, temperature, multilingual, condition_on_previous_text)
    output = Path(output_dir).expanduser().absolute()
    try:
        output.mkdir(parents=True, exist_ok=False)
    except FileExistsError as exc:
        raise PipelineError(f"Refinement output directory already exists: {output}") from exc
    clip = output / "range.wav"
    _run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-n", "-ss", str(start),
        "-protocol_whitelist", "file,pipe", "-i", str(source), "-map", "0:a:0", "-vn", "-t", str(end - start),
        "-af", "aresample=16000:async=1:first_pts=0", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(clip),
    ], timeout=600)
    def report(update):
        if progress:
            progress({**update, "source_seconds": start + update["source_seconds"], "source_duration": duration})
    relative = transcribe_audio(clip, output / "recognition", model=model, language=language, device=device,
                                compute_type=compute_type, source_duration=end - start, progress=report if progress else None,
                                beam_size=beam_size, temperature=temperature, multilingual=multilingual,
                                condition_on_previous_text=condition_on_previous_text)
    shifted = {**relative, "duration": duration, "segments": []}
    for segment in relative["segments"]:
        shifted["segments"].append({**segment, "start": start + segment["start"], "end": start + segment["end"],
                                    "words": [{**word, "start": start + word["start"], "end": start + word["end"]}
                                              for word in segment["words"]]})
    absolute = validate_transcript(shifted, duration=duration)
    absolute["refinement_range"] = {"start": start, "end": end}
    absolute["provenance"] = {"method": "selective_audio_refinement", "source_path": str(source),
                              "relative_transcript_path": str(output / "recognition" / "transcript.json")}
    with (output / "transcript.json").open("x", encoding="utf-8") as handle:
        json.dump(absolute, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
    (output / "transcript.srt").write_text(transcript_srt(absolute), encoding="utf-8")
    return absolute
