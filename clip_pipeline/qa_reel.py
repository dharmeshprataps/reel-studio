"""A small, local Q&A Reel template using generated PNG text overlays.

The source crop is normalized, relative to the original video, and precedes
scaling. Subtitle corrections are exact timed-word replacements (a dict), so
correction never fabricates or changes source word timestamps.
"""

from __future__ import annotations

import copy
import json
import math
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

from .captions import _ass_escape, _timestamp, write_clip_captions
from .pipeline import PipelineError, _run, _validate_overlay, ffmpeg_executable, probe, sha256_file

TEMPLATE_VERSION = "qa-v2-reference"
DEFAULT_QUESTION_LAYOUT = "dominant-v1"
LEGACY_QUESTION_LAYOUT = "legacy-single-v1"
QUESTION_LAYOUTS = (DEFAULT_QUESTION_LAYOUT, LEGACY_QUESTION_LAYOUT)


def _question_layout_version(value):
    if value not in QUESTION_LAYOUTS:
        raise PipelineError(f"Unknown question_layout {value!r}; choose {', '.join(QUESTION_LAYOUTS)}")
    return value


def _canonical_question(value):
    return " ".join(value.split())
REFERENCE_BOLD_FONTS = [
    Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
]


def _crop_pixels(crop, width, height):
    if crop is None:
        crop = {"x": 0, "y": 0, "width": 1, "height": 1}
    if not isinstance(crop, dict) or set(crop) != {"x", "y", "width", "height"}:
        raise PipelineError("crop requires normalized x, y, width and height")
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in crop.values()):
        raise PipelineError("crop coordinates must be finite numbers")
    x, y, w, h = (float(crop[k]) for k in ("x", "y", "width", "height"))
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > 1 + 1e-9 or y + h > 1 + 1e-9:
        raise PipelineError("crop must lie inside the normalized source frame")
    # Even dimensions and positions are safe for the source's chroma subsampling.
    left, top = int(x * width) // 2 * 2, int(y * height) // 2 * 2
    right, bottom = min(width, int((x + w) * width)) // 2 * 2, min(height, int((y + h) * height)) // 2 * 2
    if right - left < 2 or bottom - top < 2:
        raise PipelineError("crop must contain at least two pixels on each axis")
    return {"x": left, "y": top, "width": right - left, "height": bottom - top}


def _crop_filter(crop, width, height, start, end, crop_schedule=None, source_duration=None):
    """Build a static crop or explicit source-clock position switches.

    The schedule changes x/y only; pixel width/height stay fixed. Values are
    validated numbers, never caller-provided FFmpeg expressions.
    """
    pixels = _crop_pixels(crop, width, height)
    if crop_schedule is None:
        return f"crop={pixels['width']}:{pixels['height']}:{pixels['x']}:{pixels['y']}", pixels, None
    if not isinstance(crop_schedule, list) or len(crop_schedule) > 256:
        raise PipelineError("crop_schedule must be an array of at most256 source-clock positions")
    normalized = crop or {"x": 0, "y": 0, "width": 1, "height": 1}
    entries, previous = [], -1
    for item in crop_schedule:
        if not isinstance(item, dict) or set(item) != {"start", "x", "y"} or any(type(v) not in (int, float) or not math.isfinite(v) for v in item.values()):
            raise PipelineError("Each crop_schedule position requires finite start, x and y")
        stamp = float(item["start"])
        if stamp < 0 or stamp <= previous or (source_duration is not None and stamp > source_duration):
            raise PipelineError("crop_schedule times must be unique, increasing and inside the source clock")
        _crop_pixels({**normalized, "x": item["x"], "y": item["y"]}, width, height)
        x, y = int(item["x"] * width) // 2 * 2, int(item["y"] * height) // 2 * 2
        if x + pixels["width"] > width or y + pixels["height"] > height:
            raise PipelineError("Scheduled fixed-size crop must remain inside the source frame")
        entries.append({"start": stamp, "x": float(item["x"]), "y": float(item["y"]), "x_pixels": x, "y_pixels": y})
        previous = stamp
    initial = dict(pixels)
    for item in entries:
        if item["start"] <= start:
            initial.update(x=item["x_pixels"], y=item["y_pixels"])
    expressions = {"x": str(initial["x"]), "y": str(initial["y"])}
    active = [item for item in entries if start < item["start"] < end]
    for item in active:
        for axis in ("x", "y"):
            expressions[axis] = f"if(gte(t+{float(start):.9f},{item['start']:.9f}),{item[axis + '_pixels']},{expressions[axis]})"
    graph = f"crop={pixels['width']}:{pixels['height']}:'{expressions['x']}':'{expressions['y']}'"
    timeline = {"clock": "absolute_source_seconds", "entries": entries,
                "transitions_inside_cut": active, "initial_pixels": initial,
                "x_expression": expressions["x"], "y_expression": expressions["y"]}
    return graph, initial, timeline


