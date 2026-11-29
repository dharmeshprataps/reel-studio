# Focused question-and-answer Reel workflow

## Product

Make a repeatable short-form edit for **any speaker**:

```text
One on-screen question → direct answer → necessary explanation/qualification → clean ending
```

Fixed output: 1080 × 1920 MP4, original footage/voice, a persistent top question, focused speaker framing, readable subtitles, and show/publisher/interview-date credit.

Use the dedicated CLI in [QA_PIPELINE.md](QA_PIPELINE.md): `qa run URL --profile PROFILE --output-dir NEW` discovers and renders one draft by default; `qa run` with `--start`, `--end`, and `--question` renders an exact known moment; `qa revise RECIPE --output-dir NEW` changes a saved edit without discovery or recognition. Use `qa batch MANIFEST --output-dir NEW` for an explicitly reviewed batch with local cached inputs and checkpointed per-clip results. Q&A commands register their outputs in the local SQLite Reel library by default; see [LIBRARY_API.md](LIBRARY_API.md). The generic `run` command remains a separate highlight workflow.

Speaker identity, question, source, crop position, credit, and cut range vary by job. [DEC-0005](decisions/0005-dominant-question-layout.md) records the accepted larger question from preview #26. New renders default to `dominant-v1`; recipes lacking an explicit layout revise with the historical `legacy-single-v1`. Use `--question-layout dominant-v1` for an intentional migration. Questions that cannot fit faithfully in two lines at 72px require a shorter faithful question; never truncate or silently shrink further. The default `qa-v2-reference` composition is calibrated against the attached, inspected reference described in [QA_VISUAL_REFERENCE.md](QA_VISUAL_REFERENCE.md). Reuse its fixed layout and calibrate the crop for each source camera.

## Three task paths

| Task | Required work | Work to skip |
| --- | --- | --- |
| A moment is already selected | Use `qa run` with the exact-cut trio; load cached source/transcript; check the answer and endpoint; correct subtitles; render and inspect. With no usable transcript/captions, recognize only its neighborhood | Full-source transcription, discovery, generic ranking, and new hook variants when the hook is already supplied |
| Find moments in a new interview | Use `qa run`; fetch/cache original-language captions before audio, preferring creator-provided over automatic captions; use local ASR only if missing/unusable; discover source-aligned question/answer pairs; refine selected neighborhoods; render one unless a batch is requested | Unnecessary whole-source recognition, open-ended topic searches, and ranking unrelated interesting sentences |
| Revise an existing Reel | Use `qa revise`; load its recipe; change only the requested hook, crop, subtitle transcript, credit, or boundary; reuse other assets; render again | Downloads, discovery, or speech recognition for visual-only changes |

## Candidate record

Each candidate should be one question/answer unit, with:

- The original question and proposed short on-screen wording.
- Answer speaker and answer start/end on the source clock.
- Enough source context to assess referents, disagreement, and qualifications.
- Any host exchange that must remain and the reason it matters.
- Qualifications that cannot be removed without changing meaning.
- Show/publisher/date credit and the original source reference.

Do not use a generic sentence-level score as the main editorial objective. Prefer surprising answers, disagreements, specific explanations, and high-stakes questions that make sense within the retained answer. A question hook must be faithful to the answer.

A typical working target is roughly 15–45 seconds, with longer cuts allowed when needed for meaning. This is an editing preference, not a hard runtime rule. The supplied 18.6-second reference illustrates why the generic 20-second minimum must not govern this format.

## One-time setup

1. Reuse the inspected reference MP4 and its recorded measurements. The separate linked MLX kit remains uninspected and is not required to run this repository's renderer.
2. Choose one working local implementation. Preserve the existing working backend unless a concrete requirement calls for a change.
3. Calibrate the persistent-question box, speaker crop, subtitle position/font, credit line, and export settings.
4. Render one representative clip, inspect its actual video/audio, and freeze that template version.

The attached `AIM_Hasina_Reel.mp4` has been inspected at four positions and its metadata verified. The dedicated `clip_pipeline.qa_reel.render_qa_reel` adapter implements the default `qa-v2-reference` composition: a bold persistent question with optional peach emphasis, using the user-accepted `dominant-v1` layout (up to two complete-word lines, 88px down to a 72px readability floor), full-width focused footage between y356 and y1584, grouped 42px outlined subtitles without a card, and separate speaker-name/source-detail lines. This follows the reference's composition; different speakers, camera footage, and source crops prevent an identical image. The generic fit/blur/stack renderer remains available separately. `config/qa_reel.example.json` records the editorial specification and is not consumed as a CLI job preset. Actual CLI camera profiles live in `config/profiles/`; they store speaker/camera defaults without hardcoding a date for all future episodes.

The adapter takes a local source file and a transcript with absolute source timestamps. Its output directory must be new. `crop` is a normalized source rectangle with `x`, `y`, `width`, and `height`; an omitted crop uses the whole frame. `speaker_name` supplies the bold footer name, `credit` supplies the smaller show/publisher/date detail, and optional `highlight_phrase` must occur in the question. Pass a corrected transcript for occurrence-specific subtitle fixes. It writes `reel.mp4`, `captions.srt`, PNG overlay assets, and `manifest.json`. The `qa` CLI adds a saved selected transcript, `recipe.json`, run report, full decode checks, and beginning/middle/end sample frames. For direct Python use, save the exact inputs yourself when a repeatable revision is needed. Label a YouTube upload date as **Published** unless the interview date is independently known.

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

The crop above is a source-specific example, not a universal speaker position. Calibrate each new camera setup from actual frames, then reuse it for that source session.

Static cropping does not detect faces, track active speakers, or follow cutaways. Q&A discovery validates source row references and timestamps, but speaker roles remain inferred from transcript context rather than acoustic identification. Neither a model's editorial judgment nor a machine decode check establishes that the answer's meaning has been preserved; inspect retained context, qualifiers, audio, and rendered frames before delivery. Automatic outputs retain `needs_visual_review` until that review is performed.

## Routine delivery

1. Load the source session and saved template.
2. Load the selected moment, or discover question/answer candidates only if requested.
3. Read/listen to the local neighborhood. Start on the answer and finish the meaningful thought.
4. Correct subtitles only for the retained speech. Keep names and source qualifications faithful.
5. Render the actual MP4. Check crop, full-time question visibility, subtitle timing/readability, credit, sound, and cut boundaries.
6. Deliver the MP4 with its source range and concise notes. Save the exact recipe so revisions are inexpensive.

For YouTube discovery, captions supply the first source text. They do not remove the need to inspect the retained answer and its qualifications. Correct names or uncertain words in that neighborhood; use a short local ASR pass when necessary. Download only the media needed for refinement/rendering, and reuse cached files. Retain caption provenance (creator-provided or automatic), language, and timing basis. Some caption tracks have cue times without word offsets; mark any derived word timing as estimated.

Routine editing should not turn into model benchmarking or architecture work. When a technical issue blocks delivery, make the smallest relevant fix and return to the clip.

## First supplied example

The [Abhijit handoff](ABHIJIT_FAN_PAGE_BRIEF.md) remains an example source session. If the user asks for its next Reel, use **“Could Bangladesh become Pakistan 2.0?”**, starting at **24:17.4**, with an audio-verified endpoint near **25:01.2**. Inspect approximately **24:10–25:10** for context, preserve his initial “No,” and retain the host's pushback and explanation. The reference's visual composition is now inspected; this next clip's exact endpoint and source crop still require verification.
