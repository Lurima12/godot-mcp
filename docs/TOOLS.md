# Tool reference

Every tool accepts `backend: "auto" | "live" | "headless"` (default `"auto"`).
`auto` uses the live editor when its bridge answers a ping and otherwise starts
or reuses the managed headless session. If `GODOT_MCP_BACKEND` is `live` or
`headless`, `"auto"` follows that setting as its default.

Success responses are JSON objects. Failures are MCP tool errors (`isError:
true`) whose text contains a JSON object:

```json
{"ok": false, "error": {"code": "node_not_found", "message": "Node not found: Player", "hint": "..."}}
```

Project-internal paths may be relative (`scenes/main.tscn`) or `res://` paths.
They are resolved inside the project root; escapes are rejected with
`invalid_path`. Host paths are used for project roots and output files.
Relative output paths resolve against the project root and must stay inside it.
Flatpak Godot can only see paths under your home directory.

## Project lifecycle

| Tool | Arguments | Returns / notes |
|---|---|---|
| `godot_backup_project` | `label?` | Zips project files (excluding `.godot`, `.git`, `node_modules`, `__pycache__`, symlinks) to `<config>/backups/projects/<project>-<UTC timestamp>[-label].zip` with mode `0600`. Returns `path`, `file_size_bytes`, `source_size_bytes`, `file_count`, `excluded_dirs`, `backend`. |
| `godot_get_state` | — | `backend`, `mode`, `godot_version`, `project_path`, `project_name`, `current_scene`, `current_scene_root`, `open_scenes`, `has_scene`, `managed_headless`, `live_available`, and `headless_start_seconds` when relevant. |
| `godot_create_project` | `path`, `name?` | Writes a minimal `project.godot` and starts a headless session. Refuses an existing project (`project_exists`) and cannot run through a live editor attached to another project. |
| `godot_open_project` | `path` | Opens an existing project. `auto`/`live`: attaches if the editor has this project open, otherwise errors (`live_bridge_unavailable`, `project_mismatch`). `headless`: (re)starts the managed session on that project. `auto` with no live editor starts headless. |
| `godot_get_project_info` | — | `name`, `config_version`, `features`, `main_scene`, `autoloads`, `scene_count`, `script_count`, `current_scene`, `open_scenes`, `godot_version`. |

A server process manages at most one headless Godot process. Opening another
project headless stops the previous one. Headless state lives in memory; saved
files persist. Read `~/.config/godot-mcp/headless.log` when startup or scripts
fail.

## Scenes and nodes

| Tool | Arguments | Returns / notes |
|---|---|---|
| `godot_list_scenes` | — | `files[]` with `path`, `extension`, `size_bytes`, `count`, `truncated`. Skips hidden folders and `.godot`. |
| `godot_create_scene` | `path` (`.tscn`/`.scn`), `root_type="Node3D"`, `root_name?` | Saves a new scene (`scene_exists` if the file exists) and makes it current. Live mode opens it in the editor. |
| `godot_open_scene` | `path` | Loads the scene and makes it current. Headless reloads from disk; live opens/focuses the editor tab. |
| `godot_save_scene` | `all=false` | Saves the current scene (`scene_unsaved` if it has no path), or all open scenes when `all=true` in live mode. Headless always saves the current scene. |
| `godot_get_scene_tree` | `max_depth=4` | `scene`, `tree` with `name`, `path`, `type`, `script`, `child_count`, `children`, and `truncated` when deeper nodes are omitted. |
| `godot_get_node` | `node_path` | Node summary plus `properties` (editable/stored properties, JSON-converted) and direct `children`. |
| `godot_add_node` | `parent_path="."`, `node_type="Node3D"`, `name?`, `properties?` | Adds a node, sets `owner` to the scene root so it persists, marks the live scene unsaved. Invalid type/property rolls the node back. |
| `godot_set_node_properties` | `node_path`, `properties` | Validates every key first, then applies values; unknown keys fail with `invalid_property` and no partial change. Include `name` to rename. |
| `godot_delete_node` | `node_path` | Removes a non-root node (`cannot_delete_root` for the root). |

