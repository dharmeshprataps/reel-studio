# Platform feasibility

Checked on 2026-11-25 using the reviewed Local Web Crawler API on this Mac. This is a documentation check, not a successful live account integration or an app approval.

## YouTube Shorts

The official [`videos.insert` reference](https://developers.google.com/youtube/data/reference/rest/v3/videos/insert) documents authenticated video uploads and metadata such as title, description, privacy, and `publishAt`. The upload scope includes `youtube.upload`.

The official [resumable upload guide](https://developers.google.com/youtube/data/guides/using_resumable_upload_protocol) describes saving an upload session URI, querying interrupted upload status, and resuming from the reported position.

Implementation consequence: preserve the resumable session and returned video ID, set privacy explicitly, and distinguish successful transfer from processing and publication. This is a practical candidate for the first adapter. Shorts classification, media constraints, account capability, and the current authorization requirements still need checks during implementation.

## Instagram Reels

Meta's [content publishing guide](https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login/content-publishing/) documents publishing to professional accounts. For Instagram Login, it lists an Instagram user access token and the `instagram_business_basic` and `instagram_business_content_publish` permissions.

Reels use a media container with `media_type=REELS`, followed by publication through `media_publish`. The guide documents container status checks and a `content_publishing_limit` endpoint. The media URL route requires media accessible to Meta; resumable upload availability depends on the login flow.

Implementation consequence: choose and verify one login flow, persist container IDs, and use the account's reported publishing capacity. Treat `FINISHED` as ready for publication; `PUBLISHED` represents the published state. Hosting or upload setup remains to be selected; no public endpoint was created for this project.

## TikTok

The local crawler returned HTTP 503 for both the official [Content Sharing Guidelines](https://developers.tiktok.com/doc/content-sharing-guidelines/) and [Content Posting API getting-started page](https://developers.tiktok.com/doc/content-posting-api-get-started/). Local search also failed to provide usable official evidence.

Current result: **requirements unresolved**. Do not assume that a private unattended cross-posting tool will qualify for the desired API flow. Verify application eligibility, creator interaction/consent requirements, permissions, account access, publication status handling, and media requirements before implementing the adapter or promising unattended TikTok delivery.

TikTok remains a product target. Its adapter is an explicit feasibility milestone.

## Retrieval record

| Requested page | Result |
| --- | --- |
| YouTube upload reference | HTTP 200; content heuristic passed |
| YouTube resumable upload guide | HTTP 200; content heuristic passed |
| Instagram content publishing | HTTP 200; content heuristic passed |
| TikTok sharing guidelines | HTTP 503; target HTTP error |
| TikTok posting API getting started | HTTP 503; target HTTP error |

The connected app requested reauthentication. Research continued through the reviewed local API at `127.0.0.1:3012`, which reported ready. No hosted retrieval fallback was used. A passing content heuristic checks retrieval readiness; it is not an account eligibility test.

## Integration order

Proposed sequence: finish automatic clip creation, prove publication and reconciliation on one authorized YouTube account, add Instagram through a verified professional account flow, and resolve TikTok eligibility before enabling that destination. Keep destination adapters independent so one unavailable integration does not stop the others.
