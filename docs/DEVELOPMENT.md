# Developer guide

This file holds architecture, testing, packaging, and remote-access details that
are intentionally kept out of the end-user README. Requirements live in
[`INTERFACE.md`](../INTERFACE.md), limits in [`CRITERIA.md`](../CRITERIA.md), and
the current state in [`PROGRESS.md`](../PROGRESS.md).

## Repository layout

```
src/godot_mcp/
  cli.py            godot-mcp entry point (serve, install-bridge, doctor)
  config.py         environment variables and paths
  server.py         MCPServer + 24 typed godot_* tools
  http.py           Streamable HTTP, bearer middleware, host/origin checks
  bridge.py         loopback JSON-line client, live discovery/probe
  backends.py       auto/live/headless resolution, managed headless session
  operations.py     project files, run, render, import, export
  templates.py      export-template installer (selective HTTP-range ZIP reader + full archive)
  install.py        editor plugin installer + project.godot enable
  doctor.py         diagnostics
  projects.py       path safety, file listing, project/export parsing
  files.py          atomic writes, 0600 token files
  bridge/           GDScript bridge + editor plugin + capture script (runtime data)
tests/unit/         fast tests with fake TCP/HTTP servers; no Flatpak needed
tests/integration/  real Flatpak Godot tests (headless + live GUI)
scripts/            checkpoint.py, build-dist.sh, clean-install-check.sh
docs/               TOOLS.md, DEVELOPMENT.md
```

## Running from source

```bash
uv venv
uv pip install -e . pytest ruff
.venv/bin/godot-mcp --version
.venv/bin/python -m pytest tests/unit -q
.venv/bin/python -m pytest tests/integration -q   # needs Flatpak Godot + display for live test
.venv/bin/ruff check src tests scripts
```

Integration tests create throwaway projects/config dirs under
`~/.cache/godot-mcp-tests/` (not `/tmp`: Flatpak Godot cannot see host `/tmp`)
and remove them afterwards. They never touch user projects. The live test opens
a Godot editor window for that throwaway project and closes it afterwards.

## How the bridge works

- The MCP server and Godot exchange one JSON line per TCP connection:
  `{"id", "token", "action", "params"}` → `{"id", "ok", "result" | "error"}`.
- Listeners bind `127.0.0.1` only. Requests are handled on Godot's main thread
  (`_process` for the plugin, the headless `SceneTree` loop for headless).
  The dispatcher is async and `await`s frame ticks after opening a scene, so the
  editor can activate it before the reply is sent.
- Tokens live in `~/.config/godot-mcp/live.token` and `headless.token` (mode
  `0600`). Discovery/ready/port files contain no secrets. A bad token returns
  `unauthorized` and one request per connection is enforced.
- Headless runs `flatpak run --env=GODOT_MCP_CONFIG_DIR=<dir> --command=godot
  org.godotengine.Godot --headless --path <project> --script
  <config>/runtime/headless_main.gd`. Runtime scripts are copied out of the
  Python package into `~/.config/godot-mcp/runtime/` so the Flatpak can read
  them.
- `godot_execute_script` compiles a generated `@tool extends RefCounted` script
  at runtime. `@tool` is required because non-tool scripts cannot be instantiated
  inside a running editor.
- `godot_render_scene` launches a separate windowed process with
  `capture_main.gd`; Godot's headless display driver cannot produce a
  viewport image. This is why rendering opens a brief window and needs a
  graphical session.
- Host-side project/file operations (listing, script read/write, project info,
  run/import/export) act on the project directory directly and use the bridge
  only where in-memory state is needed. Run/render/export save the open scene
  first.

## Runtime selection (Flatpak or native)

`GODOT_MCP_RUNTIME` (`--runtime` on `serve`, `doctor`, `install-templates`) selects how the
Godot executable is launched:

