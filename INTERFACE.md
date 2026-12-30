# INTERFACE.md — what godot-mcp delivers

Status: approved brief, 2026-12-29; extended by CR-1 (native non-Flatpak runtime,
priority live, template-free/verified export, background jobs) and released as
v0.2.0. Facts marked **verified** were observed on the owner's machine.

## Change requests

- **CR-1 (owner, 2026-12-29):** support native Linux Godot/Blender builds as well
  as Flatpak; prioritize live mode; close Gelombang 1 limitations (Godot template
  installer + real binary export, Blender dynamic add-on path, Blender background
  worker for live render/export). Approved with "Lanjutkan progress terinterupsi".
- **CR-2 (owner, 2026-12-29, "Lanjut sampai beres"):** close Gelombang 2–3:
  windowless Godot rendering via gamescope virtual display, GDScript runtime
  error capture, project backup tool, and per-session headless file isolation.
  Released as v0.3.0.
- **CR-3 (owner, 2026-12-30):** complete the 2026-12-30 backlog — G-1 live
  node Undo/Redo via EditorUndoRedoManager; G-2 verify full template archive +
  non-Linux export; G-3 Xvfb fallback when gamescope is absent; G-4 multiple
  live Godot editors via per-pid discovery + `GODOT_MCP_LIVE_PROJECT`. Released
  as v0.4.0.

## Audience and goal

End users of Godot who want an AI assistant to inspect and edit projects, run
scenes, capture frames, and export builds through standard MCP. Clients include
Claude, ChatGPT, Cursor, Grok, and any other MCP-capable host.

## Verified environment

- Godot 4.8 (`4.8.stable.flathub.6b1d9928d`), Flatpak app
  `org.godotengine.Godot`, installation `system` (**verified**).
- Official native Godot 4.8 (`4.8.stable.official.6b1d9928d`, Linux x86_64 from
  the GitHub release) run through `GODOT_MCP_RUNTIME=native`: live editor,
  headless fallback, render, and Linux binary export all verified (**2026-12-29**).
- The Flatpak has host filesystem access, so projects and bridge files under
  `$HOME` are visible to it; host `/tmp` is not (**verified**). Native builds have
  no `/tmp` or `$HOME` restriction.
- Headless `--script` works and reports `DisplayServer=headless` (**verified**).
- Python 3.14.4, `uv` 0.14.0, MCP Python SDK 2.4.1 (requires Python >= 3.11)
  (**verified** 2026-12-29).

## Modes

| Mode | How it runs | Use for |
|---|---|---|
| `headless` | Server launches a managed `godot --headless --script <bridge>` process for the project. State is in memory; files persist. | Automation, no display, CI-like work. |
| `live` | Editor plugin in the running Godot editor project serves the bridge. | Editing the project the user has open. |
| `auto` | Default. Uses `live` when the live bridge answers a ping; otherwise starts or reuses the headless session. | Everyday use. |

Every tool takes `backend: "auto" | "live" | "headless" = "auto"`. If `live` is
requested while no editor bridge answers, the tool fails with a clear
instruction. If `auto` resolves to live and the target project differs, the
tool reports the mismatch and tells the caller to pass `backend="headless"`.

## Tools

All tools return a JSON object on success. Failures are MCP tool errors with a
stable `code` and a human-readable message. `backend` is accepted by every tool
and omitted from the rows below.

| Tool | Typed inputs (besides `backend`) | Result |
|---|---|---|
| `godot_get_state` | — | Resolved mode, Godot version, project path/name, current scene, live/headless status. |
| `godot_create_project` | `path`, `name?` | Creates `path/project.godot`; opens it in the selected backend. |
| `godot_open_project` | `path` | Attaches live to the matching project, or (re)starts the headless session there. |
| `godot_get_project_info` | — | Project name, path, main scene, autoloads, scene/script counts, current scene. |
| `godot_list_scenes` | — | Project-relative scene files with size. |
| `godot_create_scene` | `path`, `root_type="Node3D"`, `root_name?` | Saves a new `.tscn` and makes it current. |
| `godot_open_scene` | `path` | Opens a scene in the backend and makes it current. |
| `godot_save_scene` | `all=False` | Saves the current scene, or all open scenes when `all=true`. |
| `godot_get_scene_tree` | `max_depth=4` | Node tree with relative paths, names, types, and scripts. |
| `godot_get_node` | `node_path` | Owned properties, script path, child paths. |
| `godot_add_node` | `parent_path="."`, `node_type="Node3D"`, `name?`, `properties?` | Adds a node, persists ownership, marks the scene unsaved. |
| `godot_set_node_properties` | `node_path`, `properties` | Sets typed properties (JSON coercion for Vector/Color/NodePath). |
| `godot_delete_node` | `node_path` | Deletes a non-root node. |
| `godot_list_scripts` | — | Project-relative `.gd` files with size. |
| `godot_read_script` | `path` | Script text and line count. |
| `godot_write_script` | `path`, `content` | Creates or replaces a `.gd` file and refreshes the editor filesystem when live. |
| `godot_attach_script` | `node_path`, `script_path` | Loads and attaches a script to a node. |
| `godot_list_assets` | `path="."` | Files under the project subtree with extension, size, and import sibling flag. |
| `godot_import_assets` | — | Runs an import pass (`--import` headless, filesystem scan live). |
| `godot_run_project` | `scene?`, `timeout_seconds=15`, `display="headless"` | Runs the project/scene, returns exit code, output, timeout flag. |
| `godot_render_scene` | `output_path`, `scene?`, `width=1152`, `height=648`, `frames=3`, `timeout_seconds=30`, `display="auto"\|"window"\|"virtual"` | Renders a frame to PNG. `window`: brief visible Godot window (desktop). `virtual`: gamescope headless + Xwayland capture with no visible window/display. `auto`: window on desktop, else virtual when gamescope is installed. Returns actual dimensions and `display`/`display_requested`. |
| `godot_backup_project` | `label?` | Zips project files (excluding `.godot`, `.git`, `node_modules`, `__pycache__`, symlinks) under `<config>/backups/projects/` with mode `0600`; returns path, sizes, file count. |
| `godot_list_export_presets` | — | Presets parsed from `export_presets.cfg`. |
| `godot_export_project` | `preset_name?`, `output_path?`, `debug=False`, `pack_only=False`, `timeout_seconds=300` | Runs Godot's exporter and returns exit code and output. `pack_only=true` exports a `.pck` resource pack without needing export templates; release/debug binaries need matching templates. |
| `godot_execute_script` | `code`, `timeout_seconds=30` | Runs GDScript fallback in the backend; returns `result` (JSON-converted), `mode`, and `errors` captured by a Godot `Logger` during compilation/execution. Compile errors include Godot's error text. |

