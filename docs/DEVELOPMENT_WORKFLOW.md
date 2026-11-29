# Reel Studio development board and agent workflow

This document defines the engineering workflow requested on 29 November 2026. The target is a local, open-source Vikunja board at **http://127.0.0.1:8880/** linked to the private GitHub repository **`dharmeshprataps/reel-studio`**. It manages development work; the live Reel catalogue and publisher keep their existing responsibilities.

The local board is deployed at **http://127.0.0.1:8880/projects/2/12**, linked to the private [GitHub repository](https://github.com/dharmeshprataps/reel-studio). Twelve scoped issues and corresponding board cards are present. The **Reel Studio engineering queue** hourly heartbeat (`reel-studio-engineering-queue`) targets the dedicated **Reel Studio — Engineering Coordinator** task. The runtime gate is enabled. The first real implementation and independent-review handoff passed as recorded below; a scheduled prompt alone is not completion evidence.

## Systems and ownership

| System | Record it owns |
| --- | --- |
| GitHub Issues | Canonical ticket scope, acceptance criteria, dependencies, agreed research, discussion and linked pull requests |
| GitHub branches and pull requests | Exact code changes, implementation validation, review comments and merge history |
| Local Vikunja board | Visual work stages and links to the corresponding GitHub issue/PR |
| `data/development/queue.sqlite3` | Coordinator claims, role ownership, leases, attempts and durable handoff/review evidence |
| `data/reel-library.sqlite3` | Existing sources, Reels, versions, reviews, publishing, analytics, insights and strategy records |
| `config/development_backlog.json` | Portable initial ticket specification; an import artifact, not a second editable issue tracker |

The engineering claim database is deliberately separate from the business catalogue. A development coordinator must not instantiate a publisher against a copied catalogue, read production credentials or modify operational records while claiming a ticket. The board's own application database is also separate; link engineering work to relevant Reel/report IDs when useful without copying private analytics or media into GitHub.

GitHub is the scope and stage authority. Change a ticket's single `stage:*` label through GitHub or the board CLI; the next synchronization updates Vikunja. Board-only drag changes are reconciled to GitHub rather than granting execution permission. A coordinator checks the current issue, dependencies, explicit eligibility, allowed paths and its own durable claim before dispatch. Conflicting or missing state is surfaced for reconciliation instead of guessed.

## Ticket and stage contract

Each ticket has a stable key, area, kind, priority, problem, acceptance criteria, allowed paths, checks, dependencies, scope and risk. Operational work is explicitly identified. The initial backlog contains one low-risk documentation ticket in `ready`, with the other items in `research`; they are future work and not completed features.

The user expanded intake coverage on **29 November 2026**: **"always create a ticket for all these tasks from now on"**. Every substantive requested task starts by finding/reusing its scoped GitHub issue or creating one before work begins. This includes clips and revisions, investigations, operations, research, code and documentation. Keep its actual issue link with the work record, resulting artifacts and handoff. Ordinary questions and status answers do not need tickets merely to increase the count.

Deduplicate using a stable task key plus the requested outcome and scope. Reuse an issue for continued work on that same outcome; link a separate issue when a new moment, investigation or follow-up is distinct. The two-per-day limit applies only to unsolicited candidate discovery by the recurring coordinator. It does not limit explicit user requests or replace their intake. If GitHub intake is unavailable, record the blocker and do not claim that a ticket exists.

Coverage and execution are separate. Content and operational tickets are manually owned (`execution:manual`) and do not gain `agent:eligible` or `agent:research` as a side effect of creation or synchronization. The engineering coordinator skips manual tickets. A Ready stage alone does not grant automatic execution, and an issue never extends the user's authorization to live data, media approvals, publishing, services, credentials or schedules. Existing authorization for a requested local edit remains the edit's authority; the ticket records it.