| Setting | Behaviour |
|---|---|
| `auto` (default) | Use Flatpak `org.godotengine.Godot` (`flatpak info` must succeed); otherwise search `PATH` for `godot`, `godot4`, `godot-4`, `godot4.8`. |
| `flatpak` | Force `flatpak run --command=godot <app>`; fails with `app_not_found` if the app is missing. |
| `native` | Force the native binary on `PATH`; fails with `app_not_found` if none is found. |
| `GODOT_MCP_GODOT_CMD` set | Highest priority: its words become the command prefix (for any executable, including a wrapper around Flatpak); `uses_flatpak()` is false, so path restrictions and template locations are native-style unless overridden. |

The live editor plugin is always project-local (`addons/godot_mcp_bridge`), so the
same `install-bridge --project` works for Flatpak and native editors. Only the
Flatpak runtime is sandboxed: path checks (`path_not_visible_to_flatpak`), the
`--env=` handling, and Flatpak user paths apply only when `uses_flatpak()` is true.
`doctor` reports `runtime.kind`, `runtime.label`, and `runtime.uses_flatpak`.

## Export templates

`godot-mcp install-templates --platform <linux|windows|macos|web|android|ios|all>`:

- Detects the selected runtime and runs `<godot> --version` to derive the template
  folder (e.g. `4.8.stable`). Stable releases map to the official GitHub release
  tag (`4.8-stable`) and asset (`Godot_v4.8-stable_export_templates.tpz`).
- **Specific platform (default `linux`):** uses a small HTTP-range ZIP reader
  (`templates.py: RemoteZip`) to fetch the ZIP central directory and only the
  needed members (`version.txt`, `linux_debug.x86_64`, `linux_release.x86_64`).
  Every member's uncompressed size and ZIP CRC32 are verified; files are staged
  in a temp directory, `version.txt` is checked against the detected folder, and
  only then moved into `<templates_root>/<version>/`. Linux needs about 60 MB
  instead of the 1.35 GB full archive.
- **`all`:** streams the complete TPZ to `~/.cache/godot-mcp/templates/`,
  verifies SHA-512 from the release's `SHA512-SUMS.txt` (falling back to the
  GitHub API asset SHA-256 digest), extracts every `templates/*` member, and
  records metadata in `.godot-mcp-templates.json`.
- **`--archive FILE`:** offline extraction from a local `.tpz`; still checks that
  `version.txt` matches the selected Godot version.
- Destination: Flatpak `~/.var/app/org.godotengine.Godot/data/godot/export_templates/<version>/`;
  native `$XDG_DATA_HOME/godot/export_templates/<version>/` (default
  `~/.local/share/godot/export_templates/<version>/`). Override with
  `GODOT_MCP_TEMPLATES_DIR`. Existing files are skipped unless `--force`.
- Pre-release versions are not auto-downloaded (`unsupported_template_version`);
  use `--archive` with the matching TPZ.
- Verified on this machine: selective Linux install of 4.8.stable (three members,
  CRC-checked), followed by a real `--export-release` Linux binary export in the
  integration suite (ELF, 75.8 MB). The full-archive `_verify_file` checksum helper
  and local archive extraction are unit-tested; the 1.35 GB `--platform all`
  download itself was not run on this machine.

## Rendering: window, virtual display, and error capture

- `godot_render_scene(display="auto"|"window"|"virtual")`: `window` runs the capture script in a
  short-lived Godot process; `virtual` runs the Godot command under
  `gamescope --backend headless --xwayland-count 1 -W <w> -H <h> -- ...` with
  `DISPLAY`/`WAYLAND_DISPLAY` removed from the environment so gamescope uses its own
  Xwayland server. Flatpak Godot connects to that Xwayland server through its X11
  socket. Verified on this machine with Flatpak Godot 4.8 at 160×90 with both
  display variables unset (`GODOT_MCP_RENDERED ... 160x90`). `auto` prefers the
  window on desktop sessions and falls back to `virtual` when no display exists
  and `gamescope` is on PATH; otherwise it returns `no_display_available`.
  `gamescope` is a host dependency (not bundled).
