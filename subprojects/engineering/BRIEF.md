# Reel Studio — Engineering queue

The user authorized a private GitHub repository, open-source local board and recurring multi-agent ticket workflow on 29 November 2026. Read root `AGENTS.md`, `docs/DEVELOPMENT_WORKFLOW.md`, and `ops/development/COORDINATOR.md`.

- Board: <http://127.0.0.1:8880/projects/2/12>.
- Repository and canonical issues: <https://github.com/dharmeshprataps/reel-studio>.
- Coordinator: **Reel Studio — Engineering Coordinator**, local task `01a223c9-a100-7e51-9823-25a6f5e30168`.
- Existing engineering heartbeat: `reel-studio-engineering-queue`, hourly. Update this ID rather than creating another queue poller.
- Control-plane database: ignored `data/development/queue.sqlite3`; no production catalogue or publishing credentials.
- Curated resources: `resources/`; accepted decision history: `docs/decisions/`.

Twelve initial GitHub issues mirror to board cards. The only initially Ready/implementation-eligible ticket was #1, a README correction. Its actual implementation and a different exact-head reviewer completed: **PR #13**, head `073547ec88d5f06cc7785b83bf79bfdc1b7a1438`, passing CI, **Awaiting merge**. A separate researcher completed issue #2: **Researched**, with three disposable-fixture restore checks and explicit production limits. The other ten remain Research at this handoff. Inspect actual run/PR/issue records before reporting later state. The verified first handoff and recovery evidence are in `docs/DEVELOPMENT_WORKFLOW.md`.

The coordinator delegates to distinct ticket-intake, researcher, implementer and reviewer sub-agents; it does not fill those substantive worker roles. Each gets the existing relevant resources and records actual usage/limitations. Before new automatic claims, require role-policy version 1 from the dispatch `capabilities` action; an old runtime must hold new claims and report the deployment gap, while preserving existing recovery. See DEC-0004 and the role/resource receipt contract in the development workflow. Two workers maximum, one implementation; exact-head independent review; bounded rework; no automatic merge, deployment or live media/account/schedule changes. GitHub scope/stage labels are authoritative. Do not silently dispatch from a board-only drag or replace active/uncertain claims.

Ticket [#20](https://github.com/dharmeshprataps/reel-studio/issues/20) implements the new role-policy gates as source changes. Its actual creator, researcher, implementer and reviewer identities are recorded in the local handoff under `output/role-separation-20261129/`. The runtime is not deployed merely because source tests or PR review pass. Preserve pending PRs #17 and #19 and use the actual current issue/PR evidence before operational work.
