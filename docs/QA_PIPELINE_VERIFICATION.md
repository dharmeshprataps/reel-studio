# Q&A pipeline verification

Verified locally on the existing Mac environment on 26 November 2026. The template is `qa-v2-reference`; discovery uses the installed local `qwen3:8b` with thinking disabled. Speech timing uses the existing faster-whisper/CTranslate2 backend. No dependencies or providers were changed.

## Tests

```sh
.venv/bin/python -m unittest discover -s tests
```

Result: **177 tests passed**. Coverage includes source-pair binding, endpoint and qualification IDs, adjacent qualification completion, caption display overlaps, real source-marker fixtures, caption-first ingestion, ASR fallback and caching, exact cuts, offline revisions, caption wording preservation, timing provenance, CLI validation, interruption handling, and the existing pipeline behavior.

## Real command checks

Source: [Times Axis / Faultline interview with Sushant Sareen](https://www.youtube.com/watch?v=jgQH_kplVsc), published 24 November 2026.

| Path | Actual result | Measured stages |
| --- | --- | --- |
| Automatic discovery | Eight source-bound pairs assessed; one MP4 rendered and decoded | Captions/cache 0.122s; Q&A selection 114.159s; selected speech timing, rendering and QA 52.383s; total about 166.7s |
| Exact cut | Supplied 1131.80–1176.04 range rendered without discovery | Transcript reuse 0.418s; selection 0s; rendering and QA 11.440s |
| Saved-recipe revision | Existing Iran/Pakistan Reel rendered without ingestion, selection or recognition | Rendering and QA 10.489s |
| Editorial finishing revision | Automatic draft's question shortened and ending completed using its saved transcript | Rendering and QA 9.093s |

The automatic run reused an already downloaded video and cached public captions. Its timings exclude a cold video download and initial caption retrieval; they are not a promise for an unseen URL. The eight Q&A model requests were new. Full-source ASR was skipped. The selected neighborhood was recognized for timing, while YouTube caption wording remained primary.

Receipts and evidence:

- Automatic run: `output/qa-pipeline-automatic/run.json`, `shortlist.json`, and `clips/qa-001/recipe.json`.
- Exact cut: `output/qa-pipeline-exact-test/run.json`.
- Offline revision: `output/qa-pipeline-revision-test/run.json`.
- Reviewed example: `output/qa-pipeline-reviewed/run.json` and `clips/qa-001/reel.mp4`.
- Each completed clip includes `qa.json`, beginning/middle/end frames and a contact sheet. Full-file FFmpeg decoding passed.

## Editorial inspection

The automatic draft selected a response to the host asking whether China uses the same playbook in Iran against America. Its proposed ending stopped after the speaker introduced Iranian targeting, before the next sentence explained the claimed improvement in accuracy. This was a review issue, not a codec failure.

The saved-recipe revision completes that point through the sentence ending in “Chinese,” and uses the shorter hook **“Is China helping Iran fight America?”** with peach emphasis on **“helping Iran.”** The final source range is **987.282–1022.250 seconds**, approximately **34.97 seconds**. It preserves the speaker's reference to reports and presents the analysis in his original voice with speaker/publisher/date credit. These are his assessments; this check does not establish the geopolitical claims as fact.

Actual beginning/middle/end output frames were inspected for header visibility, framing, subtitles and credits. Boundaries were checked against local source-word timing and the surrounding transcript. No claim of manual audio audition is made. The output remains a local review draft; the reports retain review flags and sourcing status.

This demonstrates the intended operating loop: **automatic draft → inspect → revise the saved recipe**. Exact cuts and visual revisions do not repeat whole-interview discovery or transcription. The software does not guarantee that every automatic editorial choice is ready to publish.


## 26 November 2026: eight-source batch and persistent library

The explicit batch produced **121 new 1080 × 1920 H.264/AAC MP4 review drafts**: cnhuY7h69Wc 15, cInmJFv1aG0 21, KiITHkDYECQ 17, sJUkuqSAqSc 21, jgQH_kplVsc 19 additional, pH1uKVhq3yM 17 additional, -_HK2XpmW9A 9 additional, and W0z42xLi_8c 2 known moments. The final batch has zero held and zero failed jobs. Eight source records and **130 distinct Reels** (121 new plus 9 historical) are stored in `data/reel-library.sqlite3`. The 190 render versions include retained visual/subtitle iterations; versions do not increase logical Reel counts.

All 121 latest exports passed full decode, dimensions/codecs/audio checks, SHA-verified review-copy checks, and hash-bound sampled-frame/subtitle review. All 220 unit/integration tests pass. The restarted local service at http://127.0.0.1:8878/ passed health, count, and byte-range download checks. No shared URLs, uploads, or publication actions were created. The delivery index, CSV/JSON inventory, and copied MP4s are under `output/batch-2026-11-26/delivery/`.

Captions were retrieved before recognition for the four new sources. The older pH source exposed an `en-US`/`en-orig` selection bug when other dubbed-original tracks coexist; selection now resolves the original base language without choosing translated tracks. Provider wording fixed many ASR names, while selected existing recognition restored specific omitted ending words. Captions remain primary, with saved occurrence-specific corrections. Local recognition alone did not verify every word. A zero-duration interpolated final caption could be lost in its own cue; the caption writer now retains it with an explicitly estimated display interval.

An optional source-clock `crop_schedule` fixes manually mapped split/wide camera transitions without changing audio or discovering clips again. It does not automatically track speakers. Known native full host reactions remain. Saved recipes support render-only revisions. Bounded recognition recovery used the same working model/backend for five held neighborhoods; other retries reused cached recognition and source-owned anchors.

These are review drafts. **31 clips carry review notes**, ranging from punctuation and native reaction shots to unresolved caption words, a duration unit, and an intermediate numerical disagreement. Full human audio audition and independent factual verification are false. Sources retain unverified reuse status; local rendering does not record publisher permission or publishing approval. Full machine/source/review records are in the batch directory.
