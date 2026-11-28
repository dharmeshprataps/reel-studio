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

## Current next action

Latest intake, **28 November 2026, 19:44 IST**: user supplied `https://youtu.be/eVehsdmbW7w`. Source 9 is a 20:54 Times Axis / Why Should You Care? interview with Abhijit Iyer-Mitra, published 28 November 2026. Original English automatic YouTube captions were retrieved before media; no full-source ASR was run. Source and caption records are under `output/intake-20261128-eVehsdmbW7w/`.

Rendered **Reel 131 / version 192**, “Are Trump’s tariffs helping China?”, source **09:42.40–10:18.35**, duration **35.966 s**. Final MP4 and repeatable recipe: `output/eVehsdmbW7w-reel-01-final/clips/qa-001/`. Original-caption wording retained with one 52.5-second medium ASR neighborhood for timing and a punctuation-only revision. Focused crop calibrated from actual source frames; wide shot manually reframed from 607.92–611.92, native host reactions retained. Final frames and intermediate shots inspected; full audio audition and independent factual verification are not claimed. Read `delivery-review.json` for exact evidence/hash.

**Published follow-up, 28 November at about 21:34 IST:** the user explicitly approved and requested publication. Exact version 192 approval is user event 11; Instagram job 9 is published at https://www.instagram.com/reel/DgSowVzxJZa/ (media18123267119082731), with the link stored in this same catalogue. Source reuse is recorded from the user's standing permission declaration, not an independently inspected licence. Next action: an additional trade-deal moment or focused revision if requested; any new render requires its own approval. See `output/publishing-20261128-reel131/publication-report.json` for publishing/recovery and portal fix evidence. Two transcript-only alternate cuts and unresolved boundary checks are saved in `editorial-selection.json`. Do not treat the automatic four-candidate discovery count as four usable approved clips. Existing backlog and camera/caption concerns remain; inspect current evidence before editing.

## Boundaries

Do not change the live publishing account, scheduler, job records, or approval policy while editing. New versions must be imported and reviewed; old approvals do not automatically cover them. Do not benchmark models, replace the working backend, or rerun whole-episode recognition during a routine edit.

## Fresh-chat kickoff

Onboard read-only, identify the current CLI/templates/cached sources, and report readiness for the next explicit clip task. Do not download or render an episode merely because this chat was created.