Paths inside the project are project-relative (`res://` accepted and normalized);
host paths are used for project roots and output files. `godot_execute_script`
runs a function body with `current_root`, `current_scene_path`, `mode`, and
`bridge` in scope. Live scripts may use `EditorInterface`. `return` yields a
JSON-compatible value; `await` is supported. Infinite loops can hang the app and
are the caller's responsibility.

## CLI and configuration

Entry point: `godot-mcp` (also `python -m godot_mcp`).

| Command | Behavior |
|---|---|
| `godot-mcp` / `godot-mcp serve` | MCP server over stdio (diagnostics to stderr only). |
| `godot-mcp serve [--live-project PATH] [--runtime ...] [--transport http ...]` | Streamable HTTP at `/mcp`, bearer auth required. Non-loopback hosts need `--allow-remote` and `--allowed-host`. `--live-project` selects one live editor when several share a config dir. |
| `godot-mcp install-bridge --project PATH` | Installs/enables the editor plugin and live token, backing up conflicts (works for Flatpak and native editors). |
| `godot-mcp install-templates [--platform linux\|windows\|macos\|web\|android\|ios\|all] [--archive FILE] [--force] [--no-verify] [--runtime ...]` | Installs matching export templates into the selected runtime's user folder. Specific platforms use selective HTTP-range extraction with per-member size/CRC32 checks (~60 MB for Linux); `all` downloads the full archive with official checksum verification; `--archive` works offline. |
| `godot-mcp doctor [--json] [--runtime ...]` | Reports runtime (Flatpak/native), version, templates, bridge files, live reachability, token permissions. |

HTTP token source order: `--token-file` > `GODOT_MCP_HTTP_TOKEN` >
`~/.config/godot-mcp/http.token` (created with mode `0600` when absent).

| Environment variable | Meaning |
|---|---|
| `GODOT_MCP_BACKEND` | Default backend: `auto`, `live`, `headless`. |
| `GODOT_MCP_PROJECT` | Project opened automatically by the headless session. |
| `GODOT_MCP_LIVE_PROJECT` | Select the live editor whose open project matches this path when several answer. |
| `GODOT_MCP_RUNTIME` | `auto` (Flatpak if installed, else native `godot`/`godot4` on PATH), `flatpak`, or `native`. |
| `GODOT_MCP_TEMPLATES_DIR` | Override the export-templates root (default: Flatpak user data dir or native XDG data dir). |
| `GODOT_MCP_FLATPAK_APP` | Flatpak app id (default `org.godotengine.Godot`). |
| `GODOT_MCP_GODOT_CMD` | Highest-priority command prefix override (Flatpak, native, or custom). |
| `GODOT_MCP_TIMEOUT` | Bridge request timeout in seconds (default 30). |
| `GODOT_MCP_HTTP_TOKEN` | Bearer token for HTTP transport. |

## Packaging and user-facing files

- Python package with wheel/sdist; `uvx --from git+https://github.com/Lurima12/godot-mcp godot-mcp`
  and `pipx install git+https://github.com/Lurima12/godot-mcp` work from a clean install.
- `.mcpb` bundle in GitHub Releases built from `manifest.json` with `mcpb pack`.
- `README.md` order: what it does + example prompts, requirements, quick install,
  per-client setup, safety notes, troubleshooting, feedback (GitHub Issues link).
- `docs/TOOLS.md` and `docs/DEVELOPMENT.md` hold tool details and developer
  material moved out of the README. Issue templates live in `.github/ISSUE_TEMPLATE/`.

## Requirement trace

R1 typed Godot tools; R2 not applicable (Blender repo); R3 modes; R4 MCP
transports; R5 security; R6 packaging; R7 README/docs split; R8 GitHub hygiene;
R9 documentation updates and checkpoint commits/tags; R10 Flatpak or native
runtime auto-detection and explicit override (CR-1); R11 export-template
installer with selective verified download and real binary export (CR-1);
R12 windowless gamescope render path, GDScript runtime error capture, project
backup zip, and per-session headless isolation (CR-2); R13 live editor
Undo/Redo for node add/set/delete, verified full template archive + Windows
export, Xvfb virtual render fallback, and multiple live editor discovery/selection
(CR-3).