def _text_layout(draw, text, font_path, box, *, max_size, min_size):
    """Fit complete Unicode text; wrap unusually long tokens rather than clip."""
    from PIL import ImageFont
    max_width, max_height = box
    for size in range(max_size, min_size - 1, -2):
        font = ImageFont.truetype(str(font_path), size)
        lines = []
        for paragraph in text.splitlines():
            line = ""
            for token in paragraph.split():
                proposed = f"{line} {token}".strip()
                if draw.textlength(proposed, font=font) <= max_width:
                    line = proposed
                    continue
                if line:
                    lines.append(line)
                    line = ""
                for char in token:
                    if line and draw.textlength(line + char, font=font) > max_width:
                        lines.append(line)
                        line = ""
                    line += char
            if line:
                lines.append(line)
        wrapped = "\n".join(lines)
        bounds = draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=12, align="center", stroke_width=2)
        if bounds[2] - bounds[0] <= max_width + 4 and bounds[3] - bounds[1] <= max_height:
            return wrapped, font, bounds
    raise PipelineError("Question or credit is too long for the fixed Q&A template")


def _legacy_question(draw, question, bold_path, highlight_phrase):
    from PIL import ImageFont
    size = 60
    font = ImageFont.truetype(str(bold_path), size)
    while draw.textlength(question, font=font) > 960 and size > 32:
        size -= 2
        font = ImageFont.truetype(str(bold_path), size)
    if draw.textlength(question, font=font) > 960:
        raise PipelineError("Use a shorter question for the reference's single-line header")
    bounds = draw.textbbox((0, 0), question, font=font)
    x = (1080 - draw.textlength(question, font=font)) / 2
    y = 270 - (bounds[3] - bounds[1]) / 2 - bounds[1]
    runs = [(question, (250, 252, 254, 255))]
    if highlight_phrase:
        before, after = question.split(highlight_phrase, 1)
        runs = [(before, (250, 252, 254, 255)), (highlight_phrase, (255, 203, 132, 255)), (after, (250, 252, 254, 255))]
    cursor = x
    for text, color in runs:
        draw.text((cursor, y), text, font=font, fill=color)
        cursor += draw.textlength(text, font=font)
    layout = {"text": question, "font_size": font.size, "font_path": str(bold_path),
        "bounds": [x, y + bounds[1], cursor, y + bounds[3]], "highlight_phrase": highlight_phrase}
    layout.update(layout_version=LEGACY_QUESTION_LAYOUT, lines=[{
        "text": question, "start": 0, "end": len(question), "bounds": layout["bounds"]}])
    return layout