- `godot_execute_script` attaches a `Logger` subclass (`OS.add_logger` /
  `OS.remove_logger`) around compilation and execution. Captured errors are
  returned in `errors` and the last error text is appended to
  `script_compile_failed` messages. Verified with a deliberate null-property
  runtime error, which returned `result: null` plus
  `Invalid access to property or key 'some_property' ...`.
- `godot_backup_project(label?)` zips project files into the config backups
  folder, skipping `.godot`, `.git`, `node_modules`, `__pycache__`, and symlinks.

## Headless session isolation

Each managed headless process gets a random session id (`uuid4().hex[:10]`).
Its files are `headless-<id>.token` (0600), `headless-<id>.port`, and
`headless-<id>.ready` under the config directory, and the id is passed to Godot
as `GODOT_MCP_HEADLESS_ID` (through `flatpak run --env=` in Flatpak mode).
`headless_main.gd` uses those names (the old fixed names remain supported when
no id is set). Two MCP servers can therefore share one config directory without
overwriting each other's headless files; `doctor` scans `headless*.ready`.
The live bridge still uses a single `live.json` per config directory, so one
live editor per config directory is expected.

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `GODOT_MCP_BACKEND` | `auto` | `auto`, `live`, or `headless`; when set to live/headless, `"auto"` follows it. |
| `GODOT_MCP_RUNTIME` | `auto` | `auto`, `flatpak`, or `native`. |
| `GODOT_MCP_TEMPLATES_DIR` | runtime default | Override the export-templates root (the version folder is created inside it). |
| `GODOT_MCP_PROJECT` | unset | Project used when the headless session starts lazily. |
| `GODOT_MCP_FLATPAK_APP` | `org.godotengine.Godot` | Flatpak app id. |
| `GODOT_MCP_GODOT_CMD` | unset | Highest-priority command prefix replacing both Flatpak and native discovery (e.g. `/opt/godot`). |
| `GODOT_MCP_TIMEOUT` | `30` | Bridge request timeout in seconds. |
| `GODOT_MCP_HTTP_TOKEN` | unset | HTTP bearer token (≥16 chars); overrides the auto-generated token file. |
| `GODOT_MCP_CONFIG_DIR` | `~/.config/godot-mcp` | Config/token/runtime directory. Must be under `$HOME` for Flatpak to read it. |

## Remote HTTP setup

The default `127.0.0.1` bind plus an SSH tunnel covers a client on another
computer that can run SSH. For cloud clients that need a public HTTPS URL, put
a TLS reverse proxy on the same machine and keep the MCP server on loopback.
Example (Caddy; adapt for nginx or another TLS proxy):

```caddyfile
mcp.example.com {
    reverse_proxy 127.0.0.1:8765
}
```

```bash
TOKEN=$(cat ~/.config/godot-mcp/http.token)
godot-mcp serve --transport http --host 127.0.0.1 --port 8765
# In the client: URL https://mcp.example.com/mcp
# Header: Authorization: Bearer $TOKEN
```

Direct non-loopback binds are refused unless you pass both `--allow-remote` and
at least one `--allowed-host`; for browser-based clients also pass
`--allowed-origin` for each allowed origin. Those flags only relax the bind and
Host/Origin checks — they do **not** add TLS. Anyone who obtains the token can
run arbitrary project edits and GDScript on your machine. Use a long random
token, rotate it by deleting/regenerating `http.token` or changing
`GODOT_MCP_HTTP_TOKEN`, restrict access at the proxy (IP allowlist, SSO), and
never port-forward plain HTTP. The server validates `Host`/`Origin` headers via
the MCP SDK's DNS-rebinding protection and rejects every unauthenticated HTTP
request with 401 before it reaches MCP.

## Packaging

