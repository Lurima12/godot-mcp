# ARCHITECTURE.md — how godot-mcp is built

Status: implemented through M2 (2026-12-29); update this file in the same change
as any structural edit.

## Components

```
MCP client ──stdio──┐
MCP client ──HTTP───┤ (bearer auth, optional remote via reverse proxy)
                    ▼
            godot-mcp (Python, MCPServer)
              ├─ RuntimeChoice: custom cmd > Flatpak (auto) > native PATH binary
              ├─ BackendManager: auto → live ping → headless fallback
              ├─ BridgeClient: line-delimited JSON over 127.0.0.1 TCP
              ├─ ProcessRunner: run / import / export / render subprocesses
              ├─ TemplateInstaller: official TPZ ZIP-range or full archive
              └─ Installer: plugin copy, project.godot enable, tokens
                    │
        ┌───────────┴────────────┐
        ▼                        ▼
 live editor plugin        managed headless Godot
 (EditorPlugin, main       (godot --headless --script,
  thread, _process)         SceneTree, _process)
        │                        │
        └──── same bridge_actions.gd handlers ────┘
```

## Repository layout (implemented)

```
pyproject.toml, manifest.json, server.py, .mcpbignore   # package, MCPB bundle, shim
src/godot_mcp/
  cli.py, config.py, server.py, http.py, errors.py
  bridge.py, backends.py, operations.py, projects.py, files.py
  templates.py, install.py, doctor.py
  bridge/plugin.cfg, plugin.gd, bridge_server.gd, bridge_actions.gd,
         headless_main.gd, capture_main.gd
tests/unit/, tests/integration/
scripts/checkpoint.py, build-dist.sh, clean-install-check.sh
docs/TOOLS.md, docs/DEVELOPMENT.md
.github/ISSUE_TEMPLATE/, workflows/ci.yml
```

## Files and paths

| Path | Purpose | Mode |
|---|---|---|
| `~/.config/godot-mcp/live.token` | Token shared by installer, plugin, and server. | `0600` |
| `~/.config/godot-mcp/live.json` | Non-secret discovery: port, pid, project, version. | `0644` |
| `~/.config/godot-mcp/headless.token` | Per-session token written by the server. | `0600` |
| `~/.config/godot-mcp/headless.port` | Explicit port chosen by the server. | `0644` |
| `~/.config/godot-mcp/headless.ready` | Written by bridge after listening + auth ready. | `0644` |
| `~/.config/godot-mcp/runtime/` | Copy of headless bridge scripts readable inside Flatpak. | dir `0700` |
| `~/.config/godot-mcp/http.token` | Auto-generated HTTP bearer token. | `0600` |
| `~/.config/godot-mcp/backups/<ts>/` | Backups when the installer replaces a conflicting addon. | dir `0700` |

Why `$HOME/.config`: the Godot Flatpak sees `$HOME` (verified) but not host
`/tmp` (verified). Secrets never go into `live.json` or ready/port files.

## Bridge protocol

One request per TCP connection, one JSON line each way, UTF-8:

```
→ {"id":"1","token":"<hex>","action":"node.add","params":{...}}
← {"id":"1","ok":true,"result":{...}}
← {"id":"1","ok":false,"error":{"code":"node_not_found","message":"..."}}
```

- Listener binds `127.0.0.1` only. Tokens compare with constant-time equality.
- Max request line 8 MiB; malformed JSON or a bad token closes with an error.
- Actions are dispatched on the app main thread (Godot `_process`). The
  dispatcher may `await` frames, so opening scenes and scripts can settle.
- `script.execute` wraps the caller's GDScript in a `run()` function on a
  dynamic `GDScript` whose `source_code` is compiled with `.reload()`, assigns
  `current_root` / `current_scene_path` / `mode`, awaits the call, and converts
  the result with `JSON.from_native` (fallback converter for objects).

## Actions (RPC surface shared by both bridges)

`ping`, `state`, `scene.create`, `scene.open`, `scene.save`, `scene.tree`,
`node.get`, `node.add`, `node.set`, `node.delete`, `script.attach`,
`script.refresh`, `script.execute`, `asset.scan` (plus `shutdown`, handled by
`bridge_server.gd` only for headless sessions).

Host-side code handles filesystem-heavy work directly on the project directory:
project create/open, project info, scene/script/asset listing, script read and
write, execution of run/render/import/export subprocesses, and PNG/export
verification. Files that mutate `project.godot` or scripts use host paths, not
the bridge, so they work before any session exists. `run`, `render`, and
`export` call the bridge's `scene.save` first so open edits reach disk.

## Backend lifecycle

- Live probe: read `live.json`, require token file, TCP ping with short timeout
  (0.5 s), confirm project path if the tool needs one. A stale file falls back
  to headless under `auto`.