def _dominant_question(draw, question, bold_path, highlight_phrase):
    """Fit whole words into at most two lines; never alter canonical wording."""
    from PIL import Image, ImageDraw, ImageFont
    canonical = _canonical_question(question)
    explicit = [_canonical_question(part) for part in question.splitlines()]
    if len(explicit) > 2 or any(not part for part in explicit):
        raise PipelineError("dominant-v1 requires at most two nonempty question lines")
    highlight = None
    if highlight_phrase:
        first = canonical.index(highlight_phrase)
        highlight = (first, first + len(highlight_phrase))
    boundaries = [match.start() for match in re.finditer(" ", canonical)]
    weak_endings = {"a", "an", "the", "of", "to", "and", "or", "in", "on", "with"}
    for size in range(88, 71, -2):
        font = ImageFont.truetype(str(bold_path), size)
        if len(explicit) == 2:
            candidates = [explicit]
        elif draw.textlength(canonical, font=font) <= 960:
            candidates = [[canonical]]
        else:
            candidates = [[canonical[:at], canonical[at + 1:]] for at in boundaries]
        fitting = []
        for lines in candidates:
            records, offset, valid = [], 0, True
            for index, line in enumerate(lines):
                bounds = draw.textbbox((0, 0), line, font=font)
                advance = draw.textlength(line, font=font)
                # Center the visible glyphs, including bearings/Unicode accents.
                x = (1080 - (bounds[2] - bounds[0])) / 2 - bounds[0]
                top = (140, 238)[index] if len(lines) == 2 else 270 - (bounds[3] - bounds[1]) / 2
                y = top - bounds[1]
                actual = [x + bounds[0], top, x + bounds[2], y + bounds[3]]
                if (advance > 960 or actual[2] - actual[0] > 960 or actual[0] < 60 or
                        actual[2] > 1020 or actual[1] < 0 or actual[3] > 355 or
                        (records and records[-1]["bounds"][3] + 12 > actual[1])):
                    valid = False
                    break
                records.append({"text": line, "start": offset, "end": offset + len(line),
                    "draw_position": [x, y], "bounds": actual, "advance": advance})
                offset += len(line) + 1
            if not valid:
                continue
            widths = [row["advance"] for row in records]
            balance = abs(widths[0] - widths[-1])
            # Avoid an awkward dangling function word and, when similarly balanced,
            # preserve a highlighted phrase as a unit. No semantic rewriting occurs.
            split = records[0]["end"]
            penalty = 90 if len(lines) == 2 and lines[0].split()[-1].lower().strip(",;:") in weak_endings else 0
            if len(lines) == 2 and highlight and highlight[0] < split < highlight[1]:
                penalty += 70
            fitting.append((balance + penalty, records))
        if not fitting:
            continue
        records = min(fitting, key=lambda item: item[0])[1]
        white, peach = (250, 252, 254, 255), (255, 203, 132, 255)
        for row in records:
            line, start, end = row["text"], row["start"], row["end"]
            x, y = row["draw_position"]
            # Paint the whole shaped line for each color through a glyph mask.
            # This retains kerning, combining marks and the exact glyph bounds.
            mask = Image.new("L", (1080, 356), 0)
            ImageDraw.Draw(mask).text((x, y), line, font=font, fill=255)
            white_mask = mask.copy()
            row["highlight_spans"] = []
            if highlight and max(start, highlight[0]) < min(end, highlight[1]):
                left, right = max(start, highlight[0]) - start, min(end, highlight[1]) - start
                x1 = x + draw.textlength(line[:left], font=font)
                x2 = x + draw.textlength(line[:right], font=font)
                # A full-line highlight includes overhanging edge glyphs.
                if left == 0:
                    x1 = row["bounds"][0]
                if right == len(line):
                    x2 = row["bounds"][2]
                color_mask = mask.crop((int(math.floor(x1)), 0, int(math.ceil(x2)), 356))
                ImageDraw.Draw(white_mask).rectangle((int(math.floor(x1)), 0, int(math.ceil(x2)) - 1, 355), fill=0)
                draw.bitmap((int(math.floor(x1)), 0), color_mask, fill=peach)
                row["highlight_spans"].append({"start": start + left, "end": start + right,
                    "text": line[left:right], "x": [x1, x2]})
            draw.bitmap((0, 0), white_mask, fill=white)
        return {"text": canonical, "display_text": "\n".join(row["text"] for row in records),
            "layout_version": DEFAULT_QUESTION_LAYOUT, "font_size": size, "font_path": str(bold_path),
            "bounds": [min(row["bounds"][0] for row in records), min(row["bounds"][1] for row in records),
                       max(row["bounds"][2] for row in records), max(row["bounds"][3] for row in records)],
            "lines": records, "highlight_phrase": highlight_phrase,
            "highlight_span": list(highlight) if highlight else None}
    raise PipelineError("Question cannot fit dominant-v1 in two lines at the readable 72px minimum; "
                        "use a shorter faithful question or a different explicit line break")


