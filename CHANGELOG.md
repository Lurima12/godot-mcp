# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); code versions use
SemVer and documentation/checkpoint entries use ISO dates.

## [Unreleased]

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
