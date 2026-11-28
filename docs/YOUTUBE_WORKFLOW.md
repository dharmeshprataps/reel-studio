# YouTube-to-clips workflow — v0.3

## Runtime and scope

The `run` command now dispatches to `optimized.py`: audio-first acquisition, timestamped speech recognition, source-grounded candidate selection, selective speech refinement, advisory review, and portrait rendering. The deliverable is local draft media. Live publication and performance-based learning are separate milestones.

The original `plan` and `render` commands continue to consume explicit local timestamp jobs. Their default fit-and-padding behavior is unchanged.

## Acquisition and overlap

`youtube.py` validates a single HTTPS YouTube URL, strips tracking parameters, checks duration and live status, and obtains a compressed audio stream first. Metadata persisted to disk excludes signed media URLs. Only after valid proposals exist does the workflow acquire full video; that I/O runs concurrently with shortlisted speech refinement. Source-video and audio durations are compared before rendering.

`--video-first` or an explicit `--source-file` uses a full-video path instead. The source limit defaults to two hours and video height to at most 1080. Reuse status remains independent of acquisition success. The adapter follows yt-dlp's metadata, format, and final-filepath interfaces, with existing Node support enabled when available. [Official yt-dlp README](https://github.com/yt-dlp/yt-dlp)

## Speech, language, and confidence

`transcription.py` prepares mono 16 kHz PCM input while retaining the source-clock origin, including initial audio delay. The optimized workflow defaults to Whisper `small`, beam size 1, temperature 0, VAD, and word timestamps. With no forced language, per-chunk multilingual recognition is enabled; `--language` or `--single-language` changes that behavior.

Decoder history is reset between chunks by default; `--carry-context` opts into previous-chunk conditioning. A verified unwanted opening can be skipped with `--transcribe-start`, with recognition shifted back onto the full-source clock. The test source's Hindi advertisement required source-aware English body recognition; merely enabling multilingual mode did not prevent repeated ad text in one failed profile.

Device/compute `auto` selects MPS FP16 when an Apple Silicon runtime reports support, otherwise CPU INT8. Explicit profiles remain available. MPS is experimental, and a selected backend's execution failure is reported rather than silently switching inference profiles. The in-process recognizer cache reuses the latest model across related calls; it is not a persistent worker shared by separate CLI processes. [CTranslate2 hardware documentation](https://opennmt.net/CTranslate2/hardware_support.html#apple-metal-performance-shaders)