**Live undo/redo:** in live mode, `godot_add_node`, `godot_set_node_properties`, and `godot_delete_node` are
registered as `MCP: ...` actions on the editor's scene Undo/Redo history. One call = one undo step;
nodes involved in add/delete are retained until plugin unload so redo works. Validation/coercion happens
before the action is created, so invalid calls remain atomic. Headless mode and scene create/open/save or
`godot_execute_script` are not part of editor undo history. When several live editors answer, set
`GODOT_MCP_LIVE_PROJECT` or the request fails with `multiple_live_editors` listing `projects`/`ports`.

### Property JSON coercion

The current property's Variant type decides conversion:

| Property type | Accepted JSON |
|---|---|
| `Vector2/3/4` and integer variants | `[x, y]`, `[x, y, z]`, `[x, y, z, w]` |
| `Quaternion` | `[x, y, z, w]` |
| `Color` | `"#rrggbb"`, `"red"`, or `[r, g, b]` / `[r, g, b, a]` (0–1 floats) |
| `NodePath` | string |
| `StringName` | string |
| `bool`, `int`, `float`, `String` | matching JSON primitive (numbers coerce between int/float, bool accepts 0/1) |
| Dictionaries, arrays, packed arrays | matching JSON array/object, converted to the packed type when needed |
| `Object` / `Resource` | Not supported from JSON; returns `invalid_property_value`. Use `godot_execute_script` to load and assign resources. |

`null` current values accept the raw JSON value. Transforms serialize as
`{"type": "Transform3D", "args": [...]}`; vectors/colors serialize as arrays.

## Scripts and assets

| Tool | Arguments | Returns / notes |
|---|---|---|
| `godot_list_scripts` | — | `.gd` files under the project (`res://` paths, sizes). |
| `godot_read_script` | `path` (`.gd`) | `content`, `lines`, `bytes`. Limit 5 MiB. |
| `godot_write_script` | `path` (`.gd`), `content` | Atomically creates/replaces the file and asks live editors to refresh it (`refreshed`). Returns `refresh_warning` instead of failing if refresh is unsupported. |
| `godot_attach_script` | `node_path`, `script_path` (`.gd`) | Loads the script and attaches it to the node. Headless rejects scripts that cannot instantiate (compile errors); live attaches through the editor's cache, where errors still appear in the Godot log. |
| `godot_list_assets` | `path="."` | Recursive listing below a project subdirectory: `path`, `extension`, `size_bytes`, `imported` (whether `<file>.import` exists), `count`, `truncated` (max 5000). Skips dotfiles, hidden dirs, symlinks, `node_modules`. |
| `godot_import_assets` | — | Live: triggers an editor filesystem scan. Headless: runs `godot --headless --path <project> --import` as a separate process (`exit_code`, `output`). Errors: `import_failed`, `import_timed_out`. |

## Run, render, export