[Reel production #14](https://github.com/dharmeshprataps/reel-studio/issues/14) (`REEL-bzF_YlBablU-001`) and [download investigation #15](https://github.com/dharmeshprataps/reel-studio/issues/15) (`RS-YOUTUBE-VIDSSAVE-DIAGNOSIS`) are verified manually owned examples. [Policy issue #16](https://github.com/dharmeshprataps/reel-studio/issues/16) and accepted [DEC-0002](decisions/0002-ticket-first-intake.md) preserve this change to intake; they do not claim a new automated execution capability.

| Stage | Meaning and exit evidence |
| --- | --- |
| `inbox` | Captured request or discovered problem; check for duplicates and identify an owner |
| `research` | Gather local evidence and primary-source documentation; produce options, limitations and a proposed scope |
| `researched` | Research has been saved and linked; acceptance criteria and remaining decisions are explicit |
| `ready` | Scope is accepted, dependencies are satisfied and agent eligibility is explicitly granted where applicable |
| `doing` | A bounded implementation claim is held by one agent in an isolated branch/worktree |
| `code_review` | A PR, exact head SHA, relevant checks and an implementation handoff are ready for an independent reviewer |
| `changes_requested` | Review findings are linked to the reviewed head; an implementer must address or explain each finding |
| `awaiting_merge` | Independent review and required checks pass for the current head; merge/deployment remains a separate decision |
| `done` | Acceptance is met and completion is verified; a code ticket requires its intended merge, while a research-only ticket can close with accepted findings |
| `blocked` | The concrete blocker, owner and next required input or external change are recorded |

Use labels such as `agent:eligible`, a role/stage label and an area label to make selection inspectable. `agent:eligible` permits only the ticket's defined work. It does not authorize profile edits, publication, production migrations, permission changes, paid services or additional recurring tasks.

## Multi-agent roles

The coordinator owns queue reconciliation and dispatch. It does not act as the independent reviewer of work it implemented. It claims no more than **two workers at a time**, with **at most one implementation worker**. This keeps code edits coordinated and avoids a parallel load of heavy media/model jobs on the 16 GB Mac.

The roles are:

- **Researcher:** reproduce or investigate the problem, read applicable project rules, gather primary evidence using local sources and the user's local crawler, and refine an issue into a reviewable proposal. Research can create focused tickets under the authorized development scope after deduplication. It does not silently promote operational work to eligible implementation.
- **Implementer:** claim one accepted ticket, create a dedicated branch/worktree, change only agreed paths, run relevant offline checks, commit and open a linked PR. Save a handoff naming the exact revision, checks, remaining risks and acceptance evidence.
- **Reviewer:** inspect the PR's actual diff and acceptance criteria independently, verify its exact head SHA, run or assess meaningful checks and record findings. Any new commit invalidates the earlier review's applicability to the current head until reviewed again.
- **Coordinator:** reconcile board/issues/claims, dispatch the appropriate role, record results and recovery state, and stop duplicate or conflicting work.

A researcher may conclude that no code change is justified. A reviewer may request changes. Neither outcome is failure to meet an implementation quota. Preserve the reason and evidence instead of cycling the same unsupported idea through new tickets.

## Recurring queue checks

The intended cadence is **hourly**, using one existing-or-new development coordinator automation for this scope. It is separate from the Reel-review and reach-research schedules. Queue checking is not a second Instagram publisher or metrics collector.

Each run should:

1. Read the root rules, this workflow, the current queue configuration and the relevant work-area brief.
2. Reconcile issue/board state and existing claims before creating or selecting work. Reuse stable ticket keys and provider IDs to avoid duplicate issues or board cards.
3. Check active worker count, dependencies, eligibility, accepted scope and allowed paths. Claim atomically with an owner, role, token, expiry and attempt record.
4. Start a separate role-specific agent or focused task with the issue URL and a bounded objective. An hourly check must not create a second worker for a still-valid claim.
5. Keep the claim current while real work continues, then record exact artifacts, PR/head SHA and next stage. Explicitly record an error or concrete blocker when work cannot continue.
6. Reconcile expired claims with actual task/branch/PR state before retrying. A timeout alone is not evidence that the prior worker stopped safely.
7. Dispatch independent review for the current PR head. Move to `awaiting_merge` only when the exact reviewed head satisfies the required evidence.

No automatic merge, deployment, production database migration, service restart or live publisher/profile action is enabled by this workflow. Such work needs its own accepted scope and the applicable project/user authorization. Do not solve a queue blockage by bypassing publication gates or copying production secrets into an agent worktree.

## Isolation and review evidence

The live workspace contains media, OAuth callback material and the catalogue. The GitHub repository and agent worktrees must contain the portable source/configuration examples only. Ignore local databases, backups, caches, generated media, credential files, environment files and private runtime reports. Never stage an entire live workspace without checking the actual included files.

Tests use temporary catalogues, fixture media and fake providers/credentials. Documentation-only work normally needs a focused diff and link/content review rather than an implementation-mirroring test. Keep heavy model/download/render checks separate unless the ticket requires them.

Every code review records the issue, PR, commit SHA, reviewer role identity, relevant checks, findings and decision. An implementation's own passing checks are useful evidence; they do not substitute for independent review. A new head SHA needs a new review decision. Research citations retain source URLs, retrieval dates and limitations.

## Board deployment choice

Vikunja is an AGPLv3 application with its API and frontend bundled in one deployable image. Its official SQLite example persists `/db/vikunja.db` and `/app/vikunja/files`; use separate volumes and bind the web port to loopback. The chosen release is **2.8.0**, with the image pinned to its immutable digest in deployment configuration. Do not reconfigure the existing Firecrawl VM or expose a public listener merely to receive GitHub webhooks.

The GitHub connection can use outbound authenticated polling and explicit issue/PR links. Native two-way GitHub synchronization is not claimed. A connector must preserve issue identity, record sync failures and reconcile conflicts without replacing the canonical issue's scope. Credentials belong in an appropriate local credential store or restricted runtime secret location, excluded from GitHub and ordinary logs.

Official references inspected for setup:

- [Vikunja installation](https://vikunja.io/docs/installing/): bundled API/frontend and single-container deployment.
- [SQLite Docker example](https://vikunja.io/docs/full-docker-example/#sqlite): persistent database/files and container configuration.
- [API v2](https://vikunja.io/docs/api-v2/): current API, runtime OpenAPI specification and conditional requests; use the deployed instance's exact API specification.
- [Vikunja 2.8.0 release](https://github.com/go-vikunja/vikunja/releases/tag/v2.8.0).
- [Vikunja license](https://github.com/go-vikunja/vikunja/blob/v2.8.0/LICENSE).
- [CLI, dump and restore](https://vikunja.io/docs/cli/): operational backup/restore facilities; a backup command is not a scheduled backup policy.

## Handoff and completion

Record the actual board project/view URLs, GitHub issue/PR IDs, automation ID and evidence bundle after bootstrap verification. Update the relevant area brief and `docs/CURRENT_STATE.md` when material development work is completed. The GitHub issue, PR and coordinator record must agree about the exact result and next action.

Existing business operations keep their own records and permissions. The user-facing strategy ledger remains immutable, review approvals remain version-bound, and the existing five-slot Instagram schedule remains separate from engineering automation.

### Verified first handoff — 29 November 2026 IST

- [Issue #1 / RS-001](https://github.com/dharmeshprataps/reel-studio/issues/1) produced [draft PR #13](https://github.com/dharmeshprataps/reel-studio/pull/13), changing only the stale README paragraph. Implementation run `eea37b90eb7d4903b84fd7d4f7a18fee` was bound to `/root/readme_implementation` in an isolated branch.
- A different `/root/readme_independent_review` agent inspected the actual diff and acceptance criteria at full head `073547ec88d5f06cc7785b83bf79bfdc1b7a1438`. Review run `ed88ea4c2e2f4951aaab5db7b9c5d9de` recorded an approved verdict; the attributed [review comment](https://github.com/dharmeshprataps/reel-studio/pull/13#issuecomment-7245258221) explicitly distinguishes an agent verdict from a GitHub approval by another account. The ticket is **Awaiting merge**; it was not merged or deployed.
- [PR CI](https://github.com/dharmeshprataps/reel-studio/actions/runs/46185784878) passed at that head. Initial main and the two setup-fix commits also passed CI; latest verified setup run [46186115251](https://github.com/dharmeshprataps/reel-studio/actions/runs/46186115251) covers `8d7e5076a191db24d47385c39f320989341433d2`.
- The first sweep also completed separate backup research for [issue #2](https://github.com/dharmeshprataps/reel-studio/issues/2#issuecomment-7245275547), run `e7a0b1d5badb46eb822eb0b733775303`. Three disposable-fixture database restores passed integrity/relationship/hash checks; the ticket is **Researched** for triage. [Curated notes](../resources/engineering/backup-recovery.md) preserve the proposal and limits. This does not install a production backup system.
- A real repeated synchronization exposed HTTP 304 on an already-applied Vikunja update. The connector now treats only PUT/PATCH 304 as a no-op, retains existing bucket identities, and replays the same saved outcome. Focused regression tests and an independent review passed; no replacement implementation worker was created.
