# Project working rules

The current product direction is a reusable **question-and-answer Reel workflow for any speaker**. The Abhijit fan-page handoff is one example, not a restriction on the project.

## Project organization and handoffs

- Start a fresh chat by reading `docs/START_HERE.md`, `docs/CURRENT_STATE.md`, and the relevant brief under `subprojects/`.
- Use focused work areas for Project Hub, Clip Production, Library & Review, Publishing & Reliability, Analytics & Insights, and Reach Research. They share this existing workspace and the single live `data/reel-library.sqlite3` catalogue; do not create competing publisher/database copies for new chats.
- Treat saved status documents as dated orientation. Refresh live service/queue state before operational actions, and update the handoff after material changes.
- Coordinate method-level edits in shared `instagram_queue.py` and shared routes in `library_server.py` across review and publishing work. New area chats should onboard read-only before beginning a concrete task.

## Context checkpoints and compaction

- The user's 29 November 2026 rule is to begin a durable checkpoint at **70% observed context usage**, finish it by **75%**, then compact using a supported control when available. Read `docs/CONTEXT_HANDOFF.md`; do not claim exact percentages, threshold enforcement or a completed compaction without verified evidence from the current surface.
- Record new accepted designs and their rationale in `docs/decisions/` when accepted; do not defer their only record until the usage threshold. Before compaction, verify those records are current and keep proposals explicitly proposed. Update `docs/CURRENT_STATE.md` and the relevant area brief, and record the actual ticket/PR/head, artifacts, worker ownership, evidence, uncertainties and exact next action in a local ignored session checkpoint. Preserve pending source changes and review status; saving a checkpoint does not authorize a commit, merge or deployment.
- If context usage is unavailable, checkpoint proactively at meaningful milestones and before long phases; record the signal as unavailable rather than inventing a percentage. If compaction control is unavailable, state the limitation. Suggest `/compact` only when verified as supported by that particular surface.
- After compaction, read fresh project instructions and the saved checkpoint, reconcile actual worker/queue/PR state before mutating anything, and resume the recorded next action without duplicating agents or reopening completed work. Handoffs contain Keychain references, never credential values. [DEC-0003](docs/decisions/0003-context-checkpoint-compaction.md) records this accepted policy and its verification limits.

## Engineering tickets, agents, resources and decisions

- Use the private `dharmeshprataps/reel-studio` GitHub repository for issues, code and pull requests, and the local Vikunja engineering board for the synchronized visual queue. Read `docs/DEVELOPMENT_WORKFLOW.md` and `ops/development/COORDINATOR.md` before queue work.
- On 29 November 2026, the user instructed: "always create a ticket for all these tasks from now on". Before substantive work on any requested Reel Studio task, find and reuse its scoped GitHub issue or create one. This includes clip production/revisions, investigations, operations, research and code/documentation work. Link the ticket in the work record and handoff. Ordinary questions and status answers do not require artificial work items.
- Deduplicate by a stable task key and the actual requested outcome; reuse the same ticket for the same scope and link a separate ticket for distinct follow-up work. Explicit user requests are not limited by the coordinator's two-candidate daily automatic-discovery cap. See [DEC-0002](docs/decisions/0002-ticket-first-intake.md) and the tracked [Reel task #14](https://github.com/dharmeshprataps/reel-studio/issues/14) and [download investigation #15](https://github.com/dharmeshprataps/reel-studio/issues/15).
- Keep content and operational tasks manually owned (`execution:manual`) unless separately authorized for another execution path. Creating, synchronizing or changing a ticket's stage does not add `agent:eligible`/`agent:research`, grant live permissions, approve media or extend the user's task scope. The engineering coordinator must not dispatch manual tickets.
- The user's 29 November 2026 instruction requires different sub-agents for **ticket creation/intake, formal research, implementation and independent review**. The coordinator delegates and reconciles; it does not fill these substantive worker roles. Apply this to manual work as well as recurring engineering work, including small documentation tasks. A concise local research handoff is sufficient when external research is unnecessary; a Ready label does not replace that stage.
- Give each role the relevant existing issue/scope, repository or worktree, prior-stage evidence, operating rules, skills/resource indexes and available tools/connectors. Record actual canonical worker identities, intake/evidence references and resources used/unavailable. Tool access is inherited from the environment; a manifest cannot grant a missing capability or broaden authority. Planned random agent labels and a shared GitHub account do not prove independence. See [DEC-0004](docs/decisions/0004-distinct-role-agents.md).
- Before new automatic claims, verify `scripts/reel_development_dispatch.py capabilities` reports role-policy version 1. If the installed source lacks that capability, hold new claims and report the deployment gap; do not fall back to the old planner or change the timer. Preserve existing active/uncertain recovery and historical evidence without inventing old role identities.
- The user authorized recurring queue checks with separate intake, research, implementation and code-review agents. Use durable claims under `data/development/`, isolated Git checkouts, at most two active workers and one implementer, and a different reviewer tied to the actual current PR head. Never reset active/uncertain work from a timer or stale board state.
- Code changes stop at a reviewed pull request. This workflow does not authorize automatic merge, deployment, new access, live catalogue or Instagram operations, or changes to existing publishing/review/research schedules. Operational work needs its ticket's separately accepted scope.
- Curate useful references under `resources/` and record accepted important decisions under `docs/decisions/`. Link evidence and ticket/PR identities, distinguish proposals from accepted decisions, and supersede earlier decisions explicitly. The current repository is private; a tracked directory does not authorize a public website or a repository visibility change.