Normalized transcripts retain segment confidence fields such as average log probability, no-speech probability, and compression ratio, plus word probabilities where returned. Recognition/model/decoding metadata are preserved. These are diagnostic signals, not proof that names or facts were recognized correctly. All segment/word times must be finite, ordered, and within the source timeline; small end-of-file drift is bounded. Provider numeric values are converted to ordinary floats before validation. A completed unvalidated `transcript.raw.json` is retained before normalization. [Official faster-whisper README](https://github.com/SYSTRAN/faster-whisper)

The PyAV dependency remains `av>=11,<19`, because faster-whisper 1.2.x uses an `av.open` argument removed in PyAV 19. [Official PyAV 19 release notes](https://github.com/PyAV-Org/PyAV/releases/tag/v19.0.0)

The completed test source includes a Hindi investment promotion ahead of its English main report. Source-title context and `--exclude-range START:END` keep the confirmed opening interval out of the candidate pool. Body language was checked from samples before applying the explicit English profile. Financial education is not categorically filtered out. See [the v0.3 verification record](VERIFICATION_V03.md) for outcomes and limitations.

## Candidate preparation and ranking

`selection.py` reconstructs sentences from original word records, including sentences spanning ASR chunks. English, Arabic, Japanese, and Hindi danda sentence punctuation is recognized. Candidate starts/ends remain source word times; results keep prepared-sentence indices, original ASR segment indices, and word-range provenance. Input without word timings retains its coarser source segment boundaries.

The code generates duration-valid ranges, filters explicit housekeeping/outro spans and configured exclusions, then shows bounded menus of full candidate text with short before/after context. The model chooses candidate IDs and provides a score, a short reason, and coherence/completeness flags. Outside context is not part of the clip and cannot supply a missing payoff. The source title is untrusted topic metadata, never a substitute for source words. Embedded advertisements and promotions are excluded by instruction in any language; known intervals are removed deterministically.

Titles and evidence excerpts come from the selected source text. Invented IDs and malformed/schema output are rejected. A valid editorial rejection or low score does not cause another attempt. Malformed structured output and source-ID/schema failures retain one bounded retry; connection/model-service failures remain explicit errors. Each completed window, including a valid empty result, is immediately written to an atomic hashed checkpoint. Reuse reconstructs accepted candidates against the current source menu to verify grounding.

Ollama requests are local, structured, non-streaming, and bounded. Proxies and redirects are disabled. Model errors do not silently switch to lexical ranking. Current calls, retries, token counts, cache hits, model timings where available, and per-window elapsed times are recorded separately from original cached computation metrics. [Official Ollama generation API](https://docs.ollama.com/api/generate)

Scores describe editorial judgments about hook, specificity, emotion, completeness, and payoff. They are not trained predictions of views. The same model's semantic flags are not independent validation. The optional `heuristic` provider is an explicit diagnostic path with simple lexical cues, not equivalent semantic review.

## Selective refinement and advisory review

After selection, the default `medium` speech model re-recognizes each shortlisted range with up to eight seconds of context on either side. Refined timestamps are converted back to the full-source clock. The new text, original proposal text, and proposal score basis remain distinguishable; refinement does not silently turn the earlier score into a new assessment.

`alignment.py` matches recognizable opening/closing proposal-word anchors against the refined words. Boundary adjustments remain within two seconds, preserve source and duration limits, and cannot introduce clip overlap. The original proposal range and the exact refined anchor evidence are retained. This avoids including a preceding word or cutting a recognized closing word short when the two speech models have slightly different timing.

The default separate `qwen3:8b` review sees inside-clip text plus before/after context. It labels standalone value, transcript clarity, and context sufficiency. A failed or unavailable review is recorded; advisory flags do not independently prove correctness and do not turn local drafts into approved publications. `--no-refine` and `--review-model ''` disable their respective stages explicitly.

## Rendering and captions

`render_stage.py` assembles a current job for both fresh renders and reusable media. It includes destination metadata, prefixes YouTube source IDs safely, and rebinds current rights/provenance rather than copying stale assertions from a cache hit.

The default portrait layout fits the source picture over a blurred background. `fit` provides black padding; `stack` rearranges an already split left/right interview into top/bottom panels. Layout selection is explicit and does not imply face or active-speaker detection.

`captions.py` groups timed words into short, readable clip-relative cues, with bounded duration/length and small-overlap handling. It emits ASS and SRT plus transparent PNG cards/FFconcat timing assets through Pillow. The PNG overlay path burns captions even when FFmpeg lacks libass. Segment-only transcripts use an explicitly estimated timing basis. Captions are on by default; `--no-burn-captions` preserves sidecars without burning.

FFmpeg produces 1080 × 1920 H.264/AAC assets, with a default loudness-normalization filter. This is not a two-pass mastering measurement. New media directories protect existing outputs, and SRT sidecars sit next to the final MP4s. Source assertions, hashes, ranges, caption settings, and advisory review remain in the manifests.

## Independent caching and timing

The default shared cache is `.cache/clip_pipeline` under the working directory; `--cache-dir` changes it and `--no-cache` disables shared reads/writes and window checkpoints. It stores immutable attempt artifacts plus atomic completed entries. A missing, changed, or malformed cached artifact becomes a miss.

Stage identities are independent: audio/video acquisition, full-source recognition, ranking, refinement, review, and rendered media can be reused when unrelated settings change. For example, a new layout should not require new speech recognition. Ranking identities include implementation/prompt, model, title, and exclusions; rendering includes source content, ranges/text, caption contents, layout, implementation, font, and encoder identity. Runtime timing/token metrics do not change media identity.

`run.json` contains measured stage start/end times, elapsed seconds, cache use, active stages, progress, errors, and completed artifact references. A completed `--resume` checks saved artifacts and returns the existing result. An interrupted resume requires the same options. Use a new output directory to change settings; compatible cached stages are reused automatically.

## Practical limits and next milestones

Recognition can still mishear names and phrases. Model rationales and review flags can be wrong. Current analysis does not inspect delivery, facial expression, visual action, or measured audience retention. Source reuse metadata records an assertion and is not independently verified; `unverified` sources remain local drafts.

Future work includes a representative human-reviewed evaluation set, active-speaker/visual analysis, an always-on job service, account integration and publication reconciliation, and platform/account-aware performance feedback. Historical v0.2 verification is retained in [VERIFICATION.md](VERIFICATION.md); completed v0.3 results are in [VERIFICATION_V03.md](VERIFICATION_V03.md).
