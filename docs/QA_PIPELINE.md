# Run the Q&A Reel pipeline

The dedicated Q&A commands turn an interview into the approved `qa-v2-reference` composition: one persistent question, original answer footage and voice, outlined subtitles, and separate speaker/source credits. A routine run defaults to **one rendered 1080 × 1920 MP4** with the user-accepted **`dominant-v1`** question layout: at most two complete-word lines, starting at 88px and never below72px. The composition remains `qa-v2-reference`; see [DEC-0005](decisions/0005-dominant-question-layout.md). The generic `run` command remains a separate highlight workflow.

## Choose one path

| Request | Command | Work performed |
| --- | --- | --- |
| Find an answer in a new interview | `qa run URL --profile PROFILE --output-dir NEW` | Captions first, source-aligned Q&A discovery, selected-answer refinement when enabled, video acquisition, one render |
| Render a known moment | Add `--start`, `--end`, and `--question` together | Reuse the source/transcript; skip discovery; use the supplied cut and render |
| Change an existing Reel | `qa revise RECIPE --output-dir NEW` | Reload its saved source, transcript, cut, and style; apply requested changes and render again |
| Assess sources without rendering | Add `--discover-only` to `qa run` | Save source-aligned candidates; no full video acquisition or render |
| Render an explicitly reviewed batch | `qa batch MANIFEST --output-dir NEW` | Reuse local sources, verify selected neighborhoods, render and register each result; no discovery or downloads |

Use a fresh output directory for each run or revision. Shared cached artifacts are reusable across different output directories.

## New interview: one command

```sh
.venv/bin/python -m clip_pipeline qa run \
  'https://www.youtube.com/watch?v=jgQH_kplVsc' \
  --profile config/profiles/sushant-faultline.json \
  --output-dir output/new-reel
```

The saved profile supplies the answer speaker, show/publisher, language, and calibrated camera crop. It does not fix an episode's date. For a newly retrieved source, the workflow can use YouTube publication metadata with the label **Published**. Use `interview_date` only when the interview date is known. If working from a local file without retrieved date metadata, provide an episode-specific profile with an ISO `publication_date` or `interview_date` rather than copying one episode's date into a reusable camera profile.

The workflow checks original-language YouTube captions before downloading audio: creator-provided captions take priority over automatic captions, and an explicitly supplied `--transcript` takes priority over retrieval. Caption provenance and timing quality remain recorded. If captions are missing or unusable, local ASR supplies the source transcript. By default, discovery mode refines only the selected answer's neighborhood with local context. When source captions exist, their wording stays primary: exact matches borrow ASR timing, unmatched caption words receive explicitly interpolated timing, and recognition-only words do not replace the captions. Video is acquired for rendering and reused when cached or supplied with `--source-file`.

Discovery looks for **a question followed by a coherent answer**. Code groups source speaker turns into question/answer pairs and provides source-derived ending choices. The local model chooses an ending and a short question; code supplies the actual source words and timestamps. Qualification choices must remain inside the retained answer, and an immediately following qualifying sentence extends the cut when it fits the duration budget. Speaker roles are inferred from turn markers, the profile, and transcript context, without acoustic speaker identification. Captions without turn markers use weaker question-adjacency inference and retain that warning. Default discovery uses the installed `qwen3:8b` through local Ollama. It does not establish factual accuracy or predict views.

The default is one clip. `--max-clips N` requests a batch. `--max-seconds 60` bounds discovered answers; choose a larger value when a complete answer needs it. Complete short answers are allowed without padding to the generic pipeline's 20-second minimum.

## Known moment: skip discovery

The Sushant example has a checked local cut and corrected transcript. Reuse those assets when repeating that edit:

```sh
.venv/bin/python -m clip_pipeline qa run \
  'https://www.youtube.com/watch?v=jgQH_kplVsc' \
  --profile config/profiles/sushant-faultline.json \
  --output-dir output/iran-exact-new \
  --source-file output/source-jgQH_kplVsc/video/source.mkv \
  --transcript output/source-jgQH_kplVsc/iran-corrected-transcript.json \
  --start 18:51.80 --end 19:36.04 \
  --question 'Is Iran China’s new Pakistan?' \
  --highlight-phrase 'new Pakistan' \
  --no-refine
```

Times accept seconds, `MM:SS`, or `HH:MM:SS`, including fractional seconds, and refer to the original source clock. Supply `--start`, `--end`, and `--question` together. Exact mode retains these supplied boundaries and does not run automatic discovery or medium-model refinement. It trusts the supplied or retrieved transcript; inspect and correct uncertain words before rendering. The example's `--no-refine` makes that intent explicit.