| Tool | Arguments | Returns / notes |
|---|---|---|
| `godot_run_project` | `scene?`, `timeout_seconds=15` (1–600), `display="headless" \| "windowed"` | Saves the current scene, then runs the project/main scene or the given scene. Returns `exit_code`, `timed_out`, `output`, `scene`, `saved_before_run`. On timeout the process group is killed (`exit_code` is usually `-15`). A project with no main scene and no `scene` argument surfaces Godot's error output. |
| `godot_render_scene` | `output_path`, `scene?`, `width=1152`, `height=648` (64–4096), `frames=3` (1–30), `timeout_seconds=30`, `display="auto"\|"window"\|"virtual"` | Saves the current scene, then runs a capture process with an internal capture script, waits `frames` frames, and writes the viewport to PNG. `display="window"` opens a short-lived Godot window (desktop). `display="virtual"` runs Godot under `gamescope --backend headless --xwayland-count 1` (preferred) or, if gamescope is absent, under a private host `Xvfb` display `:90–:199` (`-screen 0 WxHx24 -nolisten tcp`, Flatpak receives `DISPLAY` via host env + `--env=DISPLAY=:N`, Xvfb killed afterwards). No visible window/desktop required. `display="auto"` picks `window` when `$DISPLAY`/`$WAYLAND_DISPLAY` exists, otherwise gamescope, otherwise Xvfb, else `no_display_available`. Result `display` is `window`, `virtual` (gamescope), or `xvfb`. Without `scene`, uses the current scene, else the project's main scene. Verifies PNG signature and returns actual `width`/`height`, `output_path`, `scene`, `display`, `display_requested`, `output`. Errors: `no_scene`, `no_display_available`, `virtual_display_unavailable`, `render_failed` (with Godot output in `details.output`). |
| `godot_list_export_presets` | — | Parses `export_presets.cfg` into `{index, name, platform, runnable, export_path, export_filter}` entries. No presets returns an empty list. |
| `godot_export_project` | `preset_name?`, `output_path?`, `debug=false`, `pack_only=false`, `timeout_seconds=300` | Saves the current scene, selects the named preset (or the only preset, else `preset_name_required`), resolves `output_path` (argument or preset's `export_path`), deletes a stale output file, and runs Godot's exporter. Default (`pack_only=false`) runs `--export-release` (or `--export-debug` when `debug=true`) and needs matching export templates. `pack_only=true` runs `--export-pack` and writes a `.pck` resource pack with no template requirement: `output_path` defaults to the preset's `export_path` with a `.pck` suffix, or `build/game.pck` if the preset has none. `debug` and `pack_only` cannot both be true. Returns `preset`, `platform`, `debug`, `pack_only`, `output_path`, `size_bytes`, `output`, `saved_before_export`. Failures: `no_export_presets`, `preset_not_found`, `output_path_required`, `invalid_path`, `export_failed` with `details.output`. For binary exports, missing templates are reported from Godot's own log; the hint points to `pack_only=true` as a template-free alternative. |

## Fallback: GDScript

`godot_execute_script(code, timeout_seconds=30)` wraps `code` as the body of a
generated `@tool extends RefCounted` script with these variables in scope:

| Name | Meaning |
|---|---|
| `current_root` | Current scene root (`Node`), or `null` when no scene is open. |
| `current_scene_path` | `res://` path of the current scene, or `""`. |
| `mode` | `"live"` or `"headless"`. |
| `bridge` | The bridge actions object (advanced use). |

Use `return <value>` to send a result (plain JSON, with vectors/colors as
arrays). `await` works: the bridge dispatcher awaits the generated `run()`
function. In live mode `EditorInterface` is available and changes should be
followed by `current_root`-based save or `godot_save_scene`. Scripts attached to
nodes only execute inside the running editor if they are `@tool` scripts; add
`@tool` before `extends` when a live helper method must be callable from
`godot_execute_script` or from the scene inside the editor.

A `Logger` capture is attached while the generated script compiles and runs.
The result is `{result, mode, errors}`; runtime errors appear in `errors` as
`{function, file, line, code, message, type}` and typically leave `result` as
`null`. Syntax errors return `script_compile_failed` with Godot's error text
when available. Infinite loops still block the app's main thread and the host
RPC times out (`bridge_timeout`) while the app remains busy; restart the
editor/close the project if that happens.

## Error codes

| Code | Meaning |
|---|---|
| `invalid_backend`, `invalid_params`, `invalid_config`, `invalid_path` | Caller/configuration mistakes. |
| `project_not_open`, `project_not_found`, `project_exists`, `project_mismatch`, `live_cannot_create` | Project lifecycle conflicts. |
| `live_bridge_unavailable` | Explicit live mode or a live-targeted operation found no editor bridge. |
| `headless_start_failed`, `headless_not_running`, `app_launch_failed`, `app_not_found` | Headless launch problems; inspect `details.output` or `~/.config/godot-mcp/headless.log`. |
| `bridge_timeout`, `bridge_unreachable`, `bridge_protocol_error` | Transport problems between the MCP server and Godot. |
| `no_scene`, `scene_not_found`, `scene_exists`, `scene_unsaved`, `scene_save_failed`, `scene_load_failed`, `scene_open_failed` | Scene operations. |
| `node_not_found`, `parent_not_found`, `unknown_node_type`, `not_a_node`, `invalid_property`, `invalid_property_value`, `cannot_delete_root` | Node operations. |
| `script_not_found`, `script_load_failed`, `script_compile_failed`, `file_not_found`, `file_too_large`, `invalid_encoding` | Script/file operations. |
| `render_failed`, `no_display_available`, `virtual_display_unavailable`, `no_export_presets`, `preset_not_found`, `preset_name_required`, `output_path_required`, `export_failed`, `import_failed`, `import_timed_out` | Run/render/export/import failures; `details.output` carries Godot's log excerpt. |