## Analytics and insights

- Start from `subprojects/analytics-insights/BRIEF.md` and `docs/ANALYTICS.md`. Use the project-local skills under `.agents/skills/reel-analytics-*` for syncing, interpretation, and experiment design.
- Analyze the local snapshot history by default. Only an explicit sync or the existing publisher's periodic metrics refresh contacts Meta; reports, exports, and status checks must work without Meta or Keychain access.
- Preserve collection times, per-metric availability, definitions, and provenance. Missing data is not zero. A legacy latest row is one observation, not recoverable historical data.
- Lifetime snapshots are cumulative: never sum repeated snapshots, add per-Reel reach and call it unique account reach, or label a snapshot difference as an official daily metric.
- Compare publication ages and coverage before ranking performance. Separate observations, interpretations, and proposed experiments. Small samples do not establish causality or the best posting time.
- Analytics work does not authorize publication, review approvals, paid promotion, or schedule changes. Keep credentials out of saved reports and skills.
- Use the shared knowledge catalogue described in `docs/MANAGEMENT_DATA_MODEL.md` for saved reports/conclusions and their evidence. Standard analytics CLI reports register automatically; import authored insights with `scripts/reel_knowledge.py sync-workspace` and read back the linked records before claiming completion.

## Review priorities and parameter history

- Read `docs/REVIEW_PRIORITIES.md` and the latest saved review plan before changing an insight-led order. The portal's `/#priorities/PLAN_ID` keeps its exact baseline, parameters, evidence and reasons; do not replace it with an untracked new list.
- Keep editorial gates, provisional performance hypotheses and measurement rules distinct. A subtitle repair or changed render affects readiness, not the audience-performance judgment behind its saved position.
- Record an authorized change as a new immutable plan with its predecessor, change type and reason. New-performance-evidence changes require additional actual snapshot IDs and a stated comparison window. Parameter/policy changes require an explicit strategy version; preserve previous definitions and positions.
- Do not promote or demote from an early zero, unmatched post ages, missing metrics or the same evidence relabelled as new learning. Reconsideration and corrections can be recorded explicitly. Never invent older ranking history, numeric weights or view forecasts that were not recorded.
- A saved review order does not itself approve a Reel, change publisher scores or alter the posting schedule. Use the existing version-bound review and publishing gates.

## Reach research and strategy feedback

- Use `subprojects/reach-research/BRIEF.md` and the project-local `reel-reach-research` skill to connect published guidance to actual Reel evidence. Keep source notes, dated research digests, and channel recommendations locally.
- Use the user's local Firecrawl service. Record search/read failures and incomplete coverage; do not silently switch to hosted retrieval or describe known older guidance as newly published research.
- Distinguish publication, update, first-seen, and retrieval dates. Deduplicate by canonical URL and compare meaningful content changes. First-run sources are a baseline, not proof of what was published since a previous run.
- Attribute article claims, preserve study sample/methodology limits, and label our interpretation and proposed tests separately. Compare recommendations to cached metrics and inspected assets; do not claim a strategy caused our results from four unevenly aged posts.
- Permission to reuse source footage does not establish Meta recommendation eligibility or original-content status. Preserve the standing permission declaration and verify platform-specific conclusions separately.
- Save recommendations with evidence, confidence, concrete action, metric/window, and status. Research does not itself change publishing, review approvals, the posting schedule, or live profile settings.
- Save explicit account-scoped `recommendations.json` beside research reports and import sources/reports/recommendations with `scripts/reel_knowledge.py sync-workspace`. Keep stable recommendation IDs and validated exact Reel/version/job/snapshot links. The database is the management record; files remain readable artifacts. Preserve managed status decisions and historical evidence rather than inferring structured records from Markdown or rebinding old reports to newer source versions.

## Keep editing runs focused

