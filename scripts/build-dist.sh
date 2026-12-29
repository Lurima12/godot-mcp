#!/usr/bin/env bash
# Build Python distributions and the MCPB bundle into dist/.
set -euo pipefail
cd "$(dirname "$0")/.."

UV="${UV:-$(command -v uv || true)}"
if [ -z "$UV" ]; then
  echo "uv is required (https://docs.astral.sh/uv/)" >&2
  exit 1
fi
rm -rf dist .mcpb-build
mkdir -p dist

"$UV" build --out-dir dist
npx --yes @anthropic-ai/mcpb@2.1.2 validate manifest.json
npx --yes @anthropic-ai/mcpb@2.1.2 pack . dist/godot-mcp.mcpb

echo "Artifacts:"
ls -lh dist
