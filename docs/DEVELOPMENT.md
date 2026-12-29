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

## Remaining limitations and backlog (2026-12-30)

Work on these continues on 2026-12-30 with the owner. Nothing here is started
yet; v0.3.0 is the current shipped behavior. The task IDs match `PROGRESS.md`.

### G-1 — Live editor Undo/Redo integration

- **Today:** live `node.add` / `node.set` / `node.delete` mutate the scene
  directly and are not in Godot's editor Undo/Redo history. `godot_backup_project`
  and git are the recovery path; `docs/TOOLS.md` and README say so.
- **Proposed approach:** in live mode build `EditorUndoRedoManager` actions via
  `EditorInterface.get_editor_undo_redo()` and register do/undo methods for
  adding/removing nodes and setting old/new property dictionaries. Keep property
  validation before creating the action so failed calls stay atomic. Decide
  whether renames are undoable as part of `node.set` and how scene unsaved marks
  behave after undo. Scripts, scene open/save, and headless mode are out of scope.
- **Test plan:** live editor test — add a node, edit a property, delete it, call
  editor undo/redo between steps, assert node/property state and that the bridge
  stays alive; verify existing live tests and duplicate-name checks.
- **Risk:** UndoRedo actions hold object references; actions must not leak freed
  nodes, and undo after plugin reload is not guaranteed.

### G-2 — Full export-template archive and non-Linux exports

- **Today:** `install-templates --platform linux` is verified end-to-end
  (selective ZIP-range download of 3 members, CRC checks, real 64-bit Linux ELF
  export). `--platform all` (full ~1.35 GB TPZ with official SHA-512/SHA-256
  verification) and non-Linux binary exports have unit coverage only; the
  full-archive download was deliberately not run on the build machine.
- **Proposed approach:** in a session with time/disk, run
  `godot-mcp install-templates --platform all --force`, confirm checksum and
  extraction against the official 4.8-stable TPZ, and record results. Then
  export Windows x86_64 (selective `windows` templates ~70 MB compressed) and
  Web or macOS as a second platform; verify artifacts/sizes. Exercise the
  pre-release path with `--archive` against a matching/non-matching `version.txt`
  to confirm `template_version_mismatch`.
- **Watch-outs:** GitHub unauthenticated API rate limits (use `GITHUB_TOKEN`/`gh`
  for metadata if needed); disk space ~1.6 GB during `all`; do not commit TPZ
  files.

### G-3 — Virtual rendering without host gamescope

- **Today:** `display="virtual"` runs Godot under
  `gamescope --backend headless --xwayland-count 1`; Flatpak Godot reaches the
  Xwayland server through the X11 socket. Verified 160×90 PNG with no host
  `DISPLAY`/`WAYLAND_DISPLAY`. If gamescope is absent, `auto` returns
  `no_display_available` and explicit virtual returns `virtual_display_unavailable`.
- **Proposed approach:** probe for alternative virtual X servers (for example
  `Xvfb`/`xvfb-run`, or a gamescope binary inside a Flatpak SDK if available) and
  wrap the capture command similarly, passing `DISPLAY` through Flatpak's X11
  socket. Verify on a machine/session without gamescope before claiming support.
  Keep `gamescope` as the documented preferred backend and preserve honest error
  codes if no virtual backend is available.
- **Out of scope:** changing Godot's `--headless` dummy renderer; bundling a
  compositor inside the wheel.

### G-4 — Multiple live Godot editors on one config directory

- **Today:** headless sessions are isolated (`headless-<id>.{token,port,ready}`),
  but the live editor plugin writes a single `~/.config/godot-mcp/live.json`.
  Two Godot editor instances sharing one config dir would overwrite/race that
  file.
- **Proposed approach:** either write discovery files keyed by pid/port and have
  `probe_live` select by project path or explicit selector, or detect multiple
  entries and return a clear ambiguity error with the candidate projects; keep
  the token in `live.token` (0600) and never put it in discovery JSON. Update
  `doctor` and README/DEVELOPMENT concurrency notes.
- **Test plan:** launch two live editors with separate projects under different
  `GODOT_MCP_CONFIG_DIR` values first (baseline), then sharing one config dir;
  assert both are discoverable or clearly selectable, and `auto` never silently
  edits the wrong project.

### Not planned as part of this backlog

- Bundling Godot binaries or export templates in the package/repo.
- Supporting Godot 3.x.
- Replacing the stdio/HTTP transports or the MCP SDK version line.
