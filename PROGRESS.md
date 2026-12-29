# PROGRESS.md — godot-mcp

```
STATE
milestone:      M3 complete — v0.1.0 shipped  updated: 2026-12-29  by: agent
done:           M0-M3: 24 tools; live+headless bridges; installer/doctor; PCK export; 20 tests; README/docs/.mcpb; clean uvx+pipx; bundle e2e; release v0.1.0; CI green
in flight:      none
next:           none — ship future work from GitHub issues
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
| M1 | Python package + MCP server (stdio, HTTP auth) + unit tests, no app bridge yet | done 2026-12-29 (`checkpoint-v0.1.0-rc.1`) |
| M2 | Godot bridges + tools + real-app headless/live tests + installer/doctor | done 2026-12-29 (same checkpoint) |
| M3 | `.mcpb`, README/docs, issue templates, CI, clean-install + release verification | done 2026-12-29 (`checkpoint-v0.1.0`; [release v0.1.0](https://github.com/Lurima12/godot-mcp/releases/tag/v0.1.0)) |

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
- `src/godot_mcp/` — CLI, MCPServer tools, HTTP auth, bridges/backends, installer, doctor.
- `src/godot_mcp/bridge/` — `plugin.gd`, `bridge_server.gd`, `bridge_actions.gd`, `headless_main.gd`, `capture_main.gd`, `plugin.cfg`.
- `tests/unit/` — config, files, paths, fake bridge, HTTP auth, installer, stdio.
- `tests/integration/test_godot_real.py` — real Flatpak headless + live GUI tests.
- `scripts/` — `checkpoint.py`, `build-dist.sh`, `clean-install-check.sh`.
- `docs/`, `.github/`, `manifest.json`, `server.py`, `.mcpbignore` — user docs, issue templates, CI, MCPB bundle.

## Verification log

| Date | Check | Command | Result |
|---|---|---|---|
| 2026-12-29 | App version | `flatpak run --command=godot org.godotengine.Godot --version` | 4.8.stable.flathub.6b1d9928d |
| 2026-12-29 | Flatpak filesystem access | `flatpak info --show-permissions org.godotengine.Godot` | `host` access; host `/tmp` invisible to app |
| 2026-12-29 | MCP SDK version | `pip index versions mcp`; venv import check | 2.4.1 latest; Python >=3.11; `MCPServer` API |
| 2026-12-29 | GitHub auth | `gh auth status` | Logged in as Lurima12, scopes gist, read:org, repo, workflow |
| 2026-12-29 | Lint | `.venv/bin/ruff check src tests scripts` | All checks passed |
| 2026-12-29 | Unit + integration | `.venv/bin/python -m pytest tests/unit tests/integration -q` | 20 passed in 38.45s (headless + live GUI real Flatpak) |
| 2026-12-29 | Headless e2e via MCP stdio | official MCP `Client` against `.venv/bin/godot-mcp` | 24 tools; project/scene/nodes/scripts/execute/run/render/import/export error path OK |
| 2026-12-29 | Live GUI + fallback | `test_live_gui_and_auto_fallback` | live state/create/node/script/save passed; explicit live error + auto headless fallback after editor stop passed |
| 2026-12-29 | HTTP auth | `test_http_streamable_server_auth_and_mcp_client` | 401 without/wrong token, Host check rejects rebinding, MCP client lists 24 tools, logs contain no token |
| 2026-12-29 | PCK export | `test_headless_full_workflow` via `pack_only=true` | `build/game.pck` created, magic `GDPC`, size > 0; binary export path reports Godot's missing-template message |
| 2026-12-29 | Clean uvx e2e (GitHub) | `uvx --from git+https://github.com/Lurima12/godot-mcp.git godot-mcp` via MCP stdio | 24 tools; project/scene/node/script/execute/save/render PNG 160×90 all passed from a clean uv cache |
| 2026-12-29 | MCPB | `bash scripts/build-dist.sh`; `mcpb unpack`; `uv run ... server.py --version` | manifest valid; 63K `.mcpb`; unpacked entry prints `godot-mcp 0.1.0` |
| 2026-12-29 | MCPB e2e (headless) | MCP stdio via `uv run --directory <unpacked> server.py` | create project, scene, node, execute GDScript, render 160×90 PNG all passed from bundle |
| 2026-12-29 | Clean install (GitHub) | `bash scripts/clean-install-check.sh` at `4054222` | clean uvx cache + clean pipx venv both print `godot-mcp 0.1.0` |
| 2026-12-29 | Release v0.1.0 | `gh release create v0.1.0 dist/*` | assets: `godot-mcp.mcpb` (63,961 B), wheel (47,710 B), sdist (58,943 B) at https://github.com/Lurima12/godot-mcp/releases/tag/v0.1.0 |
| 2026-12-29 | GitHub Actions CI | run 52518293955 on code commit `061f59d` | success (ruff, checkpoint gate, 18 unit tests on Python 3.12) |

## Assumptions

| ID | Assumption | Must confirm by |
|---|---|---|
| A1 | Config dir readable inside Flatpak via `$HOME` and `--env=GODOT_MCP_CONFIG_DIR` (confirmed by headless + live tests). | confirmed 2026-12-29 |
| A2 | Dynamic-port live discovery via `live.json` + fixed `live.token` (confirmed, including stale file fallback). | confirmed 2026-12-29 |
| A3 | Export templates absent; export reaches Godot and reports missing templates clearly; a successful build remains unverified. | confirmed 2026-12-29; templates not installed |

## Open questions

None blocking. Future decisions `D1..D4` are tracked in `ARCHITECTURE.md`.

## Known issues

- A successful **full binary** export was not observed on this machine because
  matching Godot 4.8 export templates are not installed (`export_templates`
  folder is empty; TPZ is 1.3 GB). Binary export invokes Godot's exporter,
  captures its output, and reports the clear missing-template failure. A real
  **PCK export** via `pack_only=true` succeeds and is verified (`GDPC` magic).
- No live-editor undo integration; `godot_execute_script` cannot catch GDScript
  runtime errors (they go to Godot's log and return `result: null`).

## Measurements

| Item | Value | Date |
|---|---|---|
| Headless bridge ready time | 0.664 s (first test project start) | 2026-12-29 |
| Unit + integration suite duration | 38.45 s initial; 43.52 s after PCK export test (20 tests; real Flatpak, live GUI window) | 2026-12-29 |
| Integration suite only | 30.46 s (2 tests) | 2026-12-29 |
| Render 320×180, Forward+ | 320×180 PNG, exit 0, under 30 s timeout | 2026-12-29 |

## Credits

Built for the owner by OpenCode. Godot is MIT-licensed; this repository ships
no Godot binaries.
