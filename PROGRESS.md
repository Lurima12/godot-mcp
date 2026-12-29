# PROGRESS.md — godot-mcp

```
STATE
milestone:      M0 spec pack        updated: 2026-12-29        by: agent
done:           approved brief, spec pack, private GitHub repo + initial push
in flight:      none
next:           M1: package skeleton, MCP stdio/HTTP server, unit tests
blocked by:     none
```

## Summary

MCP server for Godot 4.8 Flatpak: typed tools plus GDScript fallback, headless
and live editor-plugin backends, stdio and authenticated Streamable HTTP,
`uvx`/`pipx`/`.mcpb` packaging, user README, docs, issue templates, and private
GitHub repository `Lurima12/godot-mcp`.

## Milestones

| ID | Outcome | Status |
|---|---|---|
| M0 | Spec pack, local repo, private GitHub repo, initial checkpoint | done 2026-12-29 (`checkpoint-v0.0.1`) |
| M1 | Python package + MCP server (stdio, HTTP auth) + unit tests, no app bridge yet | planned |
| M2 | Godot bridges + tools + real-app headless/live tests + installer/doctor | planned |
| M3 | `.mcpb`, README/docs, issue templates, CI, clean-install + release verification | planned |

## Key decisions

| ID | Decision | Source |
|---|---|---|
| K1 | Python 3.11+ with MCP SDK 2.x (`mcp>=2.4.1,<3`); SDK 2.4.1 requires 3.11+ (verified). | Owner, 2026-12-29 |
| K2 | Private repos `Lurima12/godot-mcp` and `Lurima12/blender-mcp`; local copies in owner workspace. | Owner, 2026-12-29 |
| K3 | Installer installs bridge files with backups; remaining enable/restart step printed. | Owner, 2026-12-29 |
| K4 | MIT license. | Owner, 2026-12-29 |
| K5 | `auto` backend: live when reachable, otherwise headless. | Owner, 2026-12-29 |
| K6 | Tightened docs + checkpoint rule at every milestone and around risky operations. | Owner, 2026-12-29 |
| K7 | Test projects live under `~/.cache/godot-mcp-tests/` instead of `/tmp`, because Flatpak cannot see host `/tmp` (verified). | Agent, 2026-12-29 |

## File map

- `AGENTS.md`, `INTERFACE.md`, `ARCHITECTURE.md`, `CRITERIA.md` — spec pack.
- `PROGRESS.md`, `CHANGELOG.md` — state and history; updated every checkpoint.
- `src/godot_mcp/`, `src/godot_mcp/bridge/` — to be created in M1/M2.
- `tests/`, `scripts/`, `docs/`, `.github/` — to be created in M1/M3.

## Verification log

| Date | Check | Command | Result |
|---|---|---|---|
| 2026-12-29 | App version | `flatpak run --command=godot org.godotengine.Godot --version` | 4.8.stable.flathub.6b1d9928d |
| 2026-12-29 | Flatpak filesystem access | `flatpak info --show-permissions org.godotengine.Godot` | `host` access; host `/tmp` invisible to app |
| 2026-12-29 | MCP SDK version | `pip index versions mcp`; venv import check | 2.4.1 latest; Python >=3.11; `MCPServer` API |
| 2026-12-29 | GitHub auth | `gh auth status` | Logged in as Lurima12, scopes gist, read:org, repo, workflow |

## Assumptions

| ID | Assumption | Must confirm by |
|---|---|---|
| A1 | Verified user config path `~/.config/godot-mcp` is readable inside the Flatpak because `$HOME` is exposed. | M2 live/headless bridge |
| A2 | Dynamic-port live discovery via `live.json` + fixed `live.token` works with the editor plugin. | M2 live test |
| A3 | Export templates may be absent; export tool surfaces Godot's error and presets still list. | M2 export test |

## Open questions

None blocking. Future decisions `D1..D4` are tracked in `ARCHITECTURE.md`.

## Known issues

None yet.

## Measurements

| Item | Value | Date |
|---|---|---|
| Headless bridge ready time | TBD | — |
| Headless test suite duration | TBD | — |

## Credits

Built for the owner by OpenCode. Godot is MIT-licensed; this repository ships
no Godot binaries.