If an exact moment has no supplied transcript or usable captions, ASR runs only around the supplied range, with context. It does not recognize the whole interview to rediscover an answer that is already selected.

## Revise a finished Reel

```sh
.venv/bin/python -m clip_pipeline qa revise \
  output/jgQH_kplVsc-qa-02-reference/recipe.json \
  --output-dir output/iran-revised-new \
  --question 'Is Iran China’s new Pakistan?' \
  --highlight-phrase 'new Pakistan'
```

Revision reuses the saved source, transcript, and cut. Visual changes do not trigger discovery, downloading, or speech recognition. Available overrides are `--question-layout`, `--question`, `--highlight-phrase`, `--crop`, `--speaker`, `--credit`, `--transcript`, `--start`, and `--end`. Use `--transcript` for a corrected timestamped transcript; changing a boundary requires subtitle data covering the newly included speech. A highlight phrase must occur in the displayed question; use an empty `--highlight-phrase ''` to remove emphasis.

`--question-layout dominant-v1` intentionally applies the larger accepted question to a saved recipe. Without an override, revision keeps the saved top-level layout; a recipe missing that field uses `legacy-single-v1` so earlier renders keep their typography. New runs resolve explicit CLI/API choice, then `profile.question_layout`, then `dominant-v1`. Existing profiles with `template_version: qa-v2-reference` remain valid. Unknown question layouts fail.

The dominant layout keeps a single short question on one line when it fits; otherwise it uses balanced word-boundary wrapping into two lines. It measures glyph bounds at 88px, reducing by 2px only if needed to 72px. Unfit text fails with a shorter-question request; it is never truncated, rewritten, split inside a word or made tiny. One explicit newline in `--question` fixes the two-line break (for example in zsh: `--question $'Why can’t India\ncut China out?'`). Whitespace is normalized for exact phrase matching, preserving words and punctuation. An emphasis phrase can cross the line break; punctuation is colored only when explicitly part of the phrase.


## Reviewed batches and the source library

Use a batch manifest after editorial review, rather than running discovery again for each cut:

```sh
.venv/bin/python -m clip_pipeline qa batch \
  output/batch-2026-11-26/production-manifest.json \
  --output-dir output/reviewed-batch
```

The JSON manifest has `schema_version: 1`, a `sources` object keyed by YouTube ID, and a `clips` array. Each source supplies `url`, `video_path`, `transcript_path`, and `profile_path`. Each clip supplies a unique safe `id`, `video_id`, short `question`, `start`, `end`, and verbatim `opening_quote`/`closing_quote`. Optional fields include `highlight_phrase`, `essential_qualifications`, `speaker_name`, `crop`, and `profile_overrides`. Paths may be absolute or relative to the manifest. `max_seconds` defaults to 75.

The batch runs sequentially to fit the 16 GB Mac. It reuses one loaded recognition model and the shared artifact cache, recognizes only each selected neighborhood plus eight seconds on either side, and anchors boundaries to source words. Caption inputs keep YouTube wording with locally refined timing; older ASR inputs use the selected neighborhood's medium-model text. A missing opening or ending anchor holds that cut and continues with the remaining jobs. This is a timing check against recognition output, not a claim that someone listened to the recording. Native camera reaction cutaways remain in the footage; the static crop does not replace them.

`batch.json` is checkpointed after every result and records rendered, held, and failed jobs. Add `--resume` after an interruption. Completed files must still match their recorded hashes and job inputs; unchanged completed jobs are skipped. A resumed manifest can append additional jobs. Use a new output for changed completed jobs, or use `qa revise` on their recipes. Each rendered Reel has the normal recipe, source/transcript provenance, decode checks, and actual sample frames.

Q&A CLI runs register their results in `data/reel-library.sqlite3` by default. Set `--library-db PATH` or `--no-library` on `run`, `revise`, or `batch` as needed. Start the local review page and API with:

```sh
.venv/bin/python -m clip_pipeline library serve --port 8878
```

Open http://127.0.0.1:8878/ to see source status, distinct Reel counts, versions, previews/downloads, and editable shared links. Rendering does not create a public link or publish a Reel. Save a real Drive, Instagram, YouTube, or other destination URL when available. See [LIBRARY_API.md](LIBRARY_API.md) for endpoints, counting rules, and import commands.

## Calibrate a source camera once

