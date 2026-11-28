"""Conservative lexical boundary alignment against refined source word times."""

from __future__ import annotations

import math
import re

from .pipeline import PipelineError


def _tokens(text):
    return re.findall(r"[^\W_]+(?:['’][^\W_]+)*", str(text).casefold().replace("’", "'"), flags=re.UNICODE)


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _refined_words(transcript):
    words, seen = [], set()
    for segment in transcript.get("segments", []):
        for word in segment.get("words", []):
            start, end = word.get("start"), word.get("end")
            if not _finite(start) or not _finite(end) or not 0 <= start <= end:
                continue
            text = word.get("word", "")
            key = (start, end, text)
            if key in seen or not _tokens(text):
                continue
            seen.add(key)
            words.append({"start": float(start), "end": float(end), "word": text})
    words.sort(key=lambda word: (word["start"], word["end"]))
    token_words = []
    for index, word in enumerate(words):
        token_words.extend({"token": token, "word_index": index, "start": word["start"], "end": word["end"]}
                           for token in _tokens(word["word"]))
    return words, token_words


def _anchor(proposal, token_words, original, side, max_shift):
    for count in (4, 3, 2, 1):
        if len(proposal) < count:
            continue
        anchor = proposal[:count] if side == "start" else proposal[-count:]
        if count == 1 and (len(anchor[0]) < 5 or sum(item["token"] == anchor[0] and abs(item[side] - original) <= max_shift + 1e-9
                                                   for item in token_words) != 1):
            continue
        matches = []
        for index in range(len(token_words) - count + 1):
            group = token_words[index:index + count]
            if [item["token"] for item in group] != anchor:
                continue
            boundary_word = group[0] if side == "start" else group[-1]
            value = boundary_word[side]
            if abs(value - original) <= max_shift + 1e-9:
                matches.append((abs(value - original), value, boundary_word["word_index"]))
        if matches:
            _, value, word_index = min(matches)
            return {"value": value, "token_count": count, "tokens": anchor, "word_index": word_index}
    return None


def align_refined_range(clip, refined_transcript, min_seconds, max_seconds, max_shift=2.0):
    """Snap recognizable proposal boundaries to exact refined word positions.

    Only source words within max_shift of each original endpoint can move a cut.
    Missing/ambiguous anchors preserve the relevant original endpoint. If the
    resulting range violates length/source bounds, the whole original range is
    retained. No transcript text is rewritten here.
    """
    start, end = clip.get("start"), clip.get("end")
    if not all(_finite(value) for value in (start, end, min_seconds, max_seconds, max_shift)):
        raise PipelineError("Boundary alignment requires finite ranges and settings")
    if not 0 <= start < end or not 0 < min_seconds <= max_seconds or max_shift < 0:
        raise PipelineError("Invalid boundary alignment range or duration settings")
    result = dict(clip)
    result["proposal_range"] = dict(clip.get("proposal_range") or {"start": start, "end": end})
    words, token_words = _refined_words(refined_transcript)
    proposal = _tokens(clip.get("proposal_text") or clip.get("text", ""))
    left = _anchor(proposal, token_words, start, "start", max_shift) if proposal else None
    right = _anchor(proposal, token_words, end, "end", max_shift) if proposal else None
    a, b = left["value"] if left else start, right["value"] if right else end
    source_duration = refined_transcript.get("duration")
    valid = 0 <= a < b and min_seconds <= b - a <= max_seconds
    valid = valid and (not _finite(source_duration) or b <= source_duration + 1e-9)
    if not valid:
        a, b = start, end
        status = "retained_invalid_adjustment"
    elif left is None and right is None:
        status = "retained_no_reliable_anchor"
    elif abs(a - start) < 1e-9 and abs(b - end) < 1e-9:
        status = "unchanged_already_aligned"
    else:
        status = "aligned" if left and right else "partially_aligned"
    result.update(start=a, end=b)
    indices = [index for index, word in enumerate(words) if a <= (word["start"] + word["end"]) / 2 < b]
    result["refined_word_indices"] = {"first": indices[0], "last": indices[-1]} if indices else None
    result["boundary_adjustment"] = {"status": status, "start_shift_seconds": a - start, "end_shift_seconds": b - end,
        "max_shift_seconds": max_shift, "start_anchor": left, "end_anchor": right,
        "method": "proposal_token_anchors_on_refined_source_words"}
    return result
