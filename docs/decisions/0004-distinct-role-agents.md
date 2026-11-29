# DEC-0004 — Distinct agents for ticket intake, research, implementation and review

- Date/timezone: **29 November 2026, Asia/Kolkata**.
- Status: **Accepted user policy**; source implementation is tracked by [ticket #20](https://github.com/dharmeshprataps/reel-studio/issues/20). PR review, merge and runtime deployment are separate observed states.
- Requirement: the user stated, “ticket creation and ticket research and ticket implementation must always be via different sub agents with all the resources available”. Independent code review remains a separate role under DEC-0001.
- Extends [DEC-0001](0001-development-workflow.md), [DEC-0002](0002-ticket-first-intake.md) and [DEC-0003](0003-context-checkpoint-compaction.md). It supersedes any earlier wording allowing the coordinator/researcher to create a ticket and then perform its formal downstream worker stages. Their prior history is retained, not rewritten.

## Decision and rationale

For each ticket, delegate creation/intake, formal research, implementation and independent review to different actual sub-agent identities. The coordinator delegates, verifies handoffs and reconciles outcomes. A small local-source investigation may be concise, but its researcher remains distinct; Ready alone cannot skip research. Four roles do not increase the existing two-active-worker/one-implementer limits.

Each role receives the existing relevant issue/scope, source/worktree, prior evidence, rules, area brief, decision/resource/skill indexes and tools currently available in its environment. Record actual resources used, unavailable capability and limitations. Resources are references and inherited authorized capabilities; a manifest cannot grant tools, credentials or broader authority.

Record the actual creator/intake receipt with creation-versus-adoption evidence. The shared GitHub account cannot establish independence. Dispatch labels generated before spawning are also not identities: checks use the actual bound `thread_id`. Preserve all recorded cross-role IDs, including failed/retried attempts. Bound/reconciled workers cannot reuse creator or other-role identities; the same implementer may handle its bounded rework.

A new implementation pins a completed, bound research run and material scope digest. Code SHA changes during legitimate rework retain that pin; changed scope requires fresh research. Resource usage and research artifact receipts accompany completed work. Intake registration is append-only and idempotent for the same receipt; conflicting provenance cannot silently replace it during synchronization.

## Alternatives and limits

- Instructions alone leave bind/recovery paths able to reuse one actual worker under random labels. Add checks to the existing queue and manifests.
- A new identity service, scheduler or provider adds unnecessary infrastructure. Use the existing event ledger and coordinator-observed agent identities. The runtime validates recorded identities and transitions; the coordinator must actually spawn the children and verify their returned IDs/evidence.
- Do not invent historical creators or retrofit old active dispatches into compliance. Existing active/uncertain intents retain their prior recovery rules. New claims lacking evidence report blockers; a pre-policy implementation cannot gain a compliant new review by relabelling history. Genuine adoption records a current intake actor with operation `adopted`, not an old author.
- Manual content/operational tasks use the same distinct-role handoffs and remain outside automatic engineering dispatch, even with stray eligibility labels. Recording a receipt does not enroll them.

## Verification and rollout

Source tests use temporary ledgers and mocked GitHub/board APIs. They cover the successful four-role flow, missing intake/research, actual-ID reuse at bind/reconcile, failed-attempt identities, immutable receipts, resource acknowledgements, material scope/rework pins, legacy preservation and manual eligibility veto, alongside existing fencing/concurrency/outbox/review-head checks.

The no-ledger `capabilities` preflight reports role-policy version 1. Before any new automatic plan, the coordinator must verify it. An old runtime without this capability holds new claims and reports the deployment gap; it does not silently use the old planner, reset work or disable/change the timer. Existing supported recovery remains available. A reviewed PR is not deployed code, and this decision does not authorize automatic merge, runtime migration, service restart, publication or schedule changes.

Current task evidence is under local ignored `output/role-separation-20261129/`: actual intake, formal research, implementation and independent exact-head review records. The issue links the actual PR once created. No future PR identity or completed review is invented here.

## Revisit trigger

Revisit when the user changes role boundaries, resource requirements exceed the existing authorized environment, or audits show a missing identity/recovery boundary. Add a superseding decision with observed evidence; preserve prior receipts and source history.
