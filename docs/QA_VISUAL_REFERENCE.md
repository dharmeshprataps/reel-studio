# Inspected Q&A Reel visual reference

The user supplied the actual finished **AIM_Hasina_Reel.mp4** after reviewing the first Sushant Sareen draft. Its composition is the basis for the default **`qa-v2-reference`** template in `clip_pipeline/qa_reel.py`.

Reference file: [AIM_Hasina_Reel.mp4](../.codex-attachments/b79efa6a-4598-40d7-a9b1-dd5de32c2c44/0b24be82-c140-4bc0-88c9-86dedb695984/AIM_Hasina_Reel.mp4).

FFprobe metadata: **1080 × 1920**, **18.666016 seconds**, **24 fps**, H.264 video and AAC audio. Actual frames at **0.5, 5, 10, and 17.5 seconds** were inspected; extracted evidence is in `output/reference-aim-hasina/`.

The reference uses three fixed regions. It is not a full-frame portrait with text floating over the top and bottom. The four inspected samples retain the same regions and static text; no animation or transition is visible in those samples.

| Element | Observed reference | Default adapter calibration |
| --- | --- | --- |
| Header background | Full width, y0–355; dark approximately `#0d1318` | Same fixed region and background |
| Question | One centered line low in the header; visible glyph bounds x93–989, y248–293; bold sans serif, approximately 60px | Bold single-line question centered near y270; starts at 60px and shrinks to fit a short question |
| Question emphasis | “Civil war” in peach, approximately `#fdc982`; remaining text near-white | Optional `highlight_phrase` in peach RGB255,203,132; remaining text near-white |
| Video | Sharp, full-width speaker footage at y356–1583, 1228px tall | Source-specific crop fills 1080 × 1228 at y356; no blurred border |
| Subtitles | Bold white with black outline, no card; approximately 44px font; example glyph bounds y1447–1485 | 42px bold white with 2px black outline, centered near y1465; timed groups wrap only when needed |
| Footer background | Full width from y1584 to bottom, same dark color | Same fixed region and background |
| Speaker name | Separate bold white line; example glyph bounds y1642–1681, approximately 42px font | `speaker_name`, bold 42px, centered near y1662 |
| Source detail | Separate gray show/publisher/date line; example glyph bounds y1704–1729, approximately 28px; gray near `#bac0c4` | `credit`, 28px, centered near y1717 |

The question has no underline and the subtitles have no translucent panel. The footer intentionally leaves substantial empty space below its two text lines. Font sizes above are visual estimates for the reference, not identification of its original font file. The adapter uses an available bold sans serif and the project's Unicode font fallback.

In the first inspected frame, the reference speaker's head occupies approximately x325–785 and y470–1100, around 630px high. This guides crop density and headroom rather than fixing the same normalized rectangle for every speaker. The Sushant Sareen source uses the normalized crop `{"x": 0.32, "y": 0.02, "width": 0.484, "height": 0.98}`. Recheck any new camera setup, subject movement, and source cutaways against actual rendered frames.

```python
from clip_pipeline.qa_reel import render_qa_reel

result = render_qa_reel(
    local_video, transcript, fresh_output_dir,
    start=answer_start, end=answer_end,
    question="Is Iran China’s new Pakistan?",
    speaker_name="Sushant Sareen",
    credit="Times Axis · Faultline · Published 24 Nov 2026",
    highlight_phrase="new Pakistan",
    crop={"x": 0.32, "y": 0.02, "width": 0.484, "height": 0.98},
)
```

This calibration follows the reference's **composition**, typography hierarchy, and color treatment. Different speakers, source footage, lighting, and camera angles remain visible. The repository's export stays at its established 30 fps; the reference's 24 fps is recorded above without claiming identical encoding.

The separate linked MLX Whisper/Ollama/FFmpeg kit has **not** been inspected or integrated. This reference inspection does not change the selected transcription backend, source text, answer boundaries, or reuse status, and does not authorize publishing.
