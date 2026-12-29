# AGENTS.md — godot-mcp

You maintain `godot-mcp`: a Python MCP server that controls Godot 4.8 (Flatpak)
through a headless bridge or a live editor plugin. The audience is end users;
chat with the owner in their language, and keep repository docs in English.

## Read order

1. `PROGRESS.md` STATE block — where work stands and the exact next step.
2. `INTERFACE.md` — what users and MCP clients receive (requirements `R1..R9`).
3. `CRITERIA.md` — measurable checks `C1..C12` and the Definition of Done.
4. `ARCHITECTURE.md` — runtime design, paths, protocol, open decisions.
5. `CHANGELOG.md` — what changed and when.

Skip files the current task does not touch. Load `docs/` only for its topic.

## Precedence

`CRITERIA.md` limits > `INTERFACE.md` > `ARCHITECTURE.md` > code. Conflicts are
reported to the owner, never resolved silently. A design that breaks a criteria
limit is flagged with an alternative instead of being built quietly.

## Start and resume

- No `PROGRESS.md`: read this repo, draft a plan, wait for approval.
- Resuming: restate the STATE block in five lines, confirm the next step, then
  continue. Do not redo finished work or reopen settled decisions.
- Do not edit files while the owner is still answering a question round.

## Documentation and checkpoints (tightened rule, R9)

- After **every milestone** and before/after any long or risky operation:
  1. Rewrite the `PROGRESS.md` STATE block (max 15 lines) and log the change.
  2. Add an entry under `[Unreleased]` in `CHANGELOG.md`.
  3. Check that `INTERFACE.md`, `ARCHITECTURE.md`, `README.md`, and `docs/`
     match real behavior; fix drift in the same change.
  4. Run the checks required by `CRITERIA.md` for the current stage.
  5. Run the secret scan (`scripts/checkpoint.py --check-only`).
  6. Commit a checkpoint with Conventional Commits. Verified milestones get an
     annotated tag `checkpoint-vX.Y.Z`; unverified work is committed as
     `wip(scope): ...` and never tagged as a finished milestone.
- Never mark a milestone done while its docs or checks are stale.
- Report each checkpoint to the owner: what changed, checks run, next step.

## Rules

- Build the smallest end-to-end slice first; one milestone at a time.
- Never invent APIs, versions, measurements, or test results. Label unknown
  facts `TBD` / `unverified` and verify against the installed Flatpak app.
- All bridge listeners bind `127.0.0.1`; tokens stay in files with mode `0600`.
- Never commit tokens, keys, `.env`, or personal absolute paths. Tests use
  temporary directories under `~/.cache/` and clean them up.
- Inspect an open editor bridge before mutating files it owns; never overwrite
  user projects during tests. Integration tests use throwaway projects only.
- Ask one focused question when blocked; stop if the same check fails twice.
- New wishes become `CR-n` with a cost; get a yes, log it, then build it.

## Drift and handoff

When code and spec disagree, fix one and update the other in the same change.
Append a `HANDOFF` block only when files cannot be written:

```
HANDOFF
state:  <STATE block, five lines>
next:   <one startable step>
do not: <settled decisions to leave alone>
```