- `scripts/build-dist.sh` builds wheel/sdist and runs `npx @anthropic-ai/mcpb
  validate manifest.json` + `npx @anthropic-ai/mcpb pack . dist/godot-mcp.mcpb`.
  The bundle uses the MCPB `uv` runtime (`manifest_version 0.4`,
  `server.type = "uv"`), so it needs no bundled virtualenv.
- `manifest.json` points at `server.py`, a small shim that adds `src/` to
  `sys.path` and calls `godot_mcp.cli.main`. `.mcpbignore` keeps tests, docs,
  caches, and local artifacts out of the archive.
- Clean install is verified through `uvx` and `pipx` from the GitHub repository,
  not only from a local checkout.

## Checkpoint rule

`python scripts/checkpoint.py --check-only` validates required docs, the
`PROGRESS.md` STATE block, the `CHANGELOG.md` Unreleased section, secret/token
patterns, absolute owner home paths, and the full git history. To checkpoint:

```bash
python scripts/checkpoint.py --message "feat(scope): ..." --tag checkpoint-vX.Y.Z
```

The script updates the `updated:` date in the STATE block, stages everything,
commits, and creates the annotated tag. `.github/workflows/ci.yml` runs unit
tests, ruff, and the check-only gate on pushes and pull requests.

## Known limitations

- Tested against Godot 4.8 Flatpak and the official Godot 4.8 native Linux
  binary on Linux/Wayland/X11. Other Godot 4.x versions are likely compatible
  but unverified; auto-download of templates only supports stable releases.
- A full release/debug binary export needs matching Godot export templates;
  the repository does not bundle them. `install-templates --platform linux`
  installs them from the official archive and the Linux binary export is
  verified in the integration suite. Other platforms use the same ZIP-range
  mechanism but were not exported in tests on this machine. The full-archive
  download path is implemented and its checksum helper is unit-tested; the
  1.35 GB `--platform all` download itself was not run.
- A live editor and a headless session can edit different projects at once;
  the live editor wins in `auto`. Pass `backend="headless"` for project work
  that must not touch the editor.
- Headless sessions are isolated per server process via session ids, so multiple
  MCP servers can share a config dir. Live discovery still uses one `live.json`
  per config dir; run one live editor per config dir. The Godot editor plugin
  reads its config dir from its process environment (`GODOT_MCP_CONFIG_DIR`) or
  the default `~/.config/godot-mcp`.
- Live bridge node edits are not added to Godot's editor Undo/Redo stack; use
  `godot_backup_project` (zip under `backups/projects/`) or git before large
  changes. Rendering on a desktop uses a short-lived window; headless rendering
  needs `gamescope` installed on the host for the virtual display.

## Backlog completed on 2026-12-30 (v0.4.0)

The 2026-12-30 backlog (CR-3) is complete. The tasks are kept here as design
notes; current shipped behavior is v0.4.0. Task IDs match `PROGRESS.md`.

### G-1 — Live editor Undo/Redo integration (done)

- **Behavior:** live `node.add` / `node.set` / `node.delete` create
  `EditorUndoRedoManager` actions via `EditorInterface.get_editor_undo_redo()`
  with custom context `root`, labelled `MCP: Add ...` / `MCP: Set Node
  Properties` / `MCP: Delete ...`. Do/undo methods (`_undo_add_node`,
  `_undo_remove_node`, `_undo_apply_changes`) live on `bridge_actions.gd`;
  `file.snapshot`-style Node references for added/deleted nodes are held in
  `_undo_keep` so redo works. Property validation/coercion runs in
  `_prepare_properties` before creating the action, so invalid calls stay atomic.
  Non-live code paths still mutate directly.
- **Verification:** live integration test helper reads the scene history with
  `get_object_history_id(current_root)` and runs `undo()`/`redo()`:
  add `UndoNode` → undo removes → redo restores; delete → undo restores → redo
  removes; `FromMCP` set → undo restores `[1,2,3]`/visible → redo restores
  `[4,5,6]`/hidden. The bridge stays live afterwards.