- Headless session: one managed process per server instance, tied to one
  project. Opening a different project stops the old process and starts a new
  one. The bridge is a `SceneTree` script; current scene root lives in memory
  and saves via `PackedScene.pack` + `ResourceSaver.save`.
- Shutdown: RPC `shutdown` where possible, then terminate/kill the child;
  stale discovery is removed by pid-checked cleanup.
- Locking: one re-entrant lock in `BackendManager` serializes backend switches
  and requests inside the MCP process. HTTP sessions share that manager.

## Installer

`install-bridge --project P` validates `P/project.godot`, copies
`addons/godot_mcp_bridge/` (backing up a differing existing copy), creates or
reuses `live.token` at `0600`, and adds
`res://addons/godot_mcp_bridge/plugin.cfg` to `[editor_plugins] enabled` while
preserving the rest of `project.godot`. It never claims the plugin is live
until the project is reloaded/reopened, which it prints as the final step.

## Security boundaries

- MCP stdio inherits the launcher's user; no network listener.
- MCP HTTP always requires `Authorization: Bearer <token>`. Requests carry
  Host/Origin checks (MCP SDK DNS-rebinding protection). Remote binds are opt-in
  (`--allow-remote --allowed-host`), plain HTTP is documented as loopback-only,
  and remote deployments must terminate TLS in a reverse proxy.
- Script execution is intentionally unrestricted inside the app's user context.
  README safety notes say so plainly; backups are the user's protection.
- Logs go to stderr and never print tokens or full request auth headers.

## Resolved decisions

| ID | Decision | Outcome |
|---|---|---|
| D1 | Headless bridge uses a single fixed session file vs per-session ids. | Fixed files; one headless session per server process, documented. Advisories in `docs/DEVELOPMENT.md`. |
| D2 | Recovery of an open scene after `--import` on headless. | `import_assets` runs a CLI import subprocess while the bridge process stays alive and keeps the current scene in memory; verified with an SVG import. |
| D3 | Export template availability. | Tool surfaces Godot's own error when templates are missing; installer does not download large templates. Missing-template path verified; successful build not yet verified. |
| D4 | Live GDScript `await` dispatch. | Async handler functions in plugin; verified in live integration tests, including `await`-capable wrapper and `@tool` requirement for dynamic scripts in the editor. |
| D5 | Live scene switching and tab activation. | `EditorInterface.open_scene_from_path` + two `process_frame` awaits; verified adding nodes, attaching scripts, saving, and reloading in a real editor. |
| D6 | Flatpak and native runtimes (CR-1). | `RuntimeChoice` resolves custom command > Flatpak (auto, if `flatpak info` succeeds) > native binary on PATH. `uses_flatpak()` gates sandbox-only path rules, `--env` flags, and Flatpak template dirs; Flatpak and native Godot 4.8 were both verified live + headless. |
| D7 | Export templates without bundling 1.35 GB. | `templates.py` reads the official TPZ central directory via HTTP Range and fetches only selected members (Linux: ~60 MB), verifying ZIP size + CRC32 per member and `version.txt`; `all` streams and checksum-verifies the full archive; `--archive` supports offline. Real Linux binary export verified after selective install. |
| D8 | Windowless Godot rendering (CR-2). | `render_scene(display="virtual")` wraps the Godot capture command in `gamescope --backend headless --xwayland-count 1 -W W -H H --` with host DISPLAY/WAYLAND variables removed; Flatpak Godot reaches gamescope's Xwayland through the X11 socket. Verified 160×90 PNG with no host display variables. `auto` = window when a desktop display exists, else virtual if gamescope is on PATH, else `no_display_available`. |
| D10 | Undo/redo, multi-live discovery, Xvfb, full templates (CR-3). | Live node add/set/delete use `EditorUndoRedoManager` actions with custom context `root` and underscore callbacks on `bridge_actions.gd`; `_undo_keep` retains nodes for redo. Plugin writes `live-<pid>.json` + legacy `live.json`; host reads per-pid files first, `select_live` uses `GODOT_MCP_LIVE_PROJECT` or raises `multiple_live_editors`. Render display: window → gamescope (`virtual`) → private Xvfb (`xvfb`); Xvfb receives host `DISPLAY` + Flatpak `--env=DISPLAY`. Full templates verified via SHA-512 official checksum; Windows PE export tested on Linux. |
| D9 | Runtime errors, backups, and multi-instance sessions (CR-2). | `_McpLogCapture extends Logger` via `OS.add_logger/remove_logger` collects runtime/compile errors into `errors`; `godot_backup_project` zips project files (excluding `.godot`, `.git`, `node_modules`, `__pycache__`, symlinks) with 0600 mode; each `HeadlessSession` uses a random id for `headless-<id>.{token,port,ready}` passed as `GODOT_MCP_HEADLESS_ID` (legacy fixed names still supported), so independent servers can share a config dir. |
