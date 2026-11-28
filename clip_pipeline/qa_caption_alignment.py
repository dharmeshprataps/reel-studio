"""Keep source-caption wording while borrowing local ASR word alignment."""
from __future__ import annotations

import math
import re
from difflib import SequenceMatcher

from .pipeline import PipelineError
from .transcription import validate_transcript


def _token(value):
    return re.sub(r"[^\w]+", "", value.casefold().replace("’", "'"))


def align_caption_text(source_transcript, refined_transcript, *, start, end):
    """Return source-clock caption words; never substitute ASR recognition text.

    Exact normalized token matches retain local ASR boundaries. Missing/replaced
    caption tokens receive explicitly estimated timings between neighboring ASR
    anchors. Low match coverage is reviewable output, never a claim of accuracy.
    """
    duration = source_transcript.get("duration")
    if any(type(value) not in (int, float) or not math.isfinite(value) for value in (start, end, duration)):
        raise PipelineError("Caption alignment requires finite source times")
    if not 0 <= start < end <= duration:
        raise PipelineError("Caption alignment window must lie inside the source")
    caption_words = []
    for segment in source_transcript.get("segments", []):
        if segment["end"] <= start or segment["start"] >= end:
            continue
        text = re.sub(r"\[[^\]]*\]", " ", segment["text"]).replace(">>", " ")
        caption_words.extend(word for word in text.split() if _token(word))
    if not caption_words:
        raise PipelineError("No source-caption speech overlaps the alignment window")
    recognized = []
    for segment in refined_transcript.get("segments", []):
        for word in segment.get("words", []):
            if word["end"] > start and word["start"] < end and _token(word["word"]):
                recognized.append(word)
    recognized.sort(key=lambda word: (word["start"], word["end"]))
    matches = {}
    matcher = SequenceMatcher(None, [_token(word) for word in caption_words],
                              [_token(word["word"]) for word in recognized], autojunk=False)
    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            matches[block.a + offset] = recognized[block.b + offset]
    aligned = [None] * len(caption_words)
    adjustments = 0
    for index, anchor in matches.items():
        clipped = anchor["start"] < start or anchor["end"] > end
        adjustments += int(clipped)
        aligned[index] = {"start": max(start, min(end, float(anchor["start"]))),
                          "end": max(start, min(end, float(anchor["end"]))),
                          "word": caption_words[index], "timing_basis": "interpolated" if clipped else "matched_asr"}
    index = 0
    while index < len(aligned):
        if aligned[index] is not None:
            index += 1
            continue
        first = index
        while index < len(aligned) and aligned[index] is None:
            index += 1
        left = aligned[first - 1]["end"] if first else start
        right = aligned[index]["start"] if index < len(aligned) else end
        right = max(left, right)
        step = (right - left) / (index - first)
        for offset in range(index - first):
            aligned[first + offset] = {"start": left + offset * step, "end": left + (offset + 1) * step,
                "word": caption_words[first + offset], "timing_basis": "interpolated"}
    # ASR can contain small overlaps. Preserve ordinary matched ends, but make
    # repairs explicit when a provider overlap would reverse caption ordering.
    cursor = start
    for word in aligned:
        a, b = word["start"], word["end"]
        word["start"] = max(cursor, min(end, a))
        word["end"] = max(word["start"], min(end, b))
        if (a, b) != (word["start"], word["end"]):
            word["timing_basis"] = "interpolated"
            adjustments += 1
        cursor = word["end"]
    if aligned[-1]["end"] <= aligned[0]["start"]:
        raise PipelineError("ASR anchors provide no usable caption duration")
    bases = [word["timing_basis"] for word in aligned]
    transcript = validate_transcript({"schema_version": 1, "duration": duration,
        "language": source_transcript.get("language", "unknown"), "model": "caption-text/local-asr-timing",
        "segments": [{"start": aligned[0]["start"], "end": aligned[-1]["end"],
            "text": " ".join(caption_words), "words": aligned}]}, duration=duration)
    for word, basis in zip(transcript["segments"][0]["words"], bases):
        word["timing_basis"] = basis
    coverage = len(matches) / len(caption_words)
    provenance = dict(source_transcript.get("provenance") or {})
    provenance.update(content_origin="source_captions", timing_method="matched_asr_and_interpolated",
        source_caption_timing={key: provenance.get(key) for key in ("segment_timing", "word_start_timing", "word_end_timing")},
        segment_timing="aligned_word_extent", word_start_timing="matched_asr_or_interpolated",
        word_end_timing="matched_asr_or_interpolated",
        matched_asr_words=sum(basis == "matched_asr" for basis in bases),
        interpolated_words=sum(basis == "interpolated" for basis in bases),
        discarded_asr_words=len(recognized) - len(matches), match_coverage=round(coverage, 4),
        timing_adjustments=adjustments, alignment_window={"start": start, "end": end})
    transcript["provenance"] = provenance
    transcript["needs_caption_review"] = coverage < .7 or adjustments > 0
    return transcript
