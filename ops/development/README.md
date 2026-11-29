# Local engineering services

- Board: <http://127.0.0.1:8880/projects/2/12>
- Private code/issues: <https://github.com/dharmeshprataps/reel-studio>
- Resources: [resource library](../../resources/README.md)
- Decisions: [decision log](../../docs/decisions/README.md)
- Queue contract: [COORDINATOR.md](COORDINATOR.md)

Run from the existing source workspace. The board uses the already-running `colima-firecrawl` context without changing its VM, networks or other services:

```sh
docker --context colima-firecrawl compose -f ops/development/compose.yaml up -d
docker --context colima-firecrawl compose -f ops/development/compose.yaml ps
.venv/bin/python scripts/reel_development_board.py status
.venv/bin/python scripts/reel_development_dispatch.py status
```

To stop only this board, use the same Compose command with `stop board`. Do not stop the Docker VM or unrelated projects. The pinned volume initializer changes ownership only on this project's new database/file volumes. Board resources are limited to one CPU and 768 MiB; the volumes survive container replacement.

The local username is `dharmesh`. The generated password is in macOS Keychain under service `ReelStudio.Development.<workspace hash>`, account `board_password`. Search for `ReelStudio.Development` in Keychain Access. The browser's normal sign-in session is separate. Credentials are not written here, passed as shell arguments, committed or shared in tickets. Public account registration is disabled after bootstrap. `ops/development/.env` contains the board's required application secret and is local/ignored with mode 0600; `.env.example` is a template only.

GitHub's existing CLI login supplies repository access. There is no new public webhook, tunnel or provider token embedded in board cards. GitHub stage labels are canonical; board-only drag changes are reconciled on the next sync. Use a single `stage:*` label. Ready code work also needs `agent:eligible` and a validated ticket contract. Research tickets use `agent:research` and stop at Researched for triage.

The hourly coordinator is a Codex heartbeat, not a container cron job. Its runtime gate is `data/development/coordinator.json`. A disabled gate stops new work; active workers must still be reconciled safely. The live Reel publisher, daily Reel reviews and weekly reach research have separate schedules and are not changed by engineering queue runs.

Persistent volumes and pre-change copies are not a scheduled backup or a proven restoration policy. Engineering issue #2 tracks that work. The Mac and existing Docker/Codex runtimes must be available for the board and recurring work. This setup does not install automatic login/startup behavior.
