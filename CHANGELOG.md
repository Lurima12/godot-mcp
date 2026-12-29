# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); code versions use
SemVer and documentation/checkpoint entries use ISO dates.

## [Unreleased]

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

### Known limitations (M2)
- Export templates are not installed on the build machine, so the exporter is
  verified through its invocation and clear missing-template error, not a
  successful exported binary.
- Render opens a short Godot window because the headless display driver cannot
  read back a viewport image.
