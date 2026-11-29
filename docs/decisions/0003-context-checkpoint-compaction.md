# DEC-0003 — Durable context checkpoint before compaction

- Date and timezone: **29 November 2026, Asia/Kolkata**.
- Status: **Accepted user policy**. Documentation implementation and independent PR review remain tracked work; exact telemetry and compaction-control availability require separate verification.
- Requirement provenance: the user requested that new designs and task state be saved before compaction, with checkpointing beginning at **70% context usage** and completed by **75%** before using a supported compaction control.
- Decision owner: the user; each active task/agent maintains its scoped handoff.
- Actual issue: [#18 — Checkpoint design and task state before compaction at 70–75% context usage](https://github.com/dharmeshprataps/reel-studio/issues/18). Record the implementation PR and independent review through that issue when verified; no PR identity is assumed here.
- Related decisions: [DEC-0001](0001-development-workflow.md) for bounded agent ownership and [DEC-0002](0002-ticket-first-intake.md) for ticket coverage. This policy supplements both and does not broaden execution authority.
- Supersedes: none. Preserve this rationale if a later decision changes the policy.

## Context

Long editing, investigation and engineering tasks span many messages and may cross a context-compaction boundary. Accepted design rationale, exact reviewed revisions, in-flight work and uncertainty must remain recoverable outside conversational memory. A short summary alone can lose the distinction between a proposal, a completed artifact and an actual verified system state.

The user specified a 70–75% target. The availability of a reliable context-usage signal, exact model capacity, configurable threshold and callable compaction control varies by the active environment and must be verified separately. An operating rule does not establish that any of those mechanisms exists or is enabled in this session.

## Alternatives considered

- Depend only on automatic chat summaries. This does not provide durable project evidence or a reproducible next action.
- Save only when the task ends. A long or interrupted task can lose important intermediate designs, ownership and unresolved outcomes before that point.
- Save a durable checkpoint before compaction, with a measured threshold when available and milestone-based fallback otherwise. This preserves continuity without inventing unavailable telemetry or controls.

## Decision

Begin a durable checkpoint when the current surface reliably reports **70% observed context usage**, finish by **75%**, and then use an available supported compaction control. Record the real signal and control evidence; do not substitute subscription limits, an unrelated token budget or a guessed percentage. If first observation occurs later, save immediately without claiming the earlier threshold was observed.

Before compaction, record newly accepted designs and architecture choices in `docs/decisions/` with their rationale, evidence and authorization. Proposals remain explicitly proposed. Update the shared current-state document and relevant area brief, and save exact ticket/PR/head/worker, artifact, evidence, uncertainty and next-action state in a dated local ignored checkpoint under `output/context-checkpoint-*/`. Issue #18's current checkpoint path is `output/context-checkpoint-20261129/checkpoint.json`; its actual saved capture remains the evidence.

When usage telemetry is unavailable, checkpoint proactively at meaningful milestones and before long phases, stating that the percentage is unavailable. When no supported compaction control is accessible, state that limitation and preserve the ready-to-resume handoff. Offer `/compact` only when the current surface is verified to support it; this decision does not assert that any particular interface does.

Checkpoint records contain Keychain references only, never credential values, raw claim-authority tokens or signed download URLs. Link permitted ticket/evidence summaries while keeping private runtime artifacts local. Saving a checkpoint does not authorize a commit, merge, deployment, production operation or schedule change.

After compaction, read fresh project instructions and the latest relevant checkpoint, reconcile actual worker/queue/outbox/PR state, then resume the exact next action. Preserve ownership and uncertain outcomes; do not recreate agents or repeat completed work merely because conversational context changed.

The reusable checklist, artifact outline and recovery sequence are in [CONTEXT_HANDOFF.md](../CONTEXT_HANDOFF.md).

## Consequences

Design rationale and active work survive context loss with inspectable evidence. Tasks incur a small documentation step at important milestones and before compaction. Agents must distinguish current verified state from dated snapshots, and must not label proposals, saves, dispatches or tests as completed outcomes beyond their actual scope.

The 70–75% values are accepted targets. This documentation does not implement a runtime counter, enforce a threshold, verify model capacity, change Codex settings or claim that a compaction occurred. Such claims require their own observed evidence and applicable authorization.

## Verification and rollout

The documentation change covers `AGENTS.md`, `docs/START_HERE.md`, `ops/development/COORDINATOR.md`, the reusable handoff process and this decision index/record. Validate consistency, relative links, preserved prior policy and absence of secret values, then obtain independent PR review. The parent task records the actual current checkpoint and its current-state update separately; this document does not fabricate that artifact or a completed compaction.

Separate capability research checked the [official desktop composer reference](https://learn.chatgpt.com/docs/reference/slash-commands), which documents context/chat/rate information through `/status` and current-chat compaction through user-side `/compact`, subject to environment availability. The supported manual action is to enter `/compact` in that desktop composer after the checkpoint is saved. The active agent had no exposed compaction tool, and computer-use access to the Codex app was blocked for safety; no bypass or successful agent-side compaction is claimed.

The installed CLI **0.153.4** schema/binary lacks the current documentation's percentage-setting key; desktop support and active-thread reload were not verified. No configuration changes or automatic percentage threshold were applied. A fixed token threshold was not substituted because model changes alter context capacity. This preserves the 70–75% operating target without misrepresenting runtime enforcement. Any later supported configuration change needs separate evidence through issue #18 or a superseding decision and the current checkpoint.

## Revisit trigger

Revisit when verified telemetry/control behavior changes, a supported threshold configuration is deliberately adopted, the user changes the target, or a recovery audit shows missing continuity evidence. Record what changed and why in a superseding decision. Preserve earlier evidence and never silently turn an unavailable control into a claimed guarantee.
