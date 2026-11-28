# DEC-0002 — Ticket-first intake for requested Reel Studio work

- Date and timezone: **29 November 2026, Asia/Kolkata**.
- Status: **Accepted by the user** as an operating policy. This documentation change does not establish new runtime automation.
- Requirement provenance: the user instructed, **"always create a ticket for all these tasks from now on"**, while requesting Reel production and a related download investigation.
- Decision owner: the user; project agents maintain the scoped intake record.
- Actual issue: [#16 — Make ticket creation the default for all requested Reel Studio work](https://github.com/dharmeshprataps/reel-studio/issues/16). The implementation PR and independent review are recorded by that ticket when created; no future PR identity is assumed here.
- Related decision: [DEC-0001](0001-development-workflow.md). This extends its intake coverage; its engineering execution limits and permissions remain in force.
- Supersedes: none. Any later policy change requires an explicit superseding record.

## Context

The initial engineering workflow describes automatic candidate discovery and engineering worker eligibility. Direct clip-production, research and operational requests can have separate authorization and manual ownership. Without a common intake rule, meaningful work and its evidence can remain only in chat, and a daily discovery cap could be mistaken for a cap on the user's explicit requests.

The user has now required ticket coverage for all such requested work. An intake record must make scope and ownership traceable without turning the request into broader permission for engineering agents or live systems.

## Alternatives considered

- Keep direct non-engineering work only in chat and handoff files. This leaves the requested work outside the shared issue history and does not satisfy the user's instruction.
- Create a new issue for every message. This produces duplicate or artificial work items for questions, status checks and continuations of an already scoped task.
- Create or reuse one scoped issue before each substantive requested task, while preserving its execution ownership. This records the requested outcome and evidence without confusing ticket coverage with automatic eligibility.

## Decision

Before substantive work on a requested Reel Studio task, find and reuse its matching GitHub issue or create one. Coverage includes clip production and revisions, investigations, operations, research, code and documentation. Keep the verified ticket link in the work record, relevant artifacts and final handoff. Questions and ordinary status answers do not require manufactured tasks.

Deduplicate by stable task key, requested outcome and scope. A continued task reuses its issue; a distinct moment or follow-up receives a linked scope. The same YouTube URL alone does not identify the same requested edit. Preserve existing decisions and outcomes instead of recreating a ticket to restart work.

The recurring coordinator may discover at most two candidate issues per local day under DEC-0001. That limit applies to **automatic discovery only**. Every explicit user request still receives intake, without waiting for another day's candidate quota. If creation/reuse cannot be verified, report the intake blocker and do not invent an issue identity.

Content and operational tickets remain **manually owned**, labelled `execution:manual`, and excluded from automatic engineering dispatch. Ticket creation, board synchronization or a stage change does not supply `agent:eligible`/`agent:research` or additional authority. Manually delegated investigations and research also preserve their existing ownership unless separately accepted for a bounded engineering execution path.

Creating a ticket does not authorize media approval/publication, credentials, live-data access, service changes, schedule changes, merge or deployment. The underlying user request and existing applicable permissions determine what work may occur; the issue records that scope.

## Verified examples

| Task | Verified issue and stable key | Ownership |
| --- | --- | --- |
| Produce a Q&A Reel from `bzF_YlBablU` | [#14](https://github.com/dharmeshprataps/reel-studio/issues/14), `REEL-bzF_YlBablU-001` | Active editing task; `execution:manual` |
| Explain the observed default-intake/Vidssave download difference | [#15](https://github.com/dharmeshprataps/reel-studio/issues/15), `RS-YOUTUBE-VIDSSAVE-DIAGNOSIS` | Read-only manually delegated research; `execution:manual` |
| Persist this intake policy | [#16](https://github.com/dharmeshprataps/reel-studio/issues/16), `RS-TICKET-FIRST-INTAKE` | Scoped documentation work, submitted for independent PR review |

These examples were read from the actual issues during documentation. Their current stages and results can change; this record does not backdate ticket creation or claim their work completed.

## Consequences

Requested work has a stable place for its scope, ownership, evidence and outcome across chats. Agents must search before creating and update the same issue as work progresses. Explicit requests and automatic discovery have separate intake accounting.

The board now covers manually owned work as well as engineering candidates. The coordinator must inspect ownership and eligibility, not dispatch merely because an issue has a valid contract or a familiar stage. Existing production records and private evidence stay in their established local systems; GitHub receives permitted scope and links, not copied credentials or media.

## Verification and rollout

This change is limited to `AGENTS.md`, the coordinator contract, development workflow and this decision directory. Validate consistent coverage, deduplication, discovery limits and manual-ownership boundaries, then submit the documentation PR for a different reviewer. PR merge and deployment remain separate. No downloader, dispatcher, catalogue, service, credential, media approval or schedule changes are part of issue #16.

## Revisit trigger

Revisit this policy only when the user changes its coverage or ownership rules, or evidence shows a need for a clearer task boundary. Record the reason and superseding decision. Do not silently reinterpret ticket creation as broader execution authorization.