- **Limits:** one undo step per tool call; no multi-call grouping; scene
  open/create/save and GDScript execution are not undo steps. `_undo_keep`
  retains nodes involved in add/delete until the plugin unloads.

### G-2 — Full export-template archive and non-Linux exports (done)

- `godot-mcp install-templates --platform all --force` was run for real on
  2026-12-30: the 1.35 GB `Godot_v4.8-stable_export_templates.tpz` downloaded
  to `~/.cache/godot-mcp/templates/`, its SHA-512 matched the official
  `SHA512-SUMS.txt` (`1a9f1180…e307`), and all 36 template files (2.0 GB) were
  installed to the Flatpak user templates folder; metadata records
  `mode: full_archive` and `integrity: sha512/sha256 whole archive`.
- Integration test now adds a Windows Desktop preset when
  `windows_release_x86_64.exe` is present and exports `build/game.exe` from
  Linux, asserting PE magic `MZ` and size > 1 MB alongside the Linux ELF.
- **Remaining:** macOS/Web/Android/iOS presets were not exported; pre-release
  auto-download is still unsupported (use `--archive` with matching
  `version.txt`).

### G-3 — Virtual rendering without host gamescope (done)

- `_resolve_render_display()` order: `window` on desktop → gamescope (`virtual`)
  → Xvfb (`xvfb`) → explicit `no_display_available` /
  `virtual_display_unavailable`. `display="virtual"` prefers gamescope, then
  Xvfb.
- Xvfb path: picks a free display `:90–:199`, starts
  `Xvfb :N -screen 0 WxHx24 -nolisten tcp -noreset` in its own process group,
  waits for `/tmp/.X11-unix/XN`, sets host `DISPLAY=:N` (so `flatpak run` exposes
  that X socket) and injects `--env=DISPLAY=:N` for Flatpak Godot, then kills
  Xvfb in `finally`. Verified with an extracted Ubuntu `Xvfb 21.1.22` binary,
  gamescope absent from `PATH`, and no host `DISPLAY`/`WAYLAND_DISPLAY`: Flatpak
  Godot 4.8 rendered a 160×90 PNG via llvmpipe, result `display: "xvfb"`, and
  the private X socket was removed. Unit tests cover the selection order/errors.
- **Remaining:** the host must provide gamescope or Xvfb; neither is bundled.
  On full desktops a short-lived window remains the default (`window`).

### G-4 — Multiple live Godot editors on one config directory (done)

- `plugin.gd` writes `live-<pid>.json` plus the legacy `live.json`; exit removes
  both if their pid matches. `read_live_infos()` reads per-pid files first and
  ignores legacy `live.json` while any per-pid file exists.
  `probe_live_instances()` pings each; `select_live()`:
  - no probes → `None` (auto falls back to headless);
  - `GODOT_MCP_LIVE_PROJECT` (or `--live-project`) set → probe with matching
    resolved project path, else `None`;
  - one probe → it;
  - multiple probes → `multiple_live_editors` with `details.projects/ports` and
    a hint listing the open projects.
  `open_project` picks the editor whose project matches the requested path and
  raises `project_mismatch` if only other projects are open. `doctor` lists all
  instances.
- **Verification:** unit test with two fake live servers covers discovery,
  ambiguity, selection, missing selection, stale files, and legacy suppression;
  the existing single-editor live integration test still passes.
- **Remaining:** a two-editor live GUI integration test was not run; legacy
  `live.json` is kept for older servers and overwritten by the latest editor
  (new servers ignore it when per-pid files exist).

## Remaining limitations after v0.4.0

- Non-Linux export verified for Windows x86_64 only (macOS/Web/Android/iOS
  untested).
- Live multi-editor selection is unit-tested, not live-GUI-tested with two
  editors. Multi-call undo grouping and undo of script/scene-save operations are
  not implemented; `godot_backup_project`/git remain the recovery path.
- Template auto-download supports stable releases only; pre-releases need
  `--archive`.
- Windowless rendering requires host gamescope or Xvfb.