Copy [the interview profile](../config/profiles/interview.example.json), fill in its speaker, show/publisher, and language, then calibrate `crop` from actual source frames. Alternatively, begin with `--speaker 'Guest name'` and supply a crop override. A profile's `crop` is a normalized rectangle:

```json
{"x": 0.32, "y": 0.02, "width": 0.484, "height": 0.98}
```

The rectangle is relative to the original video. The renderer fills the template's video region from it. `--crop 0.32,0.02,0.484,0.98` overrides the profile. `--speaker` overrides its `speaker_name`. The saved [Sushant profile](../config/profiles/sushant-faultline.json) is calibrated for the supplied camera; it is not a universal face location. Recheck a different camera angle, movement, or cutaway. An omitted crop is a whole-frame fallback, not automatic speaker framing.

The renderer defaults to one static crop. For a known split-screen-to-closeup transition, an optional `--crop-schedule FILE` supplies manually mapped positions, for example `[{"start":541.777,"x":0,"y":0.02},{"start":551.04,"x":0.25,"y":0.02}]`. `start` is on the original source clock; width and height stay fixed from `crop`. A recipe saves the schedule, and `qa revise --crop-schedule FILE` changes framing without download, discovery, or recognition. An empty JSON array clears a saved schedule. This does not detect faces, identify active speakers, or automatically map source edits. Native full-camera host reactions remain in the source footage. The composition is fixed by the inspected [visual reference](QA_VISUAL_REFERENCE.md); the source-specific framing still needs visual review. The separate [Q&A editorial specification](../config/qa_reel.example.json) documents the desired edit and template, while files in `config/profiles/` are actual reusable CLI inputs.

## Outputs and review

Useful run options include `--source-file`, `--transcript`, `--language`, `--cache-dir`, `--llm-model`, `--ollama-url`, `--no-refine`, `--max-clips`, and `--max-seconds`. Run `.venv/bin/python -m clip_pipeline qa run --help` or `qa revise --help` for the complete interface.

```text
output/new-reel/
  run.json                         # Mode, source, stage timings, cache/error state
  source.json
  transcription/transcript.json
  shortlist.json                   # Source-aligned candidates or exact-mode record
  clips/qa-001-transcript/          # Transcript saved for a repeatable revision
  clips/qa-001/
    reel.mp4                       # Actual 1080 × 1920 H.264/AAC draft
    captions.srt
    manifest.json
    recipe.json
    qa.json                        # Decode checks and review flags
    qa-frame-1.jpg                  # Beginning, middle, end sample frames
    qa-frame-2.jpg
    qa-frame-3.jpg
    qa-contact-sheet.jpg
```

The JSON command result identifies the generated files. The recipe retains source/transcript paths and hashes, exact cut, question, crop, speaker, credits, highlight, rights status, composition template version, explicit question layout, and resolved question lines/font/glyph bounds. Reports record caption provenance, recognition fallbacks, cache use, and failures. Rendering checks dimensions/codecs/duration and decodes the output, then saves actual frames for inspection.

Source row alignment prevents invented timestamps; it does not guarantee that an inferred question/answer pairing or qualification judgment is correct. Captions may lack measured word offsets; derived timings remain estimates. Before delivering a new Reel, inspect the original answer and surrounding context, listen to uncertain subtitle words and cut boundaries, and inspect rendered frames for the persistent question, complete speaker framing, subtitles, and credit. Preserve the speaker's assessments as their views rather than restating them as established geopolitical facts.

Output reports deliberately retain `needs_visual_review`. An encode, full decode, and contact sheet do not establish that someone listened to the audio or inspected the footage. These commands create local drafts and make no publishing requests. Keep the source's recorded reuse status with the recipe; a technical success does not establish publisher permission.

## Verification scope

The CLI routing/validation tests cover defaults, source-clock parsing, input reuse, profile overrides, revision-only dispatch, incomplete exact-cut flags, malformed crop/profile rejection, machine-readable errors, and interrupted runs. Run them with:

```sh
.venv/bin/python -m unittest discover -s tests -p test_qa_cli.py -v
```

These unit tests validate the command boundary without downloading media or invoking models. The current full suite has **220 passing tests**, including reviewed-batch resumability and the persistent library API. Real automatic, exact-cut, and revision commands have also produced decoded MP4s; timings, review corrections, and their practical limits are recorded in [QA_PIPELINE_VERIFICATION.md](QA_PIPELINE_VERIFICATION.md). An automatic draft still requires editorial and visual review.
