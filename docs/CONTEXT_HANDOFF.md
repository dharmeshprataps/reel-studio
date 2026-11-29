# Durable context checkpoint and recovery

This is the reusable handoff process for [issue #18](https://github.com/dharmeshprataps/reel-studio/issues/18) and accepted [DEC-0003](decisions/0003-context-checkpoint-compaction.md). It supplements the ticket-first and bounded-agent rules. It does not itself expose context telemetry, configure a runtime threshold or compact a chat.

## Trigger and evidence

The user's target is to **begin checkpointing at 70% observed context usage, finish by 75%, then compact using a supported control when available**. Once a reliable current-surface signal reaches 70%, defer new long phases and new worker claims while saving the handoff. If the first observed value is already at or above 75%, checkpoint immediately before starting more work; do not pretend the earlier boundary was observed.

Record the actual signal, its source and observation time. Model context usage is distinct from subscription/rate-limit usage, an agent's task budget, output limits and message count. Do not substitute those measures, infer context capacity from a model name, or report a guessed percentage.

When no reliable context-usage signal is available, state **usage unavailable** and checkpoint proactively after an important design decision, at a completed task/role handoff, before a long download/render/research/implementation phase, and before a material pause or session change. This fallback is useful operating discipline, not measured enforcement of 70–75%.

## Verified user-side control and current agent limitation

Capability research for issue #18 checked the [official desktop composer slash-command reference](https://learn.chatgpt.com/docs/reference/slash-commands). It documents `/status` for context/chat/rate-limit information and `/compact` for compacting the current chat, with command availability depending on the environment. Use the actual context-usage field rather than a rate-limit percentage. A historical capture is not the current value.

After saving and verifying the checkpoint, the user can enter **`/compact` in a supported desktop chat composer** that offers that command. Check `/status` there when available. This is the documented user-side path, not evidence that an agent invoked it or that the current chat has compacted.

In the setup task, no exposed app tool provided a compaction action, and computer-use access to the Codex app was explicitly blocked for safety. Do not bypass that denial through another app-control route. Preserve the checkpoint and state the agent-side limitation.

The issue #18 capability check found that the installed CLI **0.153.4** schema/binary lacks the percentage-setting key described in current documentation. Desktop support and active-thread reload behavior were not verified. **No configuration was changed and no automatic percentage threshold was applied.** A fixed token threshold was not substituted because it would not preserve the target across model changes. Any future configuration change requires verified runtime support, model capacity and configuration/trust scope, with its own recorded evidence.

## Save before compaction

1. **Preserve the active request and scope.** Name the task, verified issue URL/stable key, user constraints and actual authorization. Link related tickets rather than duplicating them. Preserve manually owned content/operational work and its eligibility limits.
2. **Record designs and decisions.** Record an accepted decision when it is accepted; do not leave its only copy in chat until 70%. Before compaction, verify that each newly accepted design or architecture choice is saved in `docs/decisions/`, including its authorization, evidence, alternatives, rationale, consequences and revisit trigger. Update the decision index. Keep unresolved proposals explicitly proposed; checkpointing is not acceptance. A changed decision adds a superseding record rather than replacing historical reasoning.
3. **Update durable orientation.** Update `docs/CURRENT_STATE.md` and the relevant `subprojects/*/BRIEF.md` with material progress, uncertainties and the next action, within the active task's allowed scope. If another agent owns one of these files, coordinate the handoff instead of overwriting its edits. Preserve dirty work and pending PR/review status; do not commit or merge merely to compact.
4. **Capture exact implementation and execution state.** Record branch, full Git head, PR URL/current head and exact review SHA; changed/uncommitted files; run/claim IDs, worker/thread IDs and ownership; known active processes/jobs and pending delivery intents. Use verified identities and state observations, with their time. Do not claim a worker stopped or a result delivered without checking it.
5. **Index artifacts and evidence.** Save exact recipe/render/report/checkpoint paths, relevant version/hash identities, source/caption provenance and validation performed. Distinguish sampled frames, full decode, audio audition and factual verification. Note partial files, pending commands and unavailable evidence without relabelling them complete. Reference private local artifacts rather than copying them into GitHub.
6. **Write the local session checkpoint.** Use a new dated directory under the ignored path below. Include known facts, hypotheses/proposals, unresolved questions, blockers and the smallest concrete next action with its required preconditions. Record what must not be repeated. Keep older checkpoints readable; a later record supersedes their current-state role.
7. **Link and verify the saved handoff.** Add the permitted summary and artifact references to the existing ticket/PR evidence where applicable, without exposing private data or extending scope. Confirm the files exist and relative links resolve, review the targeted diff, and check the handoff for credential values. Record any failed save/publication honestly; do not claim registration or delivery from a successful local write alone.
8. **Use the actual supported compaction control.** Finish saving first. Invoke a supported control only when it is available to the current agent/surface, then report its observed outcome. If agent-side control is unavailable, state that limitation and leave a ready-to-resume checkpoint. For the verified supported desktop composer, instruct the user to enter `/compact` after the save; on other surfaces, verify support before offering that command. Do not invent a successful compaction, change configuration by guesswork or use an alternate channel to bypass a missing or denied control.

Credentials stay in macOS Keychain. A checkpoint may name the relevant Keychain service/account reference; it must not contain passwords, tokens, cookies, private keys, raw claim tokens or signed download URLs. Use the saved private manifest/run ID to locate existing authority instead of duplicating its value into a summary.

## Local checkpoint location and contents

Runtime checkpoint artifacts belong under `/output/`, already excluded from this repository. For example:

```text
output/context-checkpoint-<UTC-timestamp>-<task-or-session-key>/
  checkpoint.md
  checkpoint.json    # optional structured version of the same verified facts
```

The current issue #18 handoff uses `output/context-checkpoint-20261129/checkpoint.json`. Check the actual file, capture time and scope before relying on it; this process document does not establish that a save or compaction occurred. The general layout above uses a task/session key and timestamp to distinguish successive snapshots. Keep private artifacts local. Source decisions and reusable process documents follow the usual private-repository PR/review workflow; their acceptance and merge status remain separate.

Use this outline in `checkpoint.md`:

```text
Recorded at / author / originating task or session:
Active user request, ticket key and issue URL:
Scope, constraints and authorization:
Context signal, source, observed value/time (or unavailable):
Compaction control/support evidence and outcome (or unavailable/not attempted):

Completed work and exact evidence:
Accepted designs and decision-record paths/status:
Proposals, hypotheses and unresolved alternatives:
Current-state and area-brief paths:
Branch / full local head / PR URL / observed remote head / reviewed head:
Changed or uncommitted files and ownership:
Run/claim/worker/thread/process identities and verified state/time:
Pending outbox/delivery or command outcomes:
Artifact/recipe/render/report paths and relevant IDs/hashes:
Validation completed and its limits:
Blockers, unknowns and required user/external input:
Do not repeat / preserved invariants:
Exact next action and its preconditions:
```

Use `unknown`, `unavailable`, `pending` or `not attempted` when appropriate. Do not fill missing fields with plausible values. A compacted summary may link to this record, but the record and current system evidence remain the recovery references.

## Recover and resume

1. Read current `AGENTS.md`, `docs/START_HERE.md`, `docs/CURRENT_STATE.md`, the relevant area brief, applicable decisions and this process. Then read the latest checkpoint for the task. Current instructions and later accepted decisions take precedence over an old snapshot.
2. Recheck actual Git/PR heads and review state, existing worker/claim/queue/outbox state and any in-flight command or artifact. Use supported tools for the current environment. Preserve uncommitted work and other agents' ownership. Compaction alone grants no new permission to read credentials, operate production or alter schedules.
3. Reconcile uncertain outcomes before acting. Do not duplicate agents, claims, uploads, publications, issue creation or already completed work. Lease expiry or missing context is not proof of termination; a new PR head requires a new review. Apply the existing domain-specific recovery rules.
4. Resume the saved exact next action once its preconditions are verified. If new user steering or changed evidence alters it, record the reason in the existing task and update the checkpoint/handoff rather than silently restarting the project.

This process preserves continuity. It does not mark work complete, turn proposals into decisions, create another automation, or replace actual media, publishing, research or engineering completion evidence.
