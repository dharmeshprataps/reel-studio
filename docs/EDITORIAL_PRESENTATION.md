# Contextual captions and recurring series

New Instagram jobs use `clip_pipeline.editorial_presentation` to compose a caption from the current question, source credit/date, public full-interview reference, optional reviewed premise/series, and an evidence-oriented discussion prompt. This implements the profile plan's caption/continuity change while preserving the original Q&A media and review gates.

The caption composer makes no model, download or recognition call. It does not turn an interviewee's assertion into an independently verified fact. Missing curated context falls back to the supplied question and attribution; the generic discussion prompt adds no factual claim. Publication dates are labelled **Published**. An independently supplied interview date is separately labelled **Interview**; unknown dates stay unknown.

## Explicit reviewed metadata

`config/instagram_editorial.json` contains the current account scope, recurring topic labels and five reviewed context records for Reels34/37/38/39/42. Every context record is bound to its exact MP4 SHA256, original YouTube identity and exact question. A changed render or question stops that copy being reused. An existing `editorial_presentation` object inside a future recipe can use the same record contract; it still needs the exact render hash and source binding. Recipe metadata is not an approval.

Each context record has `id`, `render_sha256`, `source_url`, `question`, `reviewed_context:true`, `topic`, `context`, optional `discussion_prompt`, and `source_evidence` with `source_range:[start,end]` and a source quote. Record a transcript path and honest inspection limitations too. An editor must inspect the retained source/context and preserve meaningful qualifications before setting `reviewed_context`. The boolean and quote are provenance, not automated fact-checking or proof of a full audio audition.

Current labels are diplomacy, economic power, defence, regional politics, institutions and information/influence. They are assigned explicitly; the system does not guess a topic or factual summary from keywords. The current source-backed premises attribute the argument to Abhijit Iyer-Mitra and retain the distinction between a claim and proof where relevant. Other speakers and sources use the same contract.

## Snapshot behavior

The planner and manual-test job creator snapshot the composed caption and its editorial provenance in `instagram_jobs`. **Existing scheduled/published jobs are not rewritten** when this configuration changes. The saved MP4, hash, source permission and approval are also untouched. An existing published caption needs a deliberate Instagram edit. Caption text is not a guarantee of recommendation originality or reach.

The complete question and source attribution are kept within the 2,200-character limit. Optional paragraphs are omitted whole if necessary; source credit and qualification-bearing context are not clipped mid-sentence. An overlong mandatory attribution produces a visible planning error rather than silently losing credit.

Changing configuration affects future job creation after the running service loads the new Python code. Source-bound copy can be disabled with `enabled:false`; generic question, attribution, source reference and discussion prompt remain. Do not restart the managed service while a publication is active. This change neither posts a test nor changes the five daily slots.

## Deliberately amending a scheduled caption

An explicit request to update still-scheduled captions can use `scripts/reel_caption_presentation.py`. It previews by default; `--apply` saves the amendment. Supply the exact job/account/Reel/version/hash and a review/authorization note:

```sh
.venv/bin/python scripts/reel_caption_presentation.py JOB_ID \
  --account-id ACCOUNT_ID --reel-id REEL_ID --version-id VERSION_ID \
  --sha256 APPROVED_RENDER_SHA256 --note 'Source review and authorization basis'
```

After inspecting the preview, repeat the same command with `--apply` when the request authorizes it. The helper makes no Meta or Keychain call. It only accepts an **unclaimed scheduled** job on the unchanged connected account, with the current approved version, confirmed source rights, matching actual MP4 hash and exact source-bound reviewed context. Claimed/processing/published/failed/uncertain jobs are skipped. There is no arbitrary-caption argument or fallback to unreviewed context.

The current caption, new caption, time, actor, note and exact identity are retained in `metadata.caption_amendments`, alongside the current presentation evidence. An immediate SQLite transaction serializes this with worker claims: a claim that won the race is excluded; a subsequent claim sees the new caption. Reapplying identical copy makes no further amendment/event. The scheduled time, delivery status, video, approval and permission records are unchanged.

## Current handoff

Caption previews for the five exact versions are saved at `output/branding/profile-20261128/suggested-reel-captions.json` for the parent task's deliberate Instagram edits. Reels34 and39 still have editorial holds; good caption copy does not remove those holds. Custom covers and pins are separate profile assets; this module does not upload a cover, change a Reel's video, create a public file host or alter Meta API parameters.

On **28 November 2026**, after the user's explicit request to apply the profile plan, the scoped local helper amended **job7/Reel38/version40** and **job8/Reel42/version44** while each was still unclaimed and scheduled. Readback confirmed only caption, metadata and update timestamp changed. The original12:00/15:00 IST slots, approval/media fingerprints and delivery states were preserved. Each job contains one prior/new-caption audit event; the separate evidence artifact is `output/branding/profile-20261128/scheduled-caption-amendments.json`. No publication or replanning call was made.
