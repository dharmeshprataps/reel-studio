import argparse
import json
import math
import sys
from pathlib import Path

from .pipeline import PipelineError, doctor, plan, render


def _source_time(value):
    """Accept seconds, MM:SS or HH:MM:SS without changing the source clock."""
    try:
        parts = str(value).split(":")
        if not 1 <= len(parts) <= 3:
            raise ValueError
        numbers = [float(part) for part in parts]
        if any(not math.isfinite(n) or n < 0 for n in numbers) or any(n >= 60 for n in numbers[1:]):
            raise ValueError
        return sum(number * 60 ** index for index, number in enumerate(reversed(numbers)))
    except (ValueError, TypeError) as exc:
        raise argparse.ArgumentTypeError("Use nonnegative seconds, MM:SS or HH:MM:SS") from exc


def _source_crop(value):
    try:
        values = [float(part.strip()) for part in value.split(",")]
        if len(values) != 4 or any(not math.isfinite(n) for n in values):
            raise ValueError
        x, y, width, height = values
        if x < 0 or y < 0 or width <= 0 or height <= 0 or x + width > 1 + 1e-9 or y + height > 1 + 1e-9:
            raise ValueError
        return dict(zip(("x", "y", "width", "height"), values))
    except (ValueError, AttributeError) as exc:
        raise argparse.ArgumentTypeError("Use normalized x,y,width,height inside the source frame, for example 0.32,0.02,0.484,0.98") from exc


def _qa_profile(path, speaker=None, crop=None):
    if path:
        try:
            profile = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise PipelineError(f"Could not read Q&A profile: {exc}") from exc
        if not isinstance(profile, dict):
            raise PipelineError("Q&A profile must be a JSON object")
    else:
        profile = {"schema_version": 1}
    if speaker is not None:
        profile["speaker_name"] = speaker
    if crop is not None:
        profile["crop"] = crop
    if not isinstance(profile.get("speaker_name"), str) or not profile["speaker_name"].strip():
        raise PipelineError("Provide --profile with speaker_name, or use --speaker for a new source")
    profile.setdefault("rights", {"status": "unverified", "evidence": "Permission to repost has not been recorded."})
    return profile


def _progress(stage, message):
    print(f"[{stage}] {message}", file=sys.stderr, flush=True)