def _decorate_captions(caption_info, question, credit, *, speaker_name=None, highlight_phrase=None,
                       question_layout=DEFAULT_QUESTION_LAYOUT):
    """Use measured regions and typography from the attached Hasina reference."""
    from PIL import Image, ImageDraw, ImageFont
    bold_path = next((p for p in REFERENCE_BOLD_FONTS if p.is_file()), Path(caption_info["font_path"]))
    static = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(static)
    draw.rectangle((0, 0, 1079, 355), fill=(13, 19, 24, 255))
    draw.rectangle((0, 1584, 1079, 1919), fill=(13, 19, 24, 255))
    layouts = {}
    question_layout = _question_layout_version(question_layout)
    canonical = _canonical_question(question)
    highlight_phrase = _canonical_question(highlight_phrase) if highlight_phrase is not None else None
    if highlight_phrase is not None and (not highlight_phrase or highlight_phrase not in canonical):
        raise PipelineError("highlight_phrase must occur in the question")
    layouts["question"] = (_legacy_question(draw, canonical, bold_path, highlight_phrase)
        if question_layout == LEGACY_QUESTION_LAYOUT else
        _dominant_question(draw, question, bold_path, highlight_phrase))
    footer = [("credit", credit, 1717, (960, 64), 28, 22, (186, 192, 196, 255), caption_info["font_path"])]
    if speaker_name:
        footer.insert(0, ("speaker", speaker_name, 1662, (960, 64), 42, 30, (250, 252, 254, 255), bold_path))
    for name, text, center_y, box, maximum, minimum, color, font_path in footer:
        wrapped, font, bounds = _text_layout(draw, text, font_path, box, max_size=maximum, min_size=minimum)
        width, height = bounds[2] - bounds[0], bounds[3] - bounds[1]
        pos = ((1080 - width) / 2 - bounds[0], center_y - height / 2 - bounds[1])
        draw.multiline_text(pos, wrapped, font=font, fill=color, spacing=12, align="center")
        layouts[name] = {"text": wrapped, "font_size": font.size, "bounds": [pos[0] + bounds[0], pos[1] + bounds[1], pos[0] + bounds[2], pos[1] + bounds[3]]}
    assets = Path(caption_info["overlay_path"]).parent
    static.save(assets / "blank.png")
    cue_record = json.loads((assets / "cues.json").read_text())
    caption_font = ImageFont.truetype(str(bold_path), 42)
    for index, cue in enumerate(cue_record["cues"]):
        # Reuse the existing timed groups, rewrap by actual width at the reference size.
        tokens = cue["text"].split()
        lines, line = [], ""
        for token in tokens:
            proposed = f"{line} {token}".strip()
            if line and draw.textlength(proposed, font=caption_font) > 940:
                lines.append(line)
                line = token
            else:
                line = proposed
        if line:
            lines.append(line)
        cue["text"] = "\n".join(lines)
        card = static.copy()
        cue_draw = ImageDraw.Draw(card)
        box = cue_draw.multiline_textbbox((0, 0), cue["text"], font=caption_font, spacing=8, align="center", stroke_width=2)
        width, height = box[2] - box[0], box[3] - box[1]
        position = ((1080 - width) / 2 - box[0], 1465 - height / 2 - box[1])
        cue_draw.multiline_text(position, cue["text"], font=caption_font, fill=(255, 255, 255, 255),
            spacing=8, align="center", stroke_width=2, stroke_fill=(0, 0, 0, 255))
        card.save(assets / f"cue-{index:04d}.png")
    cue_record["visual_style"] = {"font_path": str(bold_path), "font_size": 42, "center_y": 1465, "stroke_width": 2, "card": False}
    (assets / "cues.json").write_text(json.dumps(cue_record, ensure_ascii=False, indent=2) + "\n")
    Path(caption_info["srt_path"]).write_text("\n\n".join(
        f"{i}\n{_timestamp(c['start'])} --> {_timestamp(c['end'])}\n{c['text']}"
        for i, c in enumerate(cue_record["cues"], 1)) + "\n", encoding="utf-8")
    ass_path = Path(caption_info["ass_path"])
    header = ass_path.read_text().split("[Events]", 1)[0]
    header = header.replace("Style: Default,Arial Unicode MS,62,", "Style: Default,Arial,42,")
    header = header.replace(",-1,0,0,0,100,100,0,0,1,4,1,2,90,90,300,1", ",-1,0,0,0,100,100,0,0,1,2,0,2,70,70,435,1")
    ass_path.write_text(header + "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n" + "\n".join(
        f"Dialogue: 0,{_timestamp(c['start'], ass=True)},{_timestamp(c['end'], ass=True)},Default,,0,0,0,,{_ass_escape(c['text'])}"
        for c in cue_record["cues"]) + "\n", encoding="utf-8")
    layouts["subtitles"] = cue_record["visual_style"]
    return layouts


def _correct_transcript(transcript, corrections):
    result = copy.deepcopy(transcript)
    if corrections is None:
        return result
    if not isinstance(corrections, dict) or any(not isinstance(k, str) or not isinstance(v, str) or not k or not v for k, v in corrections.items()):
        raise PipelineError("subtitle_corrections must map exact source words to corrected words")
    for segment in result.get("segments", []):
        if segment.get("words"):
            for word in segment["words"]:
                token = str(word.get("word", "")).strip()
                word["word"] = corrections.get(token, word.get("word", ""))
            segment["text"] = " ".join(str(w["word"]).strip() for w in segment["words"])
        else:
            segment["text"] = " ".join(corrections.get(w, w) for w in str(segment.get("text", "")).split())
    return result


