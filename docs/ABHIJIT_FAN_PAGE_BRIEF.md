# Abhijit Iyer-Mitra fan-page Reels — working brief

This brief was supplied by the user as a handoff from a separate agent run. The user subsequently attached the actual finished `AIM_Hasina_Reel.mp4`; its metadata and visual composition have now been inspected in this workspace. The separate MLX kit and the shortlisted audio endpoints remain uninspected.

The user subsequently clarified that the reusable product is the [question-and-answer workflow for any speaker](QA_REEL_WORKFLOW.md). This page is one source-session example; it does not make the pipeline Abhijit-specific.

## Project and output

- Unofficial Instagram fan page for Abhijit Iyer-Mitra.
- Turn long YouTube interviews into punchy Reels on an M4 Mac mini with 16 GB RAM.
- Deliver the actual rendered **1080 × 1920 MP4** for review.
- Use original footage and voice, readable subtitles below, and a credit naming the show/publisher and interview date.
- Put one short, attention-grabbing question at the top and keep it visible throughout the Reel.
- Open directly on Abhijit's answer. Skip the host repeating the displayed question, except when the exchange itself adds value.
- Prioritize surprising answers, disagreements, and high-stakes questions. Retain qualifications that change his meaning.
- Match the finished sample's tighter crop on Abhijit; do not assume the reusable kit's wider default matches it.

## Source episode

User-identified source: Times of India interview, **20 November 2026**.

[YouTube episode](https://youtu.be/W0z42xLi_8c)

The interview date and publisher are supplied by the user and have not been independently verified here.

## Existing reference artifacts

- [Finished reference Reel](https://chatgpt.com/library?file_id=libfile_fde3_f-6815b8b1a7388191b8c4d9bee04d28b9_fc97cda702b0819190bda1c5b4368ad7&account_id=personal)
- [Separate reusable Mac pipeline](https://chatgpt.com/library?file_id=libfile_fde3_f-5088d08f9d2081919ba479bc0c9ddc5d_fc97cda702b0819190bda1c5b4368ad7&account_id=personal)

Finished reference hook: **“Civil war if Hasina is executed?”**

Source range supplied by the user: **23:36.8–23:55.4**, approximately 19 seconds. The attached finished MP4 is **18.666 seconds**, **1080 × 1920**, **24 fps**, with H.264 video and AAC audio. Four actual frames have been inspected; [the measured visual reference](QA_VISUAL_REFERENCE.md) records its fixed regions, bold peach/white question, outlined subtitles without a card, and separate speaker/source footer. The default `qa-v2-reference` adapter follows this composition with a crop calibrated to each new camera setup.

The separate kit reportedly takes a local video, uses MLX Whisper for transcription, Ollama for candidate selection/hooks, and FFmpeg for rendering. It supports automatic selection, exact timestamp cuts, and subtitle corrections. Its installation on the user's Mac and Instagram publishing remain pending according to the handoff.

This repository has a different, already tested `faster-whisper`/CTranslate2 + Ollama + FFmpeg pipeline and now a dedicated `qa-v2-reference` visual adapter. The linked MLX kit itself remains uninspected and separate; do not present this code as that kit or claim identical source-camera footage.

## Next Reel — priority 1

Hook: **“Could Bangladesh become Pakistan 2.0?”**

- Source start: **24:17.4**.
- Tentative end: **approximately 25:01.2**.
- Open on Abhijit's immediate **“No.”**
- Keep the host's pushback and Abhijit's explanation.
- Check the final endpoint against the original audio before rendering; it is not an approved exact endpoint yet.
- Reuse the inspected reference composition and calibrate this moment's speaker crop from actual source frames.
- Deliver the rendered MP4 for review.

When the user asks for **the next Reel**, start with this moment.

## Following Reel — priority 2

Hook: **“Is Bangladesh siding with Pakistan?”**

- Source start: **16:14.4**.
- Tentative end: **approximately 16:47.7**.
- End after he finishes distinguishing arms purchases from a political alliance.
- Preserve the qualification and confirm the endpoint against the audio.

## State and boundaries

The handoff alone does not request the next Abhijit Reel. Its two shortlisted moments remain unrendered here. The user has since requested a separate Sushant Sareen example and supplied the actual Abhijit reference to guide its visual revision.

Permission to repost the publisher's footage is unconfirmed. Publishing is not configured or authorized by this handoff. Keep source attribution and reuse status attached to draft artifacts.
