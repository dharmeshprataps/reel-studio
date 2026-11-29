# YouTube intake diagnosis: bzF_YlBablU

Recorded **29 November 2026 (Asia/Kolkata)** for [engineering ticket #15](https://github.com/dharmeshprataps/reel-studio/issues/15). This is a research finding and a proposed follow-up plan. It does not change downloader configuration or authorize an automatic third-party fallback.

The local extractor was refused during metadata extraction; the video itself remained playable and its original English captions remained readable in YouTube's normal browser interface. The user-requested Vidssave workflow subsequently produced a usable local MP4. These are different request routes. Their different results do **not** establish which client, network origin, session handling, or attestation mechanism caused the difference.

## Observed evidence

Source: [China Vs India: Borders, Ocean, Business](https://www.youtube.com/watch?v=bzF_YlBablU), DefenceHQ / Times Of India, published 28 November 2026. Title, publisher, date, and player duration were checked through YouTube's normal browser interface and oEmbed. Detailed source manifests remain in the local ignored intake bundle.

| Route | Result and evidential limit |
| --- | --- |
| Local public yt-dlp metadata/caption intake | Returned “Sign in to confirm you’re not a bot.” One ordinary repeat of the same public metadata route also failed. The saved errors do not identify the exact rejecting HTTP endpoint, status, or internal cause. |
| Normal YouTube browser | Playback worked without login; the original English auto-generated transcript was exported. This proves captions existed, although the CLI reported them unavailable through its own failed route. |
| YouTube native Download | Displayed “Download unavailable.” Browser playback alone did not expose a supported file export: the video used a blob/MediaSource URL and the browser media export failed. |
| User-requested Vidssave UI | Listed 1080p at 575.18 MB, then rejected it against a displayed 500 MB cap and offered an app. No app was installed. The 720p option, listed at 289.06 MB, prepared successfully; the standard Download Now link delivered the file. These are UI observations, not a verified account of its backend. |

The delivered file was independently checked with `ffprobe` and SHA-256. It is **1280 × 720, H.264 video with AAC audio, 3026.92 seconds, 352,748,299 bytes**. The final size differs from the site's estimate; retain actual file measurements instead of promoting UI estimates to metadata. Its duration is consistent with the visible YouTube player duration of 3026.941 seconds. Codec/duration/hash checks do not establish lossless fidelity or review every frame.

The local ignored intake bundle retains the acquired-source manifest, SHA-256, original caption/media errors and machine-readable diagnosis. Media and private run artifacts are excluded from the portable repository. Browser/Vidssave observations are the operating agent's direct observations supplied to this diagnosis; this research pass did not repeat those interactions.

## What our implementation actually does

`clip_pipeline/youtube.py` uses the project virtual environment's yt-dlp module. `_inspect_info` calls `--dump-single-json --skip-download` before media acquisition. `fetch_youtube_captions` in `clip_pipeline/youtube_captions.py` calls that same function before selecting caption tracks. Therefore this failure occurred **before caption selection or caption/media byte transfer**. It is not evidence that this episode has no captions, that FFmpeg failed, or that its media is DRM protected.

The inspected command has these options:

```text
.venv/bin/python -m yt_dlp --ignore-config --no-playlist --no-warnings
  --socket-timeout 30 --retries 2
  --js-runtimes node:/opt/homebrew/bin/node
  --dump-single-json --skip-download -- https://www.youtube.com/watch?v=bzF_YlBablU
```

No cookies, custom player-client/PO-token arguments, or proxy options appear in this captured command. `--ignore-config` excludes ordinary user configuration; `--no-warnings` reduces diagnostic visibility. No new YouTube request was made for this research pass.

Read-only environment checks found **yt-dlp 2026.11.23**, **Node v26.8.1**, and **yt-dlp-ejs 0.8.0**. The installed yt-dlp metadata declares exactly `yt-dlp-ejs==0.8.0` for its default dependency group. The official EJS guide requires a supported runtime plus companion scripts, accepts Node 22+, and requires explicit Node enablement. Our inspected setup satisfies those basic presence/version conditions. This does not prove that a challenge executed or succeeded during the rejected request. [Official EJS setup guide](https://github.com/yt-dlp/yt-dlp/wiki/EJS)

## Explanation and remaining uncertainty

**High confidence:** the browser, local CLI, and Vidssave download workflow are distinct routes with demonstrably different outcomes in this run. Vidssave prepared a downloadable file/link through its own service interface; we did not simply extract the YouTube browser's blob URL. Whether that service fetched, cached, proxied, or otherwise assembled the media is unknown.

**Plausible, unconfirmed explanations:** different request clients, session state, challenge handling, network origin, or previously prepared/cached media could explain the result. yt-dlp's FAQ explains that media requests can depend on IP, cookies, headers, and protocol, so successful playback in one context does not guarantee an extracted URL works in another. The generic error here does not establish an IP block, rate limit, missing login, or a particular client defect. [Official yt-dlp FAQ](https://github.com/yt-dlp/yt-dlp/wiki/FAQ#i-extracted-a-video-url-but-it-does-not-play-on-another-machine--in-my-web-browser)

The PO Token guide describes client-dependent attestation requirements for player, media-server, and subtitle requests, with changing enforcement. That is relevant background, **not a diagnosis of this failure**: the retained evidence neither records a PO-token-specific failure nor shows what Vidssave uses. We did not inspect its private APIs, obtain tokens, export authentication cookies, or attempt to bypass a check. [Official PO Token Guide](https://github.com/yt-dlp/yt-dlp/wiki/PO-Token-Guide)

## Bounded follow-up proposal

1. Keep successful acquisitions and original captions cached with route, source identity, file hash, actual codec/size/duration, and any failure reason. Resume editing from this acquired file; repeating full-source downloads or transcription adds no value to this episode.
2. In a separately scoped implementation, distinguish metadata-request refusal from genuinely absent captions. Stop automatic retry loops on a bot/sign-in refusal and offer an existing local file import with a clear resumable state.
3. For one controlled future diagnostic, preserve a sanitized version/runtime/dependency record and warnings without changing clients, credentials, network routes, or attestation. Redact signed URLs, cookies, tokens, visitor identifiers, and request headers before saving logs. This can establish whether an ordinary compatibility failure is present; it may still leave the refusal unexplained.
4. Check official dependency compatibility before proposing any targeted maintenance. Do not assume a general upgrade or a different JS runtime will fix this run: Node and matching EJS were already present. No package or command was changed here.
5. Keep user-requested third-party acquisition/manual import explicit rather than silently making this site the default. Its current quality/size limits, estimates, availability, and backend handling are not a stable service contract. Test a prospective integration on its documented interface and acceptance criteria in a separate ticket scope before adopting it.

No extractor/provider fallback, CAPTCHA interaction, new authentication, service restart, live catalogue change, schedule change, or publishing action was performed by this research task. The user's standing reuse-permission declaration remains recorded elsewhere; this transport diagnosis makes no independent licensing finding.

## Research provenance

Official primary sources above were fetched afresh through the approved local Firecrawl service on **29 November 2026, Asia/Kolkata** (28 November UTC). Readiness was `ok`; all three reads returned HTTP 200, zero failed/incomplete documents, and no truncation. Content checks were heuristic, not factual validation. No hosted fallback was used. Displayed wiki edit dates: EJS and PO Token Guide, 12 July 2026; FAQ, 18 November 2025. These are retrieval-time documentation observations, not newly published guidance or a guarantee of future behavior.
