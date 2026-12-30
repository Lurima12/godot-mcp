# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); code versions use
SemVer and documentation/checkpoint entries use ISO dates.

## [Unreleased]

## [0.4.0] - 2026-12-30

### Added (2026-12-30 backlog, G-1–G-4)
- **G-1 live editor Undo/Redo:** live `node.add` / `node.set` / `node.delete`
  now use `EditorInterface.get_editor_undo_redo()` actions (`MCP: ...`) with
  do/undo methods on the bridge actions object. Validation stays atomic before
  actions are created; non-live behavior is unchanged. Live integration test
  verifies undo/redo of add, delete, and set (old/new transform + visibility)
  and keeps using the bridge afterwards. Nodes involved in add/delete are kept
  alive in `_undo_keep` so redo works.
- **G-2 full templates + non-Linux export verified:** real
  `install-templates --platform all --force` downloaded the official 1.35 GB
  `Godot_v4.8-stable_export_templates.tpz`, verified its SHA-512 against
  `SHA512-SUMS.txt` (`1a9f1180…e307`), extracted all 36 template files (2.0 GB)
  into the Flatpak user templates folder. Integration test now also exports a
  Windows Desktop preset on Linux and verifies a real PE executable (`MZ`,
  >1 MB) alongside the Linux ELF.
- **G-3 Xvfb virtual display fallback:** `godot_render_scene(display="virtual")`
  now prefers gamescope, and falls back to a host `Xvfb` when gamescope is
  absent (`--backend headless` equivalent: private `:90–:199` display,
  `-screen 0 WxHx24 -nolisten tcp`, host `DISPLAY` set and Flatpak launched with
  `--env=DISPLAY=:N`, Xvfb killed afterwards). Verified with an extracted
  Ubuntu Xvfb 21.1.22 binary and no gamescope on PATH: Flatpak Godot 4.8
  rendered a 160×90 PNG (`display: "xvfb"`, llvmpipe Vulkan) with no host
  DISPLAY/WAYLAND. `auto` now picks window → gamescope → Xvfb → clear error.
- **G-4 multiple live Godot editors:** plugin writes `live-<pid>.json` plus the
  legacy `live.json`; server scans per-pid files first and ignores legacy when
  present. `probe_live_instances`/`select_live` select by
  `GODOT_MCP_LIVE_PROJECT` (`--live-project`) or raise `multiple_live_editors`
  with the open projects; `open_project` targets the matching editor. `doctor`
  lists all instances. Unit test covers two live servers, ambiguity error,
  selection, stale files; existing single live integration test still passes.
- Tests: 27 unit + 3 integration (30 total), all passing on 2026-12-30.

### Release (2026-12-30)
- GitHub release `v0.4.0` with `godot-mcp.mcpb`, wheel, sdist:
  https://github.com/Lurima12/godot-mcp/releases/tag/v0.4.0
- Clean uvx/pipx installs print `godot-mcp 0.4.0`; unpacked `.mcpb` entry prints
  0.4.0; CI run 52664202209 (Python 3.12, 27 unit tests + ruff + gate) passed on
  code commit `83c85c1`.

### Known limitations (0.4.0)
- Non-Linux export verified for Windows x86_64 only; macOS/Web/Android/iOS
  presets use the same documented mechanism but were not exported.
- Multiple live Godot editors selection is unit-tested; a two-editor live GUI
  integration test was not run. Cross-project `auto` still rejects a single
  live editor if it has a different project open.
- Multi-step UndoRedo grouping of several tool calls is not implemented; each
  live node call is one undo step; script/scene save operations are not undo
  steps. `_undo_keep` retains nodes involved in undoable add/delete until the
  plugin unloads.

## [0.3.0] - 2026-12-29

### Added (Gelombang 2–3, CR-2)
- **Windowless Godot rendering:** `godot_render_scene(..., display="auto"|"window"|"virtual")`.
  `virtual` runs the capture command under `gamescope --backend headless --xwayland-count 1`
  with host DISPLAY/WAYLAND variables removed, using gamescope's Xwayland display.
  Verified with Flatpak Godot 4.8 at 160×90 without host display variables; `auto`
  uses a desktop window when available, otherwise gamescope if installed, else
  returns `no_display_available`; explicit virtual without gamescope returns
  `virtual_display_unavailable`. Unit test covers display selection errors.
