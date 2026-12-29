#!/usr/bin/env bash
# Verify a clean install from GitHub through uvx and pipx without touching user tool dirs.
set -euo pipefail
REPO_URL="${REPO_URL:-https://github.com/Lurima12/godot-mcp.git}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
UV="${UV:-$(command -v uv)}"

echo "== uvx clean cache =="
env UV_CACHE_DIR="$WORK/uv-cache" UV_TOOL_DIR="$WORK/uv-tools" UV_TOOL_BIN_DIR="$WORK/uv-bin" \
  "$UV" tool run --from "git+$REPO_URL" godot-mcp --version

echo "== pipx clean environment =="
python3 -m venv "$WORK/pipx-venv"
"$WORK/pipx-venv/bin/pip" install --quiet pipx
env PIPX_HOME="$WORK/pipx-home" PIPX_BIN_DIR="$WORK/pipx-bin" \
  "$WORK/pipx-venv/bin/pipx" install "git+$REPO_URL"
"$WORK/pipx-bin/godot-mcp" --version
echo "clean install checks passed"