- Read `docs/QA_REEL_WORKFLOW.md` for the operating contract and `docs/QA_PIPELINE.md` for the dedicated CLI.
- Use `qa run URL --profile PROFILE --output-dir NEW` for Q&A production. It defaults to one MP4. Keep generic `run` highlight experiments separate from this product path.
- Choose the workflow from the task: an already selected moment, discovery from a new interview, or revision of an existing Reel.
- When a question and timestamps are supplied, use that moment. Do not run whole-episode discovery, generic virality ranking, or regenerate a shortlist.
- Pass known moments with `--start`, `--end`, and `--question` together. Exact mode retains those boundaries; correct uncertain subtitles rather than assuming an automatic audio review occurred.
- Reuse the cached source and transcript. Recognize only the selected neighborhood with enough before/after context when transcription is needed.
- For a new YouTube source, use original-language YouTube captions first: prefer creator-provided captions, then automatic captions. Run local full-source ASR only if those captions are missing or unusable. Do not silently use translated captions or imply that estimated cue timings are measured word timings.
- Check captions before downloading audio. Discovery must return actual source-aligned question/answer units, with original question evidence, rather than isolated interesting sentences. Model-proposed source IDs must be validated and timestamps derived from the source text.
- Spot-check and correct only the selected answer when captions are uncertain. Existing usable cached transcripts should be reused without repeating recognition.
- For a revision to wording, subtitles, crop, or credits, regenerate only affected assets and the rendered output.
- Use `qa revise RECIPE --output-dir NEW` for revisions, reusing the saved source/transcript and making no download, discovery, or ASR calls for visual-only edits.
- Keep the working model/backend and encoding settings stable during routine editing. Broad benchmarking, model comparisons, dependency upgrades, and pipeline redesign belong in a separate improvement task. Make only a targeted fix when necessary to finish the requested clip.
- Default to one finished MP4 for review before expanding a batch. Honor an explicit request for a batch.
- Completion means the actual rendered MP4 has been inspected and delivered; a transcript, shortlist, code change, or successful command alone is not the deliverable.

## Editorial format

- One short question remains visible at the top for the whole Reel. New Q&A renders use `question_layout: dominant-v1`: up to two word-boundary lines, 88px bold with a readable 72px floor; request a shorter faithful question if it cannot fit. Saved recipes without that field revise as `legacy-single-v1`; use `--question-layout dominant-v1` only for an intentional style change. See [DEC-0005](docs/decisions/0005-dominant-question-layout.md).
- Open on the answer speaker directly. Retain the host's question or pushback only when it adds context, disagreement, humor, or meaning.
- Keep original footage and voice, readable subtitles, and show/publisher/date credit.
- Preserve qualifications and the completed answer even when a shorter cut would sound more dramatic.
- Prefer one clear question and one coherent answer. Do not pad a complete short answer to satisfy the generic pipeline's default 20-second minimum.
- Treat speaker, source, crop, question, and credit as job inputs. Reuse a calibrated visual template across speakers.

## References and implementation truth

- The attached `AIM_Hasina_Reel.mp4` has been inspected. Use the measured composition in `docs/QA_VISUAL_REFERENCE.md` and the default `qa-v2-reference` template; calibrate the crop for each source camera.
- The linked MLX kit and this repository's faster-whisper/CTranslate2 pipeline are separate implementations until inspected and deliberately integrated.
- `config/qa_reel.example.json` is an editorial specification, not a CLI profile. Actual reusable CLI camera profiles are in `config/profiles/`; `--speaker` and `--crop` override their corresponding defaults. Keep episode dates out of reusable camera profiles and attach known date metadata to the episode instead.
- The dedicated `clip_pipeline.qa_reel.render_qa_reel` adapter implements the persistent question, normalized static crop, subtitles, and credit. It does not perform face detection, active-speaker tracking, or automatic cutaway handling. Calibrate the crop for a new camera before claiming matching framing.
- Reuse the adapter and a saved `recipe.json` for Q&A revisions. Its `qa-v2-reference` layout follows the inspected reference's fixed regions, bold question with optional peach emphasis, outlined subtitles without a card, and separate speaker/source credit. Describe this as a composition match; speakers, camera footage, and source-specific crop differ.
- Treat speaker roles inferred from transcript context as uncertain. Source alignment and successful encoding do not prove an editorially complete answer, factual accuracy, listened audio, or inspected footage. Use the generated sample frames and original audio for review; preserve review flags honestly.
- Preserve the user's sourcing/reuse status. A local edit request does not request publishing.
- On 27 November 2026, the user explicitly stated: "I have already taken permission for every youtube video i give you" for this project's Instagram reposting workflow. Record this as the user's permission declaration for sources they explicitly supply, and do not ask for the same declaration again. Keep the declaration's provenance honest; it is not an independently inspected licence. This does not cover sources independently discovered by the system or override a later source-specific restriction.
- Explicit user instructions take precedence over these defaults, including research/tool preferences.
