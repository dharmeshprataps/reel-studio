# Important decisions

Store durable architecture and operating choices here so future work can explain why a system was built a certain way. These records are versioned with the code in the private GitHub repository. They are separate from the local Reel strategy ledger, whose exact performance evidence and immutable plans remain in the business catalogue.

| ID | Decision | Status |
| --- | --- | --- |
| DEC-0001 | [Local development board, private GitHub and bounded agent workflow](0001-development-workflow.md) | Accepted design; deployment verification recorded separately |
| DEC-0002 | [Ticket-first intake for every substantive requested task](0002-ticket-first-intake.md) | Accepted by user; documentation implementation tracked in #16 |
| DEC-0003 | [Durable context checkpoint before compaction at 70–75%](0003-context-checkpoint-compaction.md) | Accepted user policy; telemetry/control verification and documentation PR tracked in #18 |
| DEC-0004 | [Distinct ticket-intake, research, implementation and review agents](0004-distinct-role-agents.md) | Accepted user policy; source implementation tracked in #20 |
| DEC-0005 | [Larger persistent Q&A question with versioned legacy behavior](0005-dominant-question-layout.md) | Accepted user design; implementation and review tracked in #27 |

Use [TEMPLATE.md](TEMPLATE.md) for a new decision. Assign the next unused stable numeric ID; never reuse a withdrawn or superseded ID.

A decision records the problem, actual authorization or source of the requirement, alternatives considered, choice, consequences, validation and revisit trigger. Link to the actual issue/PR and relevant [curated resources](../../resources/README.md) after those records exist. Do not invent future GitHub URLs or claim a deployment from an accepted design.

When a decision changes, add a new record explaining the new evidence or requirement and link it as superseding the earlier record. Keep the earlier reasoning readable. Distinguish a correction from a policy reversal and include the reason for either. Credentials, private account analytics and media evidence do not belong in this directory.

Normal ticket state changes belong in GitHub and the development queue. Use a decision record for meaningful changes to architecture, operating policy, data ownership, safety boundaries or project scope.

- [DEC-0006 — Actual-inspection stock approval and fixed-age queue sorting](0006-automatic-quality-performance-queue.md): accepted issue #29 design, bounded actual-role evidence, neutral low-sample model, immutable history and central JIT planning; activation remains separately evidenced.