def render_qa_reel(video_path, transcript, output_dir, *, start, end, question, credit, crop=None, subtitle_corrections=None,
                   speaker_name=None, highlight_phrase=None, crop_schedule=None, question_layout=DEFAULT_QUESTION_LAYOUT):
    """Render one new 1080×1920 MP4 and save its exact recipe and caption assets.

    Returns a manifest dict containing ``video_path`` and ``manifest_path``.
    The output directory must not exist. This function performs no publishing.
    """
    for label, value in (("question", question), ("credit", credit)):
        if not isinstance(value, str) or not value.strip():
            raise PipelineError(f"{label} must be nonempty text")
    if speaker_name is not None and (not isinstance(speaker_name, str) or not speaker_name.strip()):
        raise PipelineError("speaker_name must be nonempty text")
    if highlight_phrase is not None and (not isinstance(highlight_phrase, str) or not highlight_phrase):
        raise PipelineError("highlight_phrase must be text")
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in (start, end)) or start < 0 or end <= start:
        raise PipelineError("Require finite 0 <= start < end")
    question_layout = _question_layout_version(question_layout)
    source = Path(video_path).expanduser().resolve()
    if not source.is_file():
        raise PipelineError("Q&A rendering requires an existing local source file")
    media = probe(source)
    if end > media["duration"] + 0.01:
        raise PipelineError("Selected answer ends after the source video")
    crop_graph, pixels, crop_timeline = _crop_filter(crop, media["width"], media["height"], start, end,
        crop_schedule, source_duration=media["duration"])
    corrected = _correct_transcript(transcript, subtitle_corrections)
    output = Path(output_dir).expanduser().absolute()
    try:
        output.mkdir(parents=True, exist_ok=False)
    except FileExistsError as exc:
        raise PipelineError(f"Output directory already exists: {output}") from exc
    captions = write_clip_captions(corrected, start, end, output / "captions.ass", output / "captions.srt")
    layouts = _decorate_captions(captions, question.strip(), credit.strip(), speaker_name=speaker_name, highlight_phrase=highlight_phrase,
        question_layout=question_layout)
    _validate_overlay(captions["overlay_path"])
    graph = (
        f"[0:v:0]{crop_graph},"
        "scale=1080:1228:force_original_aspect_ratio=increase:force_divisible_by=2:reset_sar=1,"
        "crop=1080:1228,pad=1080:1920:0:356:color=0x0d1318,setsar=1[base];"
        "[base][1:v:0]overlay=0:0:format=auto:eof_action=repeat[final]"
    )
    partial, destination = output / ".reel.partial.mp4", output / "reel.mp4"
    command = [ffmpeg_executable(), "-hide_banner", "-loglevel", "error", "-nostdin", "-n", "-ss", str(start),
               "-protocol_whitelist", "file,pipe", "-i", str(source), "-protocol_whitelist", "file,pipe", "-f", "concat", "-safe", "1", "-i", captions["overlay_path"],
               "-t", str(end - start), "-filter_complex", graph, "-map", "[final]", "-map", "0:a:0?",
               "-r", "30", "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"]
    if media["has_audio"]:
        command += ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "48000"]
    command += ["-movflags", "+faststart", "-map_metadata", "-1", str(partial)]
    _run(command)
    actual = probe(partial)
    if (actual["width"], actual["height"], actual["video_codec"]) != (1080, 1920, "h264") or abs(actual["duration"] - (end - start)) > 0.15:
        raise PipelineError("Rendered Q&A video dimensions, codec or duration failed validation")
    if media["has_audio"] and actual["audio_codecs"] != ["aac"]:
        raise PipelineError("Rendered Q&A video is missing AAC audio")
    with destination.open("xb") as target, partial.open("rb") as src:
        shutil.copyfileobj(src, target)
    partial.unlink()
    manifest = {"schema_version": 1, "template_version": TEMPLATE_VERSION, "created_at": datetime.now(timezone.utc).isoformat(),
                "question_layout": question_layout, "status": "rendered", "publication_status": "not_published", "source_path": str(source), "source_sha256": sha256_file(source),
                "start": start, "end": end, "question": question, "credit": credit, "speaker_name": speaker_name,
                "highlight_phrase": highlight_phrase, "crop": crop, "crop_pixels": pixels,
                "crop_schedule": crop_schedule, "crop_timeline": crop_timeline,
                "subtitle_corrections": subtitle_corrections or {}, "captions": captions, "text_layout": layouts,
                "media": actual, "video_path": str(destination), "video_sha256": sha256_file(destination), "manifest_path": str(output / "manifest.json")}
    with (output / "manifest.json").open("x", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
    return manifest
