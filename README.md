# Clip Pipeline

A project for question-and-answer Reel production, review, and Instagram publishing. **Start a new chat from [START_HERE](docs/START_HERE.md)** and its focused [work-area brief](subprojects/README.md); [CURRENT_STATE](docs/CURRENT_STATE.md) records the latest checked handoff.

YouTube source processing, the review portal, and authorized Instagram publishing are implemented. YouTube Shorts and TikTok publishing remain future work. Older version-specific sections below describe the rendering foundations; use the current operating documents and live service for deployment state.

The [Analytics & Insights subproject](subprojects/analytics-insights/BRIEF.md) keeps a local history of published Reel results and produces reports without reopening Meta. See the [analytics commands and reusable skills](docs/ANALYTICS.md) for syncing, interpretation, and experiment design.

The [Reach Research subproject](subprojects/reach-research/BRIEF.md) connects newly found guidance and original studies to this channel's cached results and actual Reel composition. It preserves source dates, research limitations, and concrete strategy recommendations locally.

The [shared management catalogue](docs/MANAGEMENT_DATA_MODEL.md) links registered insights, article versions and strategy recommendations to accounts, Reels, render versions, publishing jobs and metric snapshots. Browse them in **[Insights & strategy](http://127.0.0.1:8878/#knowledge)** in the existing portal.

The current editing path is the [Q&A Reel pipeline](docs/QA_PIPELINE.md) for any speaker. It defaults to one actual MP4 in the approved `qa-v2-reference` format: a persistent question with optional peach emphasis, focused speaker footage, outlined subtitles, and separate speaker/show/date credit. Its [visual reference](docs/QA_VISUAL_REFERENCE.md) records the inspected composition; crop position is calibrated for each source camera. The separate linked MLX kit remains uninspected.

## Q&A Reel: the default path

```text
YouTube URL → original-language captions first → question/answer candidates
                    ↑ missing/unusable: local ASR          ↓
                 selected-answer check → source video → one reference-format MP4
```

```sh
.venv/bin/python -m clip_pipeline qa run \
  'https://www.youtube.com/watch?v=jgQH_kplVsc' \
  --profile config/profiles/sushant-faultline.json \
  --output-dir output/new-reel
```

The dedicated Q&A path checks creator-provided captions, then original-language automatic captions, before downloading audio. A supplied transcript takes priority. Missing or unusable captions fall back to local recognition; uncertain selected speech can be refined with local context. Model proposals must cite source rows, and code derives their timestamps. Speaker roles and answer completeness remain editorial inferences that need review. The command renders one clip unless a batch is explicitly requested with `--max-clips`.

For a known answer, add `--start`, `--end`, and `--question` together to skip discovery. For a visual revision, use `qa revise RECIPE --output-dir NEW`; it reuses the saved source, transcript, and cut. [The command guide](docs/QA_PIPELINE.md) includes exact-cut and revision examples, reusable camera profiles, review limits, and the distinction between a CLI profile and the [editorial specification](config/qa_reel.example.json).

The generic highlight pipeline is retained below as the separate `run` command. Its scores estimate editorial appeal and are not calibrated probabilities of going viral. Routine Q&A edits use the focused commands above.

## Start locally

The tested environment is Python 3.12, FFmpeg/FFprobe 8.0.1, an available yt-dlp JavaScript runtime such as Node, and local Ollama. Pillow supplies the caption overlay assets. The renderer uses FFmpeg's `reset_sar` filter option, so arbitrary older builds are not established as compatible.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -e '.[pipeline]'
export HF_HOME="$PWD/.cache/huggingface"
.venv/bin/python -m clip_pipeline doctor
```

The project environment and Ollama models already exist on this Mac. On another machine, install the Q&A discovery model with `ollama pull qwen3:8b` and run Ollama. The separate generic highlight workflow uses `qwen2.5:3b` proposals and `qwen3:8b` advisory review. Speech-model weights download on first use; inference runs locally. Initial package/model installation requires network access.

## Review sources and Reels locally

The [local library](docs/LIBRARY_API.md) keeps a SQLite index of source videos, saved candidate counts, distinct Reels, render versions, review statuses, and shared URLs. Start its dashboard with:

```sh
.venv/bin/python -m clip_pipeline library serve
```

Open **http://127.0.0.1:8878/** for local previews and MP4 downloads. Filter Reels by source to keep review focused; the page shows distinct rendered Reel counts separately from render versions. Use **Refresh** after a processing run to update counts and media while retaining the selected source. The page can save a source URL and add or edit shared links. Saving a source records it in the library; processing runs through the [Q&A commands](docs/QA_PIPELINE.md), including discovery-only and reviewed batch workflows.

Imports preserve draft/review status and distinguish a new version from a new source moment. Candidate counts describe saved proposals, not an exhaustive count of good clips. Shared URLs are recorded destinations supplied by the user; the library does not upload media or publish posts. Keep render folders available because the database references their local files.

## General highlight mode

This separate `run` command retains the earlier sentence-based highlight workflow, model review, and fit/blur/stack layouts. Use `qa run` above for the reference-format Q&A product.

```sh
.venv/bin/python -m clip_pipeline run \
  'https://www.youtube.com/watch?v=-_HK2XpmW9A' \
  --output-dir output/youtube-demo \
  --language en --transcribe-start 30 --exclude-range 0:30 \
  --min-seconds 20 --max-seconds 60 --max-clips 3
```

The language and opening-interval settings above are specific to the verified test source. Its opening advertisement is Hindi, while body samples are English. For another video, choose these settings from the actual source rather than copying its ad interval blindly.

Use a new output directory for a new run. To resume an interrupted run, repeat the **same command and options** with `--resume`. Completed artifacts are checked by hash. To change options, use a new output directory: unchanged stages are reused automatically from the shared cache.

The source is a single public recording. Playlists and ongoing/upcoming streams are rejected. Availability/access failures remain explicit errors; the downloader uses no login or browser cookies.

## General highlight options

| Option | Behavior |
| --- | --- |
| `--transcribe-model small` | Default coarse speech model; the earlier `base` pass was less accurate on the first test source |
| `--transcribe-device auto --compute-type auto` | Defaults: choose MPS FP16 on an Apple Silicon runtime advertising support, otherwise CPU INT8; the selected profile is reported |
| `--transcribe-device cpu --compute-type int8` | Explicit CPU profile |
| `--transcribe-device mps --compute-type float16` | Explicit experimental Apple Silicon backend; verified locally with CTranslate2 4.9.1 |
| `--beam-size 1 --temperature 0` | Default coarse decoding profile, avoiding repeated fallback sampling |
| `--language en` | Force one speech language; omit for per-chunk multilingual recognition |
| `--single-language` | Disable the default per-chunk language detection |
| `--transcribe-start 30` | Skip a verified unwanted opening while preserving the original source clock |
| `--carry-context` | Opt into decoder history between chunks; the default resets it to limit repeated-prompt contamination |
| `--exclude-range 0:30` | Exclude a confirmed ad/unwanted interval, in source seconds; repeat for more intervals |
| `--llm-model qwen2.5:3b` | Default local proposal/ranking model |
| `--refine-model medium` | Default higher-accuracy transcription for shortlisted ranges, with up to eight seconds of context on each side |
| `--no-refine` | Disable shortlisted speech refinement |
| `--review-model qwen3:8b` | Default separate advisory context-review model; `--review-model ''` disables it |
| `--layout blur` | Default: fit the source picture over a blurred portrait background |
| `--layout fit` | Preserve the source picture with black padding |
| `--layout stack` | Static top/bottom layout for a source with two horizontally arranged interview panels |
| `--no-burn-captions` | Keep caption assets and SRTs without burning captions into the video |
| `--no-normalize-audio` | Disable the default FFmpeg loudness-normalization filter |
| `--cache-dir /absolute/cache` | Change the shared cache location; default `.cache/clip_pipeline` under the working directory |
| `--no-cache` | Disable shared cache reads/writes and window checkpoints |
| `--video-first` | Acquire the whole video before analysis instead of using audio-first ingestion |
| `--source-file /absolute/video.mkv` | Use an existing local copy for the supplied original URL |
| `--transcript /absolute/transcript.json` | Import a normalized, timestamped transcript |
| `--max-source-duration 7200` | Default maximum source duration: two hours |
| `--max-height 1080` | Maximum acquired video height |
| `--selector heuristic` | Explicit basic lexical diagnostic ranking; it does not verify semantic completeness |
| `--rights-status permission --rights-evidence 'reference'` | Record an actual source permission reference |

The test source begins with a Hindi investment promotion before the English main report. Its successful source profile uses English reporting, resets decoder history, and excludes the verified opening interval. The source title supplies untrusted topic context, and known ad intervals are excluded explicitly. This is not a universal ad detector or a ban on financial education. Completed results, profiling limitations, and measured timings are recorded in [v0.3 verification](docs/VERIFICATION_V03.md).

## General highlight caching and progress

- Downloads are reused independently of transcript, ranking, and render settings.
- Transcription identity includes the audio fingerprint, model, language/device, and decoding profile.
- Ranking includes the transcript, implementation/prompt, model, clip rules, source-title context, and explicit exclusions.
- Every completed ranking window—including a valid empty result—is checkpointed immediately. Valid editorial rejection does not trigger another model request; malformed/schema/source-ID failures retain one bounded retry.
- Refinement and review have their own keys. Rendering identity includes the video, selected ranges/text, caption content, layout, implementation, font, and encoder identity; runtime token/timing metrics do not invalidate identical media.
- `run.json` reports measured stage elapsed times, active stages, progress, failures, and cache use. Selection separates current request counts from cached computation metrics.

Caches contain media and diagnostic artifacts. Interrupted attempts are retained in unique directories rather than overwriting earlier files. The speech recognizer reuses its latest model within a process; separate CLI commands are not a persistent worker service.

## General highlight outputs

```text
output/youtube-demo/
  run.json                    # Configuration, source references, timings/cache/error state
  transcription/transcript.json
  transcription/transcript.srt # Full-source speech timestamps
  selection.json              # Original ranked proposals, evidence, window metrics
  refinements/clip-....json    # Higher-accuracy source-timed shortlist transcripts
  review.json                 # Advisory context/coherence assessments
  final_selection.json        # Refined text, proposal score basis, review labels
  job.json                    # Current renderer input, including cache-hit runs
  captions/                   # Grouped ASS/SRT and transparent PNG overlay timelines
  clips/clip-....mp4           # 1080 × 1920 H.264/AAC drafts
  clips/clip-....srt           # Grouped clip-relative subtitle sidecars
  clips/manifest.json
```

Downloaded audio/video, raw recognition diagnostics, and reusable stage results live under `.cache/clip_pipeline` by default. Caption/render retry directories may have numeric suffixes. Captions are grouped from timed words for short readable blocks, burned through a Pillow-generated PNG timeline that also works with FFmpeg builds lacking libass. ASS and SRT files are supplied as sidecars. Segment-only imported transcripts use explicitly estimated word timing for captions.

After selective refinement, recognizable opening/closing words can snap cut boundaries to their refined source timestamps within two seconds, while retaining the proposal range, duration limits, and non-overlap. The original proposal score and the later refined text/review remain separate.

The source picture is retained in the default blur layout. The stack preset is a fixed interview layout; neither preset performs face detection or active-speaker tracking. Audio normalization is a filter preset, not a measured two-pass mastering workflow.

Sources without recorded reuse evidence remain `unverified`. Local draft analysis/rendering can proceed with that status. Ownership/license/permission metadata records the supplied assertion; it does not independently verify scope. No publishing requests are made by this workflow.

## Explicit local clipping

The original timestamp-job commands remain available. Copy `examples/job.json`, set the local source path and actual source metadata, and choose ranges within the video's duration. Paths resolve relative to the job file. These commands do not acquire, transcribe, or rank the source.

```sh
.venv/bin/python -m clip_pipeline plan examples/job.json
.venv/bin/python -m clip_pipeline render examples/job.json --output-dir output/manual-run
```

Legacy jobs retain their fit-and-padding defaults unless render options are supplied.

## Verification and project documents

The separate [Abhijit fan-page brief and ordered Reel shortlist](docs/ABHIJIT_FAN_PAGE_BRIEF.md) records the user's handoff, visual reference, and requirements for that format.

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m pip check
```

Unit tests mock external downloads and model calls. Live-source checks are recorded separately; timings from different profiles or cached runs should not be treated as equivalent cold-run benchmarks.

- [Project scope and milestones](docs/PROJECT_PLAN.md)
- [Focused Q&A command guide](docs/QA_PIPELINE.md)
- [Pipeline architecture](docs/ARCHITECTURE.md)
- [Current YouTube workflow and upstream references](docs/YOUTUBE_WORKFLOW.md)
- [Historical v0.2 verification](docs/VERIFICATION.md)
- [Completed v0.3 source test and timings](docs/VERIFICATION_V03.md)
- [Platform feasibility](docs/PLATFORM_FEASIBILITY.md)
- [Draft publication policy](config/pipeline.example.json)

Instagram publishing, scheduled delivery, and the managed background worker are implemented; see [publishing and recovery](docs/INSTAGRAM_PUBLISHING.md) and the [current architecture](docs/ARCHITECTURE.md). [Local analytics](docs/ANALYTICS.md) preserves append-only Reel metric history and supports offline reports. Continuous source intake/processing, active-speaker tracking, visual engagement scoring, a human-reviewed evaluation set, automated learning from post-performance analytics, and YouTube Shorts/TikTok publishing adapters remain future work. The [example publication policy](config/pipeline.example.json) is a design document; use [START_HERE](docs/START_HERE.md) and the operating guides for current runtime behavior and publication gates.
