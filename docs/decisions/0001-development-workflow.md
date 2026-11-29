# DEC-0001 — Local development board, private GitHub and bounded agents

- Date: **29 November 2026, Asia/Kolkata**
- Status: **Accepted and implemented** for the initial local engineering workflow; individual backlog work remains separate
- Requirement provenance: the user requested an open-source Jira-style board connected to GitHub, ticket creation/research/implementation/code review through multiple agents, and recurring queue checks. During setup the user selected a private GitHub repository and requested a resource directory plus a directory for important decisions.
- Decision owner: Reel Studio project setup, under the user's authorized development scope
- GitHub target: **`dharmeshprataps/reel-studio`**, private
- Initial tracked handoff: [issue #1](https://github.com/dharmeshprataps/reel-studio/issues/1) → [PR #13](https://github.com/dharmeshprataps/reel-studio/pull/13), independently reviewed at `073547ec88d5f06cc7785b83bf79bfdc1b7a1438`, Awaiting merge
- Supporting resources: **RES-001–RES-008**, [resource index](../../resources/index.json)
- Supersedes: none

## Context

Reel Studio already has a local production/review/publishing service and a shared business catalogue. Development needs traceable scopes, separate research and implementation, independent review and recurring coordination that survives a long chat. The same 16 GB Mac also performs media/model work and runs local Firecrawl, so a large new application stack or multiple concurrent heavy workers would add operational contention.

The engineering workflow must preserve the source of a change, its acceptance criteria, the actual code revision reviewed and the decision behind completing or revising it. It must keep production credentials, media and account analytics out of the portable repository.

## Alternatives considered

- **GitHub Issues and a GitHub-only board:** direct issue/PR integration, but it does not provide the requested locally hosted open-source board application.
- **Kanboard:** a small MIT-licensed application with a [JSON-RPC API](https://docs.kanboard.org/v1/api/). The [repository](https://github.com/kanboard/kanboard) marks the core in maintenance mode; the official [GitHub webhook plugin](https://github.com/kanboard/plugin-github-webhook) inspected is archived. A current [requirements page](https://docs.kanboard.org/v1/admin/requirements/) also warns against SQLite with Docker while the [Docker page](https://docs.kanboard.org/v1/admin/docker/) still provides a SQLite example. Those limits favor a clearer supported single-container deployment here.
- **Plane Community:** a capable open-source issue-management option, with a substantially larger service stack. The [current deployment guide](https://developers.plane.so/self-hosting/methods/docker-compose) defaults to the commercial edition and documents a separate Community installation path. It adds more local service dependencies than needed for this initial workflow.
- **Vikunja:** bundles frontend/API in one image, officially documents SQLite with persistent volumes, and exposes a runtime-described REST API. GitHub synchronization must be implemented and verified rather than assumed to be a native feature.

## Decision

Use **Vikunja 2.8.0** as the open-source visual board, pinned by immutable image digest and bound to **loopback port 8880**. Persist the board database and files independently from Reel Studio's business database. Preserve the existing Firecrawl Docker context and VM settings; do not expose a public listener or create a tunnel for webhooks.

Use the private **`dharmeshprataps/reel-studio`** GitHub repository for source, canonical issue scopes, acceptance criteria and pull requests. Maintain explicit links between board cards and issues/PRs. The initial integration can poll outbound APIs; do not claim native two-way synchronization without an actual tested implementation.

Use **`data/development/queue.sqlite3`** for durable engineering claims, attempts and handoffs. Keep **`data/reel-library.sqlite3`** as the business record. This separation prevents development queue operations from becoming publishing or review operations.

Use an **hourly coordinator** with separate researcher, implementer and reviewer roles, no more than **two workers concurrently**, and at most **one implementer**. Dispatch only eligible, dependency-satisfied work with a bounded scope and explicit allowed paths. Start with one low-risk README correction; operational improvements remain research until their implementation scope is accepted.

Require an independent review decision tied to the **current PR head SHA**. A changed head needs review again. Move successful code work to `awaiting_merge`; this workflow enables **no automatic merge, deployment or live publisher/profile change**.

Publish curated primary-source links and short original notes in **`resources/`**, and meaningful decisions in **`docs/decisions/`**, inside the private repository. Creating a public documentation website is separate future scope. Preserve superseded decisions and their reasons rather than silently replacing them.

## Consequences

The board gives a visual stage view while GitHub keeps the authoritative code scope and review history. A local claim ledger can prevent duplicate workers and retain attempts across recurring checks. The coordinator must reconcile these systems explicitly; three systems do not synchronize themselves.

Vikunja and the recurring queue workflow still depend on the Mac being available. Persistent volumes are not independent backups. Restoration, automatic startup and health visibility remain defined backlog work. A scheduled prompt alone does not establish that worker dispatch, independent review or completion works.

The resource index is portable documentation, not a copy of private operational reports or a full-text article archive. Decision records retain rationale; detailed Reel performance evidence continues to use the existing business catalogue and strategy history.

## Verification and rollout

Official documentation, release identity and an ARM64 container manifest were inspected through local retrieval and image metadata checks. The selected image index is:

```text
vikunja/vikunja:2.8.0@sha256:35d937baf3b5d5803bed6b9e11d007448b7b536df9e4346dc35551e1072636c3
```

Deployment is verified at **http://127.0.0.1:8880/projects/2/12**, with twelve linked GitHub issues. The active hourly heartbeat is `reel-studio-engineering-queue`, attached to **Reel Studio — Engineering Coordinator**. The first implementation run and a different reviewer produced a successful exact-head verdict and passing PR CI for PR #13. The ticket moved to Awaiting merge with no merge or deployment. [The workflow record](../DEVELOPMENT_WORKFLOW.md#verified-first-handoff--29-november-2026-ist) preserves actual run identities, the review link, verification and the targeted no-change synchronization repair.

## Revisit trigger

Revisit this choice if multi-user access, reliable remote availability, substantially higher worker concurrency or synchronization requirements exceed the local setup. Record that change in a new decision, with its evidence and migration plan. Do not repurpose a development ticket to change the live account's publishing policy.
