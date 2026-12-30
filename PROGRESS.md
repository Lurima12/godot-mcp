# PROGRESS.md — godot-mcp

```
STATE
milestone:      v0.4.0 shipped (2026-12-30 backlog G-1–G-4 complete)  updated: 2026-12-30  by: agent
done:           live editor undo/redo; full 1.35 GB templates SHA-512 + 36 files; Windows PE export; Xvfb render; multi-live discovery/selection; 30 tests; clean uvx/pipx; release v0.4.0; CI green
in flight:      none
next:           none — remaining limits documented (non-Linux beyond Windows, live two-editor GUI test, undo grouping, gamescope/Xvfb host dependency)
blocked by:     none
```

## Summary

MCP server for Godot 4.8 (Flatpak or native Linux build): typed tools plus GDScript fallback, headless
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
| M4 | v0.2.0: Flatpak + native runtime, `install-templates`, verified binary export | done 2026-12-29 (`checkpoint-v0.2.0`; [release v0.2.0](https://github.com/Lurima12/godot-mcp/releases/tag/v0.2.0)) |
| M5 | v0.3.0: gamescope virtual render, GDScript Logger capture, backup zip, headless session isolation | done 2026-12-29 (`checkpoint-v0.3.0`; [release v0.3.0](https://github.com/Lurima12/godot-mcp/releases/tag/v0.3.0)) |
| M6 | v0.4.0: G-1 live editor Undo/Redo, G-2 full templates + Windows export, G-3 Xvfb fallback, G-4 multi live editor selection | done 2026-12-30 (`checkpoint-v0.4.0`; [release v0.4.0](https://github.com/Lurima12/godot-mcp/releases/tag/v0.4.0)) |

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
| 2026-12-29 | Selective templates (CR-1) | `godot-mcp install-templates --platform linux` | downloaded version.txt + linux_debug/release.x86_64 via Range (CRC checked); installed to Flatpak user templates `4.8.stable` |
| 2026-12-29 | Real binary export (CR-1) | `test_headless_full_workflow` with templates installed | `godot_export_project` produced 75,858,760-byte ELF `build/game.x86_64`, exit 0 |
| 2026-12-29 | Native runtime (CR-1) | MCP stdio `serve --runtime native` with official Godot 4.8 Linux binary + native editor | STATE live; create scene/nodes/save live; fallback headless; render 160×90; native binary export 75,858,760 B ELF |
| 2026-12-29 | Full suite 0.2.0 | `.venv/bin/python -m pytest tests/unit tests/integration -q` | 27 passed in 41.17 s; ruff clean |
| 2026-12-29 | Clean install 0.2.0 | `scripts/clean-install-check.sh` at `773382a` | clean uvx cache + pipx venv print `godot-mcp 0.2.0` |
| 2026-12-29 | Release v0.2.0 | `gh release create v0.2.0 dist/*` | `godot-mcp.mcpb`, `godot_mcp-0.2.0-py3-none-any.whl`, sdist at https://github.com/Lurima12/godot-mcp/releases/tag/v0.2.0 |
| 2026-12-29 | GitHub Actions CI 0.2.0 | run 52538651248 on code commit `290c26d` | success (ruff, checkpoint gate, 25 unit tests on Python 3.12) |
| 2026-12-29 | Gamescope virtual render (CR-2) | `render_scene(display="virtual")` in headless integration test + manual probe with Flatpak Godot, no host DISPLAY/WAYLAND | `GODOT_MCP_RENDERED ... 160x90`, PNG valid, `display: virtual` |
| 2026-12-29 | GDScript runtime error capture (CR-2) | integration test `script.execute` with null property access | `result: null`, `errors` entry `Invalid access to property or key 'some_property' ...`; compile error text included |
| 2026-12-29 | Backup + session isolation (CR-2) | integration tests | backup zip contains project/scene, excludes `.godot`; two managers sharing config dir → two `headless-<id>.ready`, independent scenes, closing one keeps the other alive |
| 2026-12-29 | Full suite 0.3.0 | `.venv/bin/python -m pytest tests/unit tests/integration -q` | 29 passed in 52.22 s; ruff clean |
| 2026-12-29 | Clean install 0.3.0 | `scripts/clean-install-check.sh` at `f913e04` | clean uvx cache + pipx venv print `godot-mcp 0.3.0`; unpacked `.mcpb` entry prints 0.3.0 |
| 2026-12-29 | Release v0.3.0 | `gh release create v0.3.0 dist/*` | `godot-mcp.mcpb`, `godot_mcp-0.3.0-py3-none-any.whl`, sdist at https://github.com/Lurima12/godot-mcp/releases/tag/v0.3.0 |
| 2026-12-29 | GitHub Actions CI 0.3.0 | run 52551147857 on code commit `f913e04` | success (ruff, checkpoint gate, 26 unit tests on Python 3.12) |
| 2026-12-30 | G-1 live undo/redo | `test_live_gui_and_auto_fallback` | add/delete/set undone and redone through editor scene history; node states restored; bridge stayed live |
| 2026-12-30 | G-2 full archive + Windows export | `install-templates --platform all --force`; `test_headless_full_workflow` | SHA-512 `1a9f1180…e307` verified for 1.35 GB TPZ; 36 files / 2.0 GB extracted; Linux ELF + Windows PE (`MZ`) exports >1 MB |
| 2026-12-30 | G-3 Xvfb render | `render_scene(display="virtual")` with extracted Xvfb 21.1.22, no gamescope on PATH, no DISPLAY/WAYLAND | Flatpak Godot rendered 160×90 PNG via llvmpipe; result `display: "xvfb"`; Xvfb socket cleaned |
| 2026-12-30 | G-4 multi live editors | unit `test_multiple_live_editors_discovery_and_selection` + existing live test | two live servers discovered, ambiguity → `multiple_live_editors`, selector picks matching project, legacy ignored, stale files handled |
| 2026-12-30 | Full suite 0.4.0 | `.venv/bin/python -m pytest tests/unit tests/integration -q` | 30 passed in 53.10 s; ruff clean |
| 2026-12-30 | Clean install 0.4.0 | `scripts/clean-install-check.sh` at `83c85c1` | clean uvx + pipx print `godot-mcp 0.4.0`; unpacked `.mcpb` entry prints 0.4.0 |
| 2026-12-30 | Release v0.4.0 | `gh release create v0.4.0 dist/*` | `.mcpb`, wheel 0.4.0, sdist at https://github.com/Lurima12/godot-mcp/releases/tag/v0.4.0 |
| 2026-12-30 | GitHub Actions CI 0.4.0 | run 52664202209 on code commit `83c85c1` | success (ruff, checkpoint gate, 27 unit tests on Python 3.12) |

## Assumptions

| ID | Assumption | Must confirm by |
|---|---|---|
| A1 | Config dir readable inside Flatpak via `$HOME` and `--env=GODOT_MCP_CONFIG_DIR` (confirmed by headless + live tests). | confirmed 2026-12-29 |
| A2 | Dynamic-port live discovery via `live.json` + fixed `live.token` (confirmed, including stale file fallback). | confirmed 2026-12-29 |
| A3 | Export templates absent; export reaches Godot and reports missing templates clearly; a successful build remains unverified. | confirmed 2026-12-29; templates not installed |

## Open questions

None blocking. Future decisions `D1..D4` are tracked in `ARCHITECTURE.md`.

## Known issues (0.4.0)

- Non-Linux export is verified for Windows x86_64 only; macOS/Web/Android/iOS
  use the same preset/export mechanism but were not exported in tests.
- Multiple live Godot editors are discovered/selected via
  `GODOT_MCP_LIVE_PROJECT`; selection is unit-tested, but a two-editor live GUI
  integration test was not run. `auto` with one live editor still errors on a
  different project (use the matching editor or backend=headless).
- Live typed node calls are one undo step each; multi-call undo grouping and
  undo for scene/script saves are not implemented. `_undo_keep` retains nodes
  involved in undoable add/delete until plugin unload. Backup zip and git remain
  recommended for large changes.
- A full binary export for other platforms and pre-release auto-download remain
  unverified (use `--archive` for pre-releases); virtual rendering without a
  desktop needs host `gamescope` or `Xvfb`.
- GDScript runtime errors are captured, but infinite loops still require
  restarting Godot.

## Backlog — 2026-12-30 (completed)

All four items below were implemented and verified on 2026-12-30; details are
kept as design notes in
`docs/DEVELOPMENT.md#remaining-limitations-and-backlog-2026-12-30`.

| ID | Limitation to fix | Approach / files | Done when |
|---|---|---|---|
| G-1 | Live node/scene edits bypass Godot's editor Undo/Redo stack. | Route live `node.add` / `node.set` / `node.delete` through `EditorInterface.get_editor_undo_redo()` do/undo methods; keep validation-before-mutation; backup tool remains. Files: `bridge_actions.gd`, live integration test, `docs/TOOLS.md`. | Live integration test adds, edits, and deletes a node, then calls editor undo/redo and verifies each state; bridge stays alive; non-live behavior unchanged. |
| G-2 | Full `install-templates --platform all` and non-Linux exports unverified. | Run real 1.35 GB TPZ download + checksum verification + extraction on a machine with space/time; verify at least Windows x86_64 binary export from Linux; test pre-release `--archive`. Files: `templates.py`, integration tests, docs. | Real `--platform all` install succeeds with verified checksum; at least one non-Linux export produces a real artifact; results recorded in PROGRESS. |
| G-3 | Virtual rendering depends on host `gamescope`. | Detect additional virtual display backends (Xvfb or other X server) when gamescope is absent; keep clear error/hint and `display="auto"` behavior; test in an environment without gamescope. Files: `operations.py`, unit/integration tests, docs. | Rendering works without a desktop display and without gamescope when an alternate backend is installed, or the limitation is confirmed unavoidable and documented with exact alternatives. |
| G-4 | One live Godot editor per config dir (`live.json`). | Extend live discovery to multiple editor instances (e.g., per-port discovery files or registry with pid/project selectors) or define explicit instance selection; keep tokens secure. Files: `plugin.gd`, `bridge.py`, `backends.py`, tests, docs. | Two Godot editors sharing one config dir can both be discovered, or the tool reports an explicit, documented selection error instead of racing. |

## Measurements

| Item | Value | Date |
|---|---|---|
| Headless bridge ready time | 0.664 s (first test project start) | 2026-12-29 |
| Unit + integration suite duration | 38.45 s initial; 43.52 s after PCK export test; 41.17 s (27 tests, 0.2.0, real Flatpak + native export) | 2026-12-29 |
| Integration suite only | 30.46 s (2 tests) | 2026-12-29 |
| Render 320×180, Forward+ | 320×180 PNG, exit 0, under 30 s timeout | 2026-12-29 |

## Credits

Built for the owner by OpenCode. Godot is MIT-licensed; this repository ships
no Godot binaries.
