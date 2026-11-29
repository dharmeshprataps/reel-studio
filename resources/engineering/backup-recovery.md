# Backup and isolated recovery — research note

- Date: 29 November 2026, Asia/Kolkata.
- Status: research proposal; operational choices remain unaccepted.
- Ticket: [RS-002 / GitHub #2](https://github.com/dharmeshprataps/reel-studio/issues/2).
- Result: [attributed research handoff](https://github.com/dharmeshprataps/reel-studio/issues/2#issuecomment-7245275547).
- Research run: `e7a0b1d5badb46eb822eb0b733775303`; full fixture artifacts remain in the local engineering record.

The researcher exercised three SQLite online backups and restores using disposable fixtures. Integrity, foreign-key relationships, committed WAL data, artifact hashes and intentional-tamper detection passed. The tests opened no production paths and constructed no provider client or service. The board database used a minimal surrogate; actual Vikunja restoration was not verified.

The proposed design combines consistent database snapshots with a versioned asset manifest and a restore inspector isolated from credentials, network and service startup. A database snapshot alone does not preserve every referenced render, recipe or correction. A disabled posting schedule alone does not establish complete restore isolation.

Two archive boundaries need explicit design: Vikunja's documented native dump includes configuration, and local worker manifests contain claim-authority tokens. Ordinary recovery artifacts must exclude secrets and prevent restored claims/outbox records from resuming actions without reconciliation.

Before implementation eligibility, accept the recovery objectives, retained media/source scope, board export strategy, capacity, encryption/key custody and destination. Production export, scheduling or restoration are later operational steps. No backup destination, timer, real restoration or new service was activated by this research.

Primary references: [SQLite Online Backup API](https://www.sqlite.org/backup.html) (RES-009) and [Vikunja CLI](https://vikunja.io/docs/cli/) (RES-008), read through the local crawler on 29 November 2026. Public CLI documentation can evolve independently of the pinned board release.