def _qa_crop_schedule(path):
    if path is None:
        return None
    try:
        value = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PipelineError(f"Could not read camera crop schedule: {exc}") from exc
    if not isinstance(value, list):
        raise PipelineError("Camera crop schedule must be a JSON array")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description="Create question-and-answer Reels from YouTube captions using the saved reference template.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="Check installed FFmpeg and ffprobe")
    plan_parser = commands.add_parser("plan", help="Validate a job and print its render plan")
    plan_parser.add_argument("job")
    render_parser = commands.add_parser("render", help="Render clips into a new local output directory")
    render_parser.add_argument("job")
    render_parser.add_argument("--output-dir", required=True)
    qa_parser = commands.add_parser("qa", help="Create or revise Reels in the reference-based Q&A format")
    qa_commands = qa_parser.add_subparsers(dest="qa_command", required=True)
    qa_run = qa_commands.add_parser("run", help="YouTube captions → complete question/answer → reference-styled MP4")
    qa_run.add_argument("url")
    qa_run.add_argument("--output-dir", required=True)
    qa_run.add_argument("--profile", help="Reusable source-camera JSON profile with speaker name, crop and credits")
    qa_run.add_argument("--speaker", help="Answer speaker; overrides the profile name")
    qa_run.add_argument("--crop", type=_source_crop, metavar="X,Y,WIDTH,HEIGHT", help="Normalized source crop; overrides the camera profile")
    qa_run.add_argument("--crop-schedule", help="JSON array of manual camera positions: source-clock start, normalized x/y; fixed crop size")
    qa_run.add_argument("--source-file", help="Reuse an existing local video")
    qa_run.add_argument("--transcript", help="Reuse timestamped transcript JSON instead of retrieving or recognizing speech")
    qa_run.add_argument("--start", type=_source_time, help="Known answer start: seconds or MM:SS; requires --end and --question")
    qa_run.add_argument("--end", type=_source_time, help="Known answer end: seconds or MM:SS")
    qa_run.add_argument("--question", help="Known on-screen question; with --start and --end skips discovery")
    from .qa_reel import QUESTION_LAYOUTS
    qa_run.add_argument("--question-layout", choices=QUESTION_LAYOUTS, help="Question typography version; defaults to profile or dominant-v1")
    qa_run.add_argument("--highlight-phrase", help="Exact phrase in the question to color peach")
    qa_run.add_argument("--max-clips", type=int, default=1, help="Number of drafts to render; default one")
    qa_run.add_argument("--max-seconds", type=float, default=60, help="Maximum discovered answer duration; complete shorter answers are allowed")
    qa_run.add_argument("--llm-model", default="qwen3:8b")
    qa_run.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    qa_run.add_argument("--language", help="Source speech language; otherwise use the profile/source language")
    qa_run.add_argument("--cache-dir", help="Shared content-checked stage cache")
    qa_run.add_argument("--no-refine", action="store_true", help="Skip selected-neighborhood speech verification when captions are already trusted")
    qa_run.add_argument("--discover-only", action="store_true", help="Save the Q&A shortlist without downloading video or rendering")
    qa_run.add_argument("--library-db", default="data/reel-library.sqlite3", help="Persistent source/Reel tracking database")
    qa_run.add_argument("--no-library", action="store_true", help="Skip database registration for this run")
    qa_revise = qa_commands.add_parser("revise", help="Re-render a saved recipe without discovery, downloads or recognition")
    qa_revise.add_argument("recipe")
    qa_revise.add_argument("--output-dir", required=True)
    qa_revise.add_argument("--question")
    qa_revise.add_argument("--highlight-phrase")
    qa_revise.add_argument("--question-layout", choices=QUESTION_LAYOUTS, help="Override saved typography; missing old recipe versions retain legacy-single-v1")
    qa_revise.add_argument("--crop", type=_source_crop, metavar="X,Y,WIDTH,HEIGHT")
    qa_revise.add_argument("--crop-schedule", help="JSON camera-position schedule; [] clears a saved schedule")
    qa_revise.add_argument("--speaker", help="Bold speaker-name footer")
    qa_revise.add_argument("--credit", help="Smaller publisher/show/date line")
    qa_revise.add_argument("--transcript", help="Corrected timestamped transcript JSON")
    qa_revise.add_argument("--start", type=_source_time)
    qa_revise.add_argument("--end", type=_source_time)
    qa_revise.add_argument("--library-db", default="data/reel-library.sqlite3")
    qa_revise.add_argument("--no-library", action="store_true")
    qa_batch = qa_commands.add_parser("batch", help="Verify and render a reviewed manifest using cached local sources")
    qa_batch.add_argument("manifest")
    qa_batch.add_argument("--output-dir", required=True)
    qa_batch.add_argument("--resume", action="store_true")
    qa_batch.add_argument("--library-db", default="data/reel-library.sqlite3")
    qa_batch.add_argument("--no-library", action="store_true")
    library_parser = commands.add_parser("library", help="Track source videos, Reels, versions and shared links")
    library_commands = library_parser.add_subparsers(dest="library_command", required=True)
    library_serve = library_commands.add_parser("serve", help="Run the local library API and review page")
    library_serve.add_argument("--db", default="data/reel-library.sqlite3")
    library_serve.add_argument("--host", choices=["127.0.0.1", "localhost"], default="127.0.0.1")
    library_serve.add_argument("--port", type=int, default=8878)
    library_import = library_commands.add_parser("import", help="Register a completed/discovered run or a saved recipe")
    library_import.add_argument("path")
    library_import.add_argument("--db", default="data/reel-library.sqlite3")
    library_videos = library_commands.add_parser("videos", help="List source videos and distinct Reel counts")
    library_videos.add_argument("--db", default="data/reel-library.sqlite3")
    library_reels = library_commands.add_parser("reels", help="List Reels and shared links")
    library_reels.add_argument("--db", default="data/reel-library.sqlite3")
    library_reels.add_argument("--video-id", type=int)
    library_link = library_commands.add_parser("link", help="Save a published/cloud share URL for a Reel")
    library_link.add_argument("reel_id", type=int)
    library_link.add_argument("url")
    library_link.add_argument("--provider")
    library_link.add_argument("--label")
    library_link.add_argument("--db", default="data/reel-library.sqlite3")
    run_parser = commands.add_parser("run", help="YouTube URL to timestamped transcript, ranked moments and rendered clips")
    run_parser.add_argument("url")
    run_parser.add_argument("--output-dir", required=True)
    run_parser.add_argument("--source-file", help="Use an existing local video for this source URL instead of downloading again")
    run_parser.add_argument("--transcript", help="Reuse a normalized timestamped transcript JSON")
    run_parser.add_argument("--transcribe-model", default="small")
    run_parser.add_argument("--transcribe-device", choices=["auto", "cpu", "mps"], default="auto")
    run_parser.add_argument("--compute-type", choices=["auto", "int8", "float16", "float32"], default="auto")
    run_parser.add_argument("--language", help="Speech language code; omit to detect")
    run_parser.add_argument("--selector", choices=["ollama", "heuristic"], default="ollama")
    run_parser.add_argument("--llm-model", default="qwen2.5:3b")
    run_parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    run_parser.add_argument("--min-seconds", type=float, default=20)
    run_parser.add_argument("--max-seconds", type=float, default=60)
    run_parser.add_argument("--max-clips", type=int, default=3)
    run_parser.add_argument("--max-source-duration", type=float, default=7200)
    run_parser.add_argument("--max-height", type=int, default=1080)
    run_parser.add_argument("--rights-status", choices=["owned", "licensed", "permission", "unverified"], default="unverified")
    run_parser.add_argument("--rights-evidence")
    run_parser.add_argument("--targets", nargs="+", choices=["youtube", "instagram", "tiktok"], default=["youtube", "instagram", "tiktok"])
    run_parser.add_argument("--resume", action="store_true")
    run_parser.add_argument("--video-first", action="store_true", help="Download full video before analysis instead of compressed audio")
    run_parser.add_argument("--cache-dir", help="Shared, content-checked cache for independent stages")
    run_parser.add_argument("--no-cache", action="store_true")
    run_parser.add_argument("--no-refine", action="store_true", help="Skip more accurate transcription of shortlisted excerpts")
    run_parser.add_argument("--refine-model", default="medium")
    run_parser.add_argument("--review-model", default="qwen3:8b", help="Separate local editorial review model; empty string disables")
    run_parser.add_argument("--layout", choices=["fit", "blur", "stack"], default="blur")
    run_parser.add_argument("--no-burn-captions", action="store_true")
    run_parser.add_argument("--no-normalize-audio", action="store_true")
    run_parser.add_argument("--beam-size", type=int, default=1, help="Fast coarse speech-decoding beam width")
    run_parser.add_argument("--temperature", type=float, default=0.0, help="Deterministic coarse decoding avoids repeated fallback sampling")
    run_parser.add_argument("--single-language", action="store_true", help="Disable per-chunk language detection")
    run_parser.add_argument("--exclude-range", action="append", default=[], metavar="START:END", help="Exclude a known ad or unwanted source interval, in seconds")
    run_parser.add_argument("--transcribe-start", type=float, default=0.0, help="Skip a verified unwanted opening while keeping original source timestamps")
    run_parser.add_argument("--carry-context", action="store_true", help="Carry speech decoder history between chunks; disabled by default to limit repetition")
    args = parser.parse_args(argv)
    try:
        if args.command == "doctor":
            from .workflow import environment_status
            result = environment_status()
            code = 0 if result["ready"] else 1
        elif args.command == "plan":
            result = plan(args.job)
            code = 0
        elif args.command == "render":
            result = render(args.job, args.output_dir)
            code = 0 if result["status"] == "rendered" else 1
        elif args.command == "qa":
            from .qa_workflow import revise_qa_reel, run_qa_pipeline
            if args.qa_command == "run":
                exact = (args.start is not None, args.end is not None, args.question is not None)
                if any(exact) and not all(exact):
                    raise PipelineError("Known-moment mode requires --start, --end and --question together")
                if all(exact) and args.end <= args.start:
                    raise PipelineError("--end must be later than --start")
                profile = _qa_profile(args.profile, args.speaker, args.crop)
                result = run_qa_pipeline(args.url, args.output_dir, profile=profile, source_file=args.source_file,
                    transcript_path=args.transcript, start=args.start, end=args.end, question=args.question,
                    highlight_phrase=args.highlight_phrase, question_layout=args.question_layout, max_clips=args.max_clips, max_seconds=args.max_seconds,
                    model=args.llm_model, ollama_url=args.ollama_url, language=args.language,
                    cache_dir=args.cache_dir, refine=not args.no_refine, progress=_progress,
                    discover_only=args.discover_only, library_db=None if args.no_library else args.library_db,
                    crop_schedule=_qa_crop_schedule(args.crop_schedule))
            elif args.qa_command == "batch":
                from .qa_batch import render_reviewed_batch
                result = render_reviewed_batch(args.manifest, args.output_dir, resume=args.resume,
                    library_db=None if args.no_library else args.library_db, progress=_progress)
            else:
                result = revise_qa_reel(args.recipe, args.output_dir, question=args.question,
                    highlight_phrase=args.highlight_phrase, question_layout=args.question_layout, crop=args.crop, speaker_name=args.speaker,
                    credit=args.credit, transcript_path=args.transcript, start=args.start, end=args.end, progress=_progress,
                    library_db=None if args.no_library else args.library_db,
                    crop_schedule=_qa_crop_schedule(args.crop_schedule))
            code = 0
        elif args.command == "library":
            from .library import LibraryStore
            store = LibraryStore(args.db)
            if args.library_command == "serve":
                from .library_server import serve_library
                serve_library(args.db, host=args.host, port=args.port)
                return 0
            elif args.library_command == "import":
                result = store.import_run(args.path)
            elif args.library_command == "videos":
                result = store.list_videos()
            elif args.library_command == "reels":
                result = store.list_reels(video_id=args.video_id)
            else:
                result = store.add_shared_link(args.reel_id, args.url, provider=args.provider, label=args.label)
            code = 0
        else:
            from .workflow import run_pipeline
            excluded_ranges = []
            for specification in args.exclude_range:
                try:
                    start, end = map(float, specification.split(":"))
                except (ValueError, TypeError) as exc:
                    raise PipelineError("--exclude-range must be START:END in seconds") from exc
                excluded_ranges.append({"start": start, "end": end, "reason": "Configured source exclusion"})
            result = run_pipeline(args.url, args.output_dir, source_file=args.source_file, transcript_path=args.transcript,
                                  transcribe_model=args.transcribe_model, language=args.language, selector=args.selector,
                                  transcribe_device=args.transcribe_device, compute_type=args.compute_type,
                                  llm_model=args.llm_model, ollama_url=args.ollama_url, min_seconds=args.min_seconds,
                                  max_seconds=args.max_seconds, max_clips=args.max_clips, max_source_duration=args.max_source_duration,
                                  max_height=args.max_height, rights_status=args.rights_status, rights_evidence=args.rights_evidence,
                                  targets=args.targets, resume=args.resume, progress=_progress, audio_first=not args.video_first,
                                  cache_dir=args.cache_dir, use_cache=not args.no_cache, refine=not args.no_refine,
                                  refine_model=args.refine_model, review_model=args.review_model, layout=args.layout,
                                  burn_captions=not args.no_burn_captions, normalize_audio=not args.no_normalize_audio,
                                  beam_size=args.beam_size, temperature=args.temperature, multilingual=not args.single_language,
                                  excluded_ranges=excluded_ranges, transcribe_start=args.transcribe_start,
                                  condition_on_previous_text=args.carry_context)
            code = 0
        print(json.dumps(result, indent=2, allow_nan=False))
        return code
    except KeyboardInterrupt:
        print(json.dumps({"status": "interrupted", "error": "Run interrupted. Completed cached stages remain available for a new run."}), file=sys.stderr)
        return 130
    except (PipelineError, OSError, ValueError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}), file=sys.stderr)
        return 1
