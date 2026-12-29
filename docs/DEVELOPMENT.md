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

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `GODOT_MCP_BACKEND` | `auto` | `auto`, `live`, or `headless`; when set to live/headless, `"auto"` follows it. |
| `GODOT_MCP_PROJECT` | unset | Project used when the headless session starts lazily. |
| `GODOT_MCP_FLATPAK_APP` | `org.godotengine.Godot` | Flatpak app id. |
| `GODOT_MCP_GODOT_CMD` | unset | Command prefix replacing `flatpak run --command=godot <app>` (e.g. a custom Godot binary). |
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

- Tested only against Godot 4.8 Flatpak on Linux/Wayland/X11. Godot 4.x
  versions with the same `EditorInterface`/`TCPServer`/`JSON` APIs are likely
  compatible but unverified.
- A full release/debug binary export depends on matching Godot export templates
  being installed; the repository does not download them (the 4.8 template
  archive is about 1.3 GB). A real `--export-pack` PCK export is verified in
  the integration suite (GDPC magic checked); the full binary path is verified
  through Godot's invocation and its missing-template error on the test machine.
- A live editor and a headless session can edit different projects at once;
  the live editor wins in `auto`. Pass `backend="headless"` for project work
  that must not touch the editor.
- One managed headless session per MCP server process; fixed runtime file names
  mean two MCP server processes sharing `~/.config/godot-mcp` can race for the
  headless slot. Use separate `GODOT_MCP_CONFIG_DIR` values if you need to run
  more than one concurrently (and note the Godot editor plugin only reads the
  default/its own process environment).
- No editor undo integration for live bridge edits.
