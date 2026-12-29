# ARCHITECTURE.md — how godot-mcp is built

Status: proposed structure to confirm during M1; update this file in the same
change as any structural edit.

## Components

```
MCP client ──stdio──┐
MCP client ──HTTP───┤ (bearer auth, optional remote via reverse proxy)
                    ▼
            godot-mcp (Python, MCPServer)
              ├─ BackendManager: auto → live ping → headless fallback
              ├─ BridgeClient: line-delimited JSON over 127.0.0.1 TCP
              ├─ ProcessRunner: run / import / export / render subprocesses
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

## Repository layout (suggested, to confirm)

```
pyproject.toml, manifest.json, server.py   # package, MCPB bundle, entry shim
src/godot_mcp/
  cli.py, config.py, server.py, http.py
  bridge.py, backends.py, processes.py
  install.py, doctor.py
  bridge/plugin.cfg, plugin.gd, bridge_actions.gd, headless_main.gd
tests/unit/, tests/integration/
scripts/checkpoint.py, build-dist.sh
docs/TOOLS.md, docs/DEVELOPMENT.md
.github/ISSUE_TEMPLATE/, workflows/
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

`ping`, `state`, `scene.list`, `scene.create`, `scene.open`, `scene.save`,
`scene.tree`, `node.get`, `node.add`, `node.set`, `node.delete`,
`script.list`, `script.read`, `script.write`, `script.attach`,
`asset.list`, `asset.scan`, `script.execute`.

Host-side `ProcessRunner` handles `project.create/open` file writes, runs
`run_project`, `render_scene`, `export_project`, and `import_assets`. File
operations that mutate `project.godot` or scripts use host paths, not the
bridge, so they work before any session exists.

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

## Open decisions

| ID | Decision | Default |
|---|---|---|
| D1 | Headless bridge uses a single fixed session file vs per-session ids. | Fixed files; one headless session per user, documented. Revisit if multiple servers are needed. |
| D2 | Recovery of an open scene after `--import` on headless. | `import_assets` runs a CLI import subprocess; bridge process stays alive, current scene stays in memory. |
| D3 | Export template availability. | Tool surfaces Godot's own error when templates are missing; installer does not download large templates. |
| D4 | Live GDScript `await` dispatch. | Async handler functions in plugin; verified in live integration tests. |
