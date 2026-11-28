# v0.3 verification — second source

Date: 2026-11-26, Asia/Kolkata. Deliverable: automatically selected local clips, not published posts or a validated prediction of reach.

## Source and final outputs

Source: [the supplied YouTube video](https://www.youtube.com/watch?v=-_HK2XpmW9A), ThePrint's **Spies in Space**, approximately **24 minutes 3 seconds**.

Final delivery directory: `output/youtube-_HK2XpmW9A-delivery/`.

| Clip | Source range | Requested length | Proposal score |
| --- | --- | --- | --- |
| clip-00172-00181 | 22:28.62–23:26.34 | 57.72 s | 90 |
| clip-00169-00170 | 21:55.32–22:23.18 | 27.86 s | 85 |
| clip-00064-00065 | 08:46.82–09:08.92 | 22.10 s | 72 |

All three are 1080 × 1920 H.264/AAC MP4s, with burned-in captions, grouped SRT sidecars, blurred portrait backgrounds, and the audio-normalization preset applied. All passed complete FFmpeg decoding with exit code zero and no decoder errors. Frames were visually checked for readable captions and layout. The third clip's previous-word fragment was removed by refined-word alignment.

The separate qwen3:8b review marked all three standalone, clear, and context-sufficient. Those are advisory model judgments, not human acceptance or factual verification. Proposal scores remain tied to the original selection text; refined speech and boundary adjustments are separately recorded.

## Applied changes

- Compressed audio acquired before full video: **19,468,138 bytes**, download **13.278 s**; metadata inspection **3.097 s** in a separate source probe.
- Coarse speech: small model, MPS FP16, beam 1, temperature 0, English main report, previous-text conditioning disabled, word timestamps retained.
- Verified opening interval 0–30 seconds excluded; body recognition starts at 30 seconds and preserves the full-source clock.
- Recognition confidence and word probabilities retained.
- Independent stage caches and atomic per-window ranking checkpoints.
- Six ranking windows produced eleven accepted proposals; **six requests, zero retries**. Valid editorial rejection was not retried.
- Only three shortlisted ranges received medium-model recognition, with eight-second context padding.
- Refined word anchors adjusted boundaries without inventing timestamps; original ranges and anchor evidence retained.
- Full video acquisition overlapped refinement.
- Separate advisory context review; local rendering only.
- Per-stage timers, current versus cached model metrics, source provenance, file hashes, and grouped captions.

## Measured processing

The first successful complete processing pass was `output/youtube-_HK2XpmW9A-main/` and took **207.406 seconds**, approximately **3m27s**. Its opening audio acquisition had already been performed and cached; speech and Ollama weights were also cached. Dependency preparation, source-language experiments, and initial model downloads are excluded from this timing. This is not a from-zero installation benchmark.

| Stage | Measured elapsed |
| --- | --- |
| Full main-report speech recognition | 63.767 s |
| Ranking | 65.678 s |
| Video acquisition | 31.307 s |
| Shortlist refinement | 24.842 s, concurrent with video acquisition |
| Advisory review | 22.231 s |
| Captioned rendering | 24.398 s |

Parallel stage times must not be added as though all stages ran sequentially.

After precise boundary changes, the final delivery pass took **40.771 seconds**, reusing audio, full transcript, ranking, video, and all three refined transcripts. Only advisory review and rendering were recomputed. The completed delivery resumed with file-hash verification in **0.095 seconds**, without model inference or rendering.

The previous test source was longer and used different profiles. These numbers do not establish a controlled cross-video speedup.

## Source profiling and failed experiments

The opening 30 seconds contain a Hindi mutual-fund promotion. English was independently detected in body samples at 60–90 and 720–750 seconds. An initial default beam/fallback GPU run was stopped after excessive latency; a CPU beam-5 sample also timed out at 90 seconds while the GPU job was active. These are not comparable backend benchmarks.

A bounded CPU beam-1/temperature-0 body sample took approximately 3.67 seconds; an MPS sample with the practical bounded profile took 2.35 seconds. A fast full multilingual pass then exposed repeated intro-ad phrases in later sections and yielded no acceptable clips. It was retained as a failed quality experiment, not used for final captions.

The successful profile used the verified English main report, skipped the known opening interval, and reset decoder context. It produced **266 speech segments and 3,595 timed words**, prepared as **187 sentences**. The six ranking windows cover the saved main-report transcript.

Source-specific language/ad settings are recorded configuration, not a universal automatic ad detector. Recognition can still mishear names. Model scores and review flags can be wrong; no audience-retention data or performance-trained ranking is available yet.

## Software checks

**114 tests passed** after the integration and boundary fixes. Coverage includes independent-cache invalidation, malformed entries, output protection, window checkpoints, editorial versus technical retry behavior, ad exclusions, mixed-language controls, source-clock offsets, confidence preservation, cut anchors, caption readability/timing, leading-hyphen video IDs, current provenance on render cache hits, and same-directory resume.

`pip check` reports no broken requirements. Synthetic rendering also verified fit, blur, and fixed interview-stack layouts, actual PNG caption burning, loudness-filter use, complete decoding, and paths containing spaces/apostrophes.

Core environment: Python 3.12.11, FFmpeg/FFprobe 8.0.1, yt-dlp 2026.11.23, faster-whisper 1.2.1, PyAV 18.1.1, CTranslate2 4.9.1, Pillow 13.0.0, local qwen2.5:3b proposals, and local qwen3:8b advisory review.

## Operational boundary

No account was connected and no clip was published. Source reuse remains `unverified`. Face/speaker tracking, a human-reviewed evaluation set, an always-on service, publishing integrations, and learning from platform analytics remain future work.