- **GDScript runtime error capture:** `script.execute` attaches a `Logger`
  (`OS.add_logger`/`OS.remove_logger`) around compile+run. Results include an
  `errors` array (`function`, `file`, `line`, `code`, `message`, `type`); compile
  failures include Godot's error text. Verified with a deliberate null-property
  runtime error (`result: null`, captured message).
- **Project backups:** new tool `godot_backup_project(label?)` zips project files
  (excluding `.godot`, `.git`, `node_modules`, `__pycache__`, symlinks) to
  `<config>/backups/projects/<project>-<UTC>[-label].zip` mode `0600`. Integration
  test verifies zip contents/exclusions; unit-tested via integration + helper.
- **Headless session isolation:** each managed headless process uses a random id
  and `headless-<id>.token` (0600) / `.port` / `.ready` files, passed via
  `GODOT_MCP_HEADLESS_ID`; `headless_main.gd` supports both session and legacy
  fixed names. Two `BackendManager`s sharing one config dir run independent
  projects; closing one leaves the other alive (integration test added). Doctor
  scans `headless*.ready`.
- Tests: 26 unit + 3 integration (29 total), all passing. `doctor` unchanged in
  shape except headless list `ready_files`.

### Release (2026-12-29)
- GitHub release `v0.3.0` with `godot-mcp.mcpb`, wheel, and sdist:
  https://github.com/Lurima12/godot-mcp/releases/tag/v0.3.0
- Clean uvx/pipx installs print `godot-mcp 0.3.0`; unpacked `.mcpb` entry prints
  0.3.0; CI run 52551147857 (Python 3.12, 26 unit tests + ruff + gate) passed on
  code commit `f913e04`.

### Known limitations (0.3.0)
- Live bridge node edits are still not added to Godot's editor Undo/Redo stack;
  `godot_backup_project` and git are the recovery path.
- Virtual rendering requires host `gamescope`; it is not bundled and was verified
  on this machine's Flatpak + Intel GPU setup. Desktop window rendering remains
  the default when a display exists.
- Full-archive `--platform all` download (1.35 GB) and non-Linux binary exports
  were not run.

## [0.2.0] - 2026-12-29

### Added
- **Native Godot support (CR-1):** `GODOT_MCP_RUNTIME=auto|flatpak|native` and
  `serve --runtime`, `doctor --runtime`, `install-templates --runtime`. `auto`
  uses Flatpak when installed, otherwise a native `godot`/`godot4`/`godot-4`/
  `godot4.8` on PATH; `GODOT_MCP_GODOT_CMD` remains the highest-priority custom
  command. Flatpak-only sandbox rules (`--env`, path visibility, template folder)
  now apply only when the selected runtime is Flatpak. Verified with the official
  native Godot 4.8 Linux binary: live editor, headless fallback, render PNG, and
  Linux binary export (75.8 MB ELF).
- **`godot-mcp install-templates`:** installs matching export templates for the
  selected runtime. Default `--platform linux` reads the official TPZ central
  directory over HTTP Range and downloads only `version.txt` + debug/release
  x86_64 templates (~60 MB compressed instead of 1.35 GB), verifying uncompressed
  size and ZIP CRC32 per member. Platforms: `linux`, `windows`, `macos`, `web`,
  `android`, `ios`, `all` (`all` streams the full archive and verifies SHA-512
  from `SHA512-SUMS.txt`, falling back to the GitHub API SHA-256 digest);
  `--archive` extracts a local TPZ; `--force` reinstalls; `--no-verify` skips
  whole-archive checksum lookup for `all`. Pre-releases require `--archive`.
- `doctor` now reports runtime kind/label and whether templates for the detected
  Godot version are installed.
- `GODOT_MCP_TEMPLATES_DIR` overrides the template root.
- Tests: 25 unit + 2 integration (27 total). New unit tests cover runtime
  selection, Flatpak/native/custom command building, template version/release
  mapping, local TPZ extraction, checksum helper, missing members, non-range
  server rejection, template roots. Integration test now performs a real Linux
  binary export when templates are installed.

### Release (2026-12-29)
- GitHub release `v0.2.0` with `godot-mcp.mcpb`, wheel, and sdist:
  https://github.com/Lurima12/godot-mcp/releases/tag/v0.2.0
- Clean uvx/pipx installs print `godot-mcp 0.2.0`; CI run 52538651248 (Python
  3.12, 25 unit tests + ruff + gate) passed on code commit `290c26d`. CI-only
  test fixes: force Flatpak runtime and mock Flatpak availability in the config
  unit test so it runs on runners without Flatpak/Godot.

