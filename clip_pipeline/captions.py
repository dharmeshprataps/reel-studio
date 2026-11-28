"""Readable clip-relative captions, ASS/SRT sidecars and transparent PNG overlays."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from .pipeline import PipelineError

FONT_PATHS = [
    Path("/Library/Fonts/Arial Unicode.ttf"),
    Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
]


def _time(value, label):
    if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
        raise PipelineError(f"{label} must be a finite nonnegative time")
    return float(value)


def _timestamp(seconds, *, ass=False):
    units = round(seconds * (100 if ass else 1000))
    hour, units = divmod(units, 360000 if ass else 3600000)
    minute, units = divmod(units, 6000 if ass else 60000)
    second, fraction = divmod(units, 100 if ass else 1000)
    return f"{hour}:{minute:02d}:{second:02d}.{fraction:02d}" if ass else f"{hour:02d}:{minute:02d}:{second:02d},{fraction:03d}"


def _plain(text):
    return re.sub(r"\s+", " ", text).strip()


def _ass_escape(text):
    # Braces and backslashes are presentation controls in ASS, never source commands.
    return text.replace("\\", "\\\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def build_clip_cues(transcript, start, end):
    """Group real word times; segment-only input uses explicitly estimated timing."""
    start, end = _time(start, "Clip start"), _time(end, "Clip end")
    if end <= start:
        raise PipelineError("Caption range requires start < end")
    segments = transcript.get("segments") if isinstance(transcript, dict) else None
    if not isinstance(segments, list) or not segments:
        raise PipelineError("Captions require timestamped transcript segments")
    words = []
    estimated = False
    seen = set()
    for segment in segments:
        if not isinstance(segment, dict):
            raise PipelineError("Caption segments must be objects")
        left, right = _time(segment.get("start"), "Segment start"), _time(segment.get("end"), "Segment end")
        if right <= left:
            raise PipelineError("Caption segment requires start < end")
        if right <= start or left >= end:
            continue
        timed = segment.get("words") or []
        if not timed:
            tokens = _plain(str(segment.get("text", ""))).split()
            if not tokens:
                continue
            estimated = True
            step = (right - left) / len(tokens)
            timed = [{"start": left + i * step, "end": left + (i + 1) * step, "word": token} for i, token in enumerate(tokens)]
        for word in timed:
            a, b = _time(word.get("start"), "Word start"), _time(word.get("end"), "Word end")
            text = _plain(str(word.get("word", "")))
            if b < a:
                raise PipelineError("Caption word has reversed timing")
            if not text or not start <= (a + b) / 2 < end:
                continue
            key = (a, b, text)
            if key in seen:
                continue
            seen.add(key)
            words.append({"start": max(0, a - start), "end": min(end - start, b - start), "word": text})
    words.sort(key=lambda item: (item["start"], item["end"]))
    groups, current = [], []
    for word in words:
        text_length = sum(len(w["word"]) + 1 for w in current) + len(word["word"])
        if current and (len(current) >= 6 or word["end"] - current[0]["start"] > 2.5 or text_length > 58 or word["start"] - current[-1]["end"] > 0.7):
            groups.append(current)
            current = []
        current.append(word)
        if len(current) >= 2 and re.search(r"[.!?؟۔][\"'’”]?\Z", word["word"]):
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    instant_tail = False
    if groups and max(w["end"] for w in groups[-1]) <= groups[-1][0]["start"]:
        # Interpolated caption words can have an instantaneous final timestamp.
        # Keep that text visible with the preceding word instead of dropping a
        # zero-duration final cue; this display interval is explicitly estimated.
        instant_tail = True
        if len(groups) > 1 and len(groups[-2]) > 1:
            groups[-1].insert(0, groups[-2].pop())
        groups[-1][-1] = {**groups[-1][-1], "end": min(end - start, groups[-1][0]["start"] + 2.5)}
    cues = []
    for group in groups:
        a, b = group[0]["start"], max(w["end"] for w in group)
        if b <= a:
            continue
        tokens = [w["word"] for w in group]
        if len(" ".join(tokens)) <= 30:
            lines = [" ".join(tokens)]
        else:
            split = min(range(1, len(tokens)), key=lambda i: abs(len(" ".join(tokens[:i])) - len(" ".join(tokens[i:])))) if len(tokens) > 1 else 1
            lines = [" ".join(tokens[:split]), " ".join(tokens[split:])]
            lines = [line for line in lines if line]
        cues.append({"start": a, "end": b, "text": "\n".join(lines), "word_count": len(tokens)})
    # Resolve small ASR overlaps without displaying two unrelated caption cards.
    for index in range(len(cues) - 1):
        cues[index]["end"] = min(cues[index]["end"], cues[index + 1]["start"])
    cues = [cue for cue in cues if cue["end"] > cue["start"]]
    basis = "estimated_from_segments" if estimated else "source_word_timestamps"
    if instant_tail:
        basis += "_with_estimated_instant_tail_display"
    return cues, basis


def write_clip_captions(transcript, start, end, ass_path, srt_path=None):
    """Write caption sidecars and a generated FFconcat PNG overlay manifest.

    Output paths must be new. The PNG path supplies caption burning even when
    the installed FFmpeg lacks libass. Pillow is loaded only for this stage.
    """
    cues, timing_basis = build_clip_cues(transcript, start, end)
    if not cues:
        raise PipelineError("No speech captions intersect the selected range")
    ass_path = Path(ass_path).expanduser().absolute()
    srt_path = Path(srt_path).expanduser().absolute() if srt_path else ass_path.with_suffix(".srt")
    assets = ass_path.with_name(ass_path.stem + "-caption-assets")
    for path in (ass_path, srt_path, assets):
        if path.exists():
            raise PipelineError(f"Caption output already exists: {path}")
    ass_path.parent.mkdir(parents=True, exist_ok=True)
    srt_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise PipelineError("Caption PNG rendering requires Pillow; install the project's render extra") from exc
    font_path = next((p for p in FONT_PATHS if p.is_file()), None)
    if font_path is None:
        raise PipelineError("No supported Unicode caption font found; configure FONT_PATHS for this host")
    font = ImageFont.truetype(str(font_path), 62)
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial Unicode MS,62,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,4,1,2,90,90,300,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ass_events = [f"Dialogue: 0,{_timestamp(c['start'], ass=True)},{_timestamp(c['end'], ass=True)},Default,,0,0,0,,{_ass_escape(c['text'])}" for c in cues]
    with ass_path.open("x", encoding="utf-8") as handle:
        handle.write(header + "\n".join(ass_events) + "\n")
    with srt_path.open("x", encoding="utf-8") as handle:
        handle.write("\n\n".join(f"{i}\n{_timestamp(c['start'])} --> {_timestamp(c['end'])}\n{c['text']}" for i, c in enumerate(cues, 1)) + "\n")
    assets.mkdir()
    blank = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    blank.save(assets / "blank.png")
    for index, cue in enumerate(cues):
        card = blank.copy()
        draw = ImageDraw.Draw(card)
        # Reduce size for unusually long source words; never truncate speech.
        size = 62
        cue_font = font
        while size > 30 and max(draw.textbbox((0, 0), line, font=cue_font, stroke_width=3)[2] for line in cue["text"].splitlines()) > 900:
            size -= 2
            cue_font = ImageFont.truetype(str(font_path), size)
        box = draw.multiline_textbbox((0, 0), cue["text"], font=cue_font, spacing=12, align="center", stroke_width=3)
        width, height = box[2] - box[0], box[3] - box[1]
        x, y = (1080 - width) / 2 - box[0], 1600 - height - box[1]
        draw.rounded_rectangle((max(50, (1080 - width) / 2 - 24), 1600 - height - 22, min(1030, (1080 + width) / 2 + 24), 1622), radius=18, fill=(0, 0, 0, 170))
        draw.multiline_text((x, y), cue["text"], font=cue_font, fill=(255, 255, 255, 255), stroke_width=3, stroke_fill=(0, 0, 0, 255), spacing=12, align="center")
        card.save(assets / f"cue-{index:04d}.png")
    entries = ["ffconcat version 1.0"]
    cursor = 0.0
    for index, cue in enumerate(cues):
        if cue["start"] > cursor:
            entries.extend(["file 'blank.png'", f"duration {cue['start'] - cursor:.6f}"])
        entries.extend([f"file 'cue-{index:04d}.png'", f"duration {cue['end'] - cue['start']:.6f}"])
        cursor = cue["end"]
    duration = float(end) - float(start)
    if cursor < duration:
        entries.extend(["file 'blank.png'", f"duration {duration - cursor:.6f}"])
    entries.append("file 'blank.png'")
    overlay_path = assets / "captions.ffconcat"
    overlay_path.write_text("\n".join(entries) + "\n", encoding="utf-8")
    (assets / "cues.json").write_text(json.dumps({"duration": duration, "timing_basis": timing_basis, "cues": cues}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ass_path": str(ass_path), "srt_path": str(srt_path), "overlay_path": str(overlay_path),
            "cue_count": len(cues), "timing_basis": timing_basis, "font_path": str(font_path),
            "width": 1080, "height": 1920, "safe_bottom_margin": 298}
