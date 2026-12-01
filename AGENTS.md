# For an orchestrating agent that is not Claude Code

1. Read `CLAUDE.md` and `RUNBOOK.md` in full before anything else. Both apply to you, the content-integrity rule in `CLAUDE.md` above all.
2. You cannot start Claude Code subagents, so every stage runs through `./mb run <stage>` (`transcribe`, `translate`, `edit`, `review`).
3. Before the first stage, give every role a `cli` or `api` backend in the work's `profile.yaml` (`backend: cli`, or `roles:` per role; see "Backends" in `MANUAL.md`).
4. Run `./mb backends`: each role must print `usable=yes`. A role left on `claude-code` makes `./mb run` stop with exit code 2.
5. Where the runbook says `./mb next <stage>` and one subagent per line, run `./mb run <stage>` instead, as its section "Backends cli and api" says.
6. Everything else in the runbook is yours: the look at the source, the strategy, the glossary, the brief, the pilot, the checks, the build and the report.
7. Run every command from this folder. `./mb status` tells you where the run stands after any interruption.
