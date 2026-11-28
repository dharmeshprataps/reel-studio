# Verification record

Date: 2026-11-25. This records the completed local YouTube-to-clips MVP, not a live publishing integration or a validated prediction of audience reach.

## Environment

| Component | Tested version/configuration |
| --- | --- |
| Python | 3.12.11, isolated `.venv` |
| FFmpeg / FFprobe | 8.0.1 |
| yt-dlp | 2026.11.23 |
| yt-dlp-ejs | 0.8.0, existing Node runtime |
| faster-whisper | 1.2.1 |
| PyAV | 18.1.1, constrained below 19 |
| CTranslate2 | 4.9.1 |
| Speech recognition | Whisper small, explicit MPS FP16 on this Mac |
| Editorial selection | Local Ollama, qwen2.5:3b, selection version 4 |

## Automated checks

` .venv/bin/python -m unittest discover -s tests -q `: **52 tests passed**.

Coverage includes URL restrictions, download preflight and output containment, nonfinite timestamps, source/word timing validation, initial audio delay, real provider numeric types, failed-stage retention, source-grounded candidate IDs, sentence reconstruction across ASR chunks, provenance mapping, no implicit provider fallback, non-overlap, output protection, saved failure state, and resume hash checks for media/transcripts/selections/subtitles.

` .venv/bin/python -m pip check `: **no broken requirements**.

## Real-source run

Source: [the supplied YouTube video](https://www.youtube.com/watch?v=pH1uKVhq3yM), approximately **42 minutes 31 seconds**.

The public download succeeded and produced a 301,907,686-byte MKV plus curated source metadata. Full speech recognition produced **368 ASR segments and 5,687 timestamped words**, detected as English. Sentence preparation reconstructed **380 timed sentences**, preserving word times and original segment provenance. The final selector processed ten overlapping windows, accepted four candidates, and selected three non-overlapping clips.

Download, speech recognition, and ranking were exercised against the actual source. The final ranking runs explicitly reused the saved download and improved transcript while the selector was revised. No manually chosen clip timestamps were supplied.

| Clip | Original source range | Requested duration | Measured duration | Model score |
| --- | --- | --- | --- | --- |
| clip-00176-00186 | 19:36.41–20:32.79 | 56.38 s | 56.400 s | 92 |
| clip-00126-00130 | 14:05.43–14:27.73 | 22.30 s | 22.300 s | 85 |
| clip-00163-00170 | 18:31.55–19:09.81 | 38.26 s | 38.267 s | 85 |

All three outputs:

- Were probed as **1080 × 1920, H.264 video and AAC audio**.
- Passed a complete FFmpeg decode to a null sink with exit code zero and no decoder errors.
- Have clip-relative SRT sidecars, source word/segment references, and SHA-256 hashes.
- Retain `publication_status: not_published` and unverified source-reuse status.

A frame from the final render was visually inspected. The fit-and-padding layout preserves both interview participants on the portrait canvas. Captions remain separate sidecars.

The same final command with `--resume` completed successfully in approximately 0.16 seconds, reusing successful stages after hash checks.

## Final artifacts on this machine

- Run state: `output/pH1uKVhq3yM-final/run.json`
- Transcript: `output/pH1uKVhq3yM-final/transcription/transcript.json`
- Full-source subtitles: `output/pH1uKVhq3yM-final/transcription/transcript.srt`
- Ranking and provenance: `output/pH1uKVhq3yM-final/selection.json`
- Clips and subtitles: `output/pH1uKVhq3yM-final/clips/`
- Full-decode results: `output/pH1uKVhq3yM-final/verification.json`

Earlier development outputs are superseded by this directory. Generated media and model caches are excluded from source control.

## Practical limits

Speech recognition still makes name and phrase errors. Editorial scores, rationales, and semantic flags are model judgments and are not independently verified editorial assessments. Scores are not probabilities of going viral. This implementation analyzes text and does not score delivery, facial expressions, visual action, or measured audience retention. The current render preset uses padding and external subtitles; it does not perform subject tracking or burn captions into the video.

The verified deliverable is local draft clip generation. Source policy onboarding, account integration, scheduling, live publication, and performance feedback remain separate milestones.