### Verified (2026-12-29)
- `install-templates --platform linux` on Flatpak Godot 4.8: installed
  `version.txt`, `linux_debug.x86_64`, `linux_release.x86_64` into
  `~/.var/app/org.godotengine.Godot/data/godot/export_templates/4.8.stable`.
- Real `--export-release` in the integration suite produced a 75,858,760-byte
  ELF binary (`build/game.x86_64`), exit 0.
- Native Godot 4.8 MCP stdio end-to-end: live editor create/add/save, fallback
  headless, render 160×90, real Linux binary export 75.8 MB ELF.

### Known limitations (0.2.0)
- The 1.35 GB `--platform all` download was not run on the build machine; its
  archive extraction and checksum helper are unit-tested, and selective Linux
  installation is verified end-to-end. Non-Linux platform exports were not run.
- Rendering still opens a short-lived Godot window and needs a working display.

## [0.1.0] - 2026-12-29

### Added
- 2026-12-29: Initial spec pack (`AGENTS.md`, `INTERFACE.md`, `ARCHITECTURE.md`,
  `CRITERIA.md`, `PROGRESS.md`, `CHANGELOG.md`, MIT license, `.gitignore`).
- 2026-12-29: `scripts/checkpoint.py` documentation, secret, and commit gate.
- 2026-12-29: Private GitHub repository `Lurima12/godot-mcp` created (M0).

### Added (M1–M2, 2026-12-29)
- Python package `godot_mcp` (Python ≥3.11, `mcp>=2.4.1,<3`) with entry point
  `godot-mcp`; `serve` (stdio or Streamable HTTP), `install-bridge`, `doctor`.
- 24 typed `godot_*` tools, `backend="auto" | "live" | "headless"` on every
  tool, automatic live probe with headless fallback, and `godot_execute_script`
  GDScript fallback.
- Godot editor plugin (`addons/godot_mcp_bridge`) and headless `SceneTree`
  bridge sharing a single main-thread, loopback-only JSON-line RPC dispatcher.
- Host-side run/render/export/import operations, PNG frame capture via a
  short-lived windowed process, export preset listing, export invocation.
- `godot-mcp install-bridge` with add-on backup, idempotent copy, safe
  `[editor_plugins]` enable, and 0600 live token; `godot-mcp doctor`.
- Streamable HTTP transport with constant-time bearer check, 401 before MCP,
  DNS-rebinding Host/Origin validation, auto-generated 0600 token, opt-in
  non-loopback bind (`--allow-remote`, `--allowed-host`).
- Tests: 18 unit + 2 real Flatpak integration tests (headless full workflow;
  live editor GUI workflow, kill fallback). `ruff check` clean.
- End-user README, `docs/TOOLS.md`, `docs/DEVELOPMENT.md`, issue templates,
  CI workflow, `manifest.json` + `server.py` MCPB `uv` runtime bundle (built
  and inspected), `scripts/build-dist.sh`, `scripts/clean-install-check.sh`.

### Added (M3, 2026-12-29)
- GitHub release `v0.1.0` with `godot-mcp.mcpb`, wheel, and sdist:
  https://github.com/Lurima12/godot-mcp/releases/tag/v0.1.0
- Verified clean installs from GitHub with a clean uv cache and pipx venv,
  clean-uvx MCP stdio end-to-end workflow, and an unpacked MCPB bundle workflow.
- CI fixes: `uv venv --clear` because the uv setup action pre-creates `.venv`;
  fake-bridge test event renamed from `_stop` to `_stop_event` so it does not
  shadow `threading.Thread._stop` on Python 3.12.
- `godot_export_project(..., pack_only=true)`: real `.pck` export via Godot's
  `--export-pack`, which works without export templates. Missing `output_path`
  defaults to the preset's `export_path` with a `.pck` suffix (or
  `build/game.pck`); `debug` and `pack_only` are mutually exclusive. Integration
  test verifies the exported PCK magic (`GDPC`). Docs/README now point to
  pack-only as the template-free export option.

### Known limitations (M2/M3)
- A full release/debug binary export needs matching export templates, which are
  not installed on the build machine; that path is verified through its
  invocation and clear missing-template error. PCK export is fully verified.
- Render opens a short Godot window because the headless display driver cannot
  read back a viewport image.
