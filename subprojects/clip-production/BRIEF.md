# Reel Studio — Clip Production

## Purpose

Turn a user-supplied YouTube interview or a saved source moment into a faithful question-and-answer MP4. Support any speaker and reuse the calibrated visual template.

## Read first

Read root `AGENTS.md`, `docs/START_HERE.md`, `docs/CURRENT_STATE.md`, `docs/QA_REEL_WORKFLOW.md`, `docs/QA_PIPELINE.md`, and `docs/QA_VISUAL_REFERENCE.md`.

## Owns

- Intake/captions: `clip_pipeline/youtube.py`, `youtube_captions.py`.
- Q&A selection/orchestration: `qa_workflow.py`, `qa_selection.py`, `qa_batch.py`, `qa_caption_alignment.py`.
- Rendering/subtitles: `qa_reel.py`, `captions.py`, alignment/transcription/render helpers, `config/profiles/`.
- Source-specific recipes and new output folders, with hashes and honest inspection evidence.

## Inputs and completion

Inputs are the source URL or cached source, speaker, source credit/date, question/range when known, and camera crop. Follow the exact/discovery/revision path appropriate to the request. Prefer original-language YouTube captions, reuse caches, and recognize only the selected neighborhood when needed.

Completion is an actual inspected MP4 and a saved repeatable recipe. A shortlist or successful encoder command alone is insufficient. Preserve qualifications and original meaning; distinguish sampled-frame/text checks from full audio audition.

## Accepted question default — 29 November 2026

The user accepted the larger two-line preview in [#26](https://github.com/dharmeshprataps/reel-studio/issues/26): “Looks good let’s keep it this way.” [#27](https://github.com/dharmeshprataps/reel-studio/issues/27) tracks its reusable implementation, recorded in [DEC-0005](../../docs/decisions/0005-dominant-question-layout.md). `dominant-v1` starts at 88px bold, wraps complete words into at most two lines, and stops at 72px with a clear error if a shorter faithful question is needed. Composition stays `qa-v2-reference`. Old recipes missing `question_layout` retain `legacy-single-v1` on revision; migrate intentionally with the CLI override.

The cached Reel 132 proof uses the original source/selected transcript and unchanged cut/crop/subtitles/credits under `output/question-header-default-20261129/fresh-default-final/clips/qa-001/`. It is a separate local draft, created with `qa revise --question-layout dominant-v1 --highlight-phrase 'cut China out?' --no-library`. The exact source head, MP4 hash, machine checks, independent review and bounded local activation status belong in `output/question-header-default-20261129/implementation.json`, `review.json` and the coordinator's activation receipt. The PR remains unmerged; acceptance of the design does not establish review, activation or publication. No new audio audition or factual verification is claimed.

## Current next action

Latest intake, **29 November 2026**: user supplied `https://youtu.be/bzF_YlBablU`, DefenceHQ / Times Of India, “China Vs India: Borders, Ocean, Business,” published **28 November 2026**. Source **10** now has **one rendered draft**, **Reel 132 / version 193**, “Why can’t India cut China out?” Exact source **40:19.40–40:46.55**, encoded **27.166667 s**, **1080 × 1920 H.264/AAC**. MP4 and recipe: `output/bzF_YlBablU-reel-01/clips/qa-001/`. Review: **http://127.0.0.1:8878/#review/132**.

The previous acquisition blocker was resolved through the user-requested Vidssave normal web download, delivering a verified **720p** source; the Reel is upscaled. Original English automatic YouTube captions were reused with only one **51-second** ASR neighborhood for timing, retaining caption wording and explicitly interpolated America/is timings. The manufacturing/design distinction and America-technology qualification are preserved. Ending follows the completed China sentence before the next garbled thought. Manual crop shifts for the native wide shot at **2425.72–2431.40**; actual source and rendered sample frames inspected, including transitions and closing qualification. Full decode passed; no human audio audition or independent factual check is claimed. Read `output/bzF_YlBablU-reel-01/delivery-review.json` for hash/evidence/limits.

No approval or publishing occurred. Reuse the source, transcript and recipe for a focused `qa revise` if requested; do not repeat download, discovery or full-source ASR. Intake/resume records are under `output/intake-20261129-bzF_YlBablU/`. [Ticket #14](https://github.com/dharmeshprataps/reel-studio/issues/14) tracks this Reel; [#15](https://github.com/dharmeshprataps/reel-studio/issues/15) tracks the [download diagnosis](../../resources/engineering/youtube-download-diagnosis.md). Create or reuse a scoped issue before future substantive tasks as required by **DEC-0002**.

Latest intake, **28 November 2026, 19:44 IST**: user supplied `https://youtu.be/eVehsdmbW7w`. Source 9 is a 20:54 Times Axis / Why Should You Care? interview with Abhijit Iyer-Mitra, published 28 November 2026. Original English automatic YouTube captions were retrieved before media; no full-source ASR was run. Source and caption records are under `output/intake-20261128-eVehsdmbW7w/`.

Rendered **Reel 131 / version 192**, “Are Trump’s tariffs helping China?”, source **09:42.40–10:18.35**, duration **35.966 s**. Final MP4 and repeatable recipe: `output/eVehsdmbW7w-reel-01-final/clips/qa-001/`. Original-caption wording retained with one 52.5-second medium ASR neighborhood for timing and a punctuation-only revision. Focused crop calibrated from actual source frames; wide shot manually reframed from 607.92–611.92, native host reactions retained. Final frames and intermediate shots inspected; full audio audition and independent factual verification are not claimed. Read `delivery-review.json` for exact evidence/hash.

**Published follow-up, 28 November at about 21:34 IST:** the user explicitly approved and requested publication. Exact version 192 approval is user event 11; Instagram job 9 is published at https://www.instagram.com/reel/DgSowVzxJZa/ (media18123267119082731), with the link stored in this same catalogue. Source reuse is recorded from the user's standing permission declaration, not an independently inspected licence. Next action: an additional trade-deal moment or focused revision if requested; any new render requires its own approval. See `output/publishing-20261128-reel131/publication-report.json` for publishing/recovery and portal fix evidence. Two transcript-only alternate cuts and unresolved boundary checks are saved in `editorial-selection.json`. Do not treat the automatic four-candidate discovery count as four usable approved clips. Existing backlog and camera/caption concerns remain; inspect current evidence before editing.

## Boundaries

Do not change the live publishing account, scheduler, job records, or approval policy while editing. New versions must be imported and reviewed; old approvals do not automatically cover them. Do not benchmark models, replace the working backend, or rerun whole-episode recognition during a routine edit.

## Fresh-chat kickoff

Onboard read-only, identify the current CLI/templates/cached sources, and report readiness for the next explicit clip task. Do not download or render an episode merely because this chat was created.
