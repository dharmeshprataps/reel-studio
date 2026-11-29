# DEC-0005 — Larger persistent Q&A question with versioned legacy behavior

- Date/timezone: **29 November 2026, Asia/Kolkata**.
- Status: **Accepted user design** after actual [preview #26](https://github.com/dharmeshprataps/reel-studio/issues/26). User response: “Looks good let’s keep it this way.” Source implementation, exact-head independent review and bounded local activation are separate evidence under [ticket #27](https://github.com/dharmeshprataps/reel-studio/issues/27).
- Extends the question typography documented in [QA_VISUAL_REFERENCE.md](../QA_VISUAL_REFERENCE.md); the inspected historical reference remains recorded. No publishing or schedule policy changes.

## Decision and rationale

Use `question_layout: dominant-v1` for new Q&A production and the direct render adapter. Keep `template_version: qa-v2-reference` for the existing fixed header/video/footer composition. A separate typography version avoids reinterpreting saved recipes and rejecting existing camera profiles.

The accepted question starts at 88px bold, in at most two complete-word lines within 960px. The approved example is “Why can’t India” / “cut China out?” at visible glyph tops 140/238 in the 1080×356 header, near-white RGB 250,252,254 and peach RGB 255,203,132. One-line questions remain centered near y270. Prefer a balanced fitting word boundary, avoid dangling function words and avoid splitting emphasis when comparably balanced; one explicit newline is an editorial override. This deterministic wrapping does not guarantee semantic understanding.

Measure actual glyph bounds and allow at least 12px between two lines. Reduce by 2px only as needed to a readable72px floor. If the complete question cannot fit, ask for a shorter faithful question or different explicit break through a clear error. Never truncate, rewrite, create a third line, split an unbreakable word or silently return to tiny text. Preserve every canonical word and punctuation mark; map the first exact highlight interval across wrapped lines without automatically extending emphasis to adjacent punctuation.

Resolve new-run layout as explicit CLI/API override, then profile field, then dominant default. Resolve revision as explicit override, then saved top-level recipe field, then `legacy-single-v1` when missing; an embedded old profile cannot override that fallback. Reject unknown versions. Save explicit layout and actual line/font/glyph-bound evidence in recipes/manifests so revisions do not inherit a future implicit default or stale wrapping metadata.

## Alternatives and consequences

Keeping the historical 60px single line would not implement the accepted stronger title. Increasing a single line alone forces long questions back to very small type. Changing the composition template version would break compatible camera profiles and old recipes. The chosen separate field preserves their earlier 60-to32 single-line branch while enabling intentional migration with `--question-layout dominant-v1`.

Question space is finite: some longer questions now fail at 72px rather than rendering as tiny text. Editorial shortening remains a deliberate human choice. Font availability can affect widths; the established bold-font fallback is retained and actual font path and measurements are recorded. Cropping, subtitles, footer, model/backend and encoding are unchanged by this decision.

## Verification and operating boundary

Focused tests cover accepted glyph geometry/colors, complete wording, accents/combining glyphs, explicit breaks, spanning emphasis, unfit text, persistence across subtitle frames, version resolution, old-recipe fallback and intentional CLI migration. A fresh proof rerenders cached Reel 132 from its saved source/transcript with unchanged 2419.4–2446.55 cut and crop schedule, no downloads/discovery/ASR and `--no-library`. It explicitly emphasizes `cut China out?` to match the approved preview's punctuation; this does not broaden other saved phrases.

Actual source/render hashes, decoded media metadata, sample frames and separate-agent review are local ignored evidence in `output/question-header-default-20261129/`. A successful encode or full decode does not claim audio audition, factual verification or publication. The GitHub source workflow stops at an independently reviewed PR; the separately authorized bounded local adoption is recorded by the coordinator without merging the PR or restarting a service.

## Revisit trigger

Revisit on a new user-approved title design, a meaningful Unicode/font-layout defect, or evidence that readable questions regularly cannot fit. Add a superseding decision when the accepted design changes; preserve old layout versions and saved recipe behavior.
