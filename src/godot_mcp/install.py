"""Installer for the live Godot editor plugin."""

from __future__ import annotations

import datetime as dt
import json
import re
import shutil
from importlib import resources
from pathlib import Path
from typing import Any

from .backends import RUNTIME_FILES, stage_runtime  # noqa: F401  (stage_runtime keeps runtime fresh)
from .config import Config
from .errors import GodotMcpError
from .files import atomic_write_text, ensure_dir, ensure_token
from .projects import project_root, read_project_metadata, require_visible_to_flatpak

PLUGIN_DIR_NAME = "godot_mcp_bridge"
PLUGIN_ENTRY = f"res://addons/{PLUGIN_DIR_NAME}/plugin.cfg"
PLUGIN_FILES = ("plugin.cfg", "plugin.gd", "bridge_server.gd", "bridge_actions.gd")
NEXT_STEP = (
    "Restart the Godot editor (or close and reopen the project). The bridge starts automatically; "
    "check the editor Output panel for 'godot-mcp live bridge listening'."
)


def _plugin_sources() -> dict[str, str]:
    package_bridge = resources.files("godot_mcp").joinpath("bridge")
    return {name: package_bridge.joinpath(name).read_text(encoding="utf-8") for name in PLUGIN_FILES}


def _existing_plugin_files(dest: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    if not dest.is_dir():
        return files
    for path in sorted(dest.rglob("*")):
        if path.is_file():
            try:
                files[path.relative_to(dest).as_posix()] = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                files[path.relative_to(dest).as_posix()] = "<binary>"
    return files


def enable_plugin_in_project_godot_text(text: str, entry: str = PLUGIN_ENTRY) -> tuple[str, bool]:
    """Return (new_text, changed) adding `entry` to [editor_plugins] enabled without reformatting the rest."""
    lines = text.splitlines(keepends=True)
    sec_start: int | None = None
    sec_end = len(lines)
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if sec_start is not None:
                sec_end = index
                break
            if stripped[1:-1].strip() == "editor_plugins":
                sec_start = index
    if sec_start is None:
        prefix = text
        if prefix and not prefix.endswith("\n"):
            prefix += "\n"
        if prefix and not prefix.endswith("\n\n"):
            prefix += "\n"
        block = f"[editor_plugins]\n\nenabled=PackedStringArray({json.dumps(entry)})\n"
        return prefix + block, True
    enabled_index: int | None = None
    for index in range(sec_start + 1, sec_end):
        if lines[index].lstrip().startswith("enabled="):
            enabled_index = index
            break
    newline = "\r\n" if lines[sec_start].endswith("\r\n") else "\n"
    if enabled_index is None:
        new_line = f"enabled=PackedStringArray({json.dumps(entry)}){newline}"
        insertion = [new_line, newline] if sec_end == len(lines) else [new_line]
        lines[sec_start + 1 : sec_start + 1] = insertion
        return "".join(lines), True
    line = lines[enabled_index]
    match = re.match(r"^(\s*)enabled\s*=\s*PackedStringArray\((.*)\)\s*$", line.rstrip("\r\n"))
    if not match:
        raise GodotMcpError(
            "project_godot_unexpected_format",
            "[editor_plugins] enabled= is not a PackedStringArray in project.godot",
            hint="Enable the plugin manually: Project > Project Settings > Plugins > Godot MCP Bridge.",
        )
    indent = match.group(1)
    raw_entries = re.findall(r'"((?:[^"\\]|\\.)*)"', match.group(2))
    entries = [json.loads(f'"{raw}"') for raw in raw_entries]
    if entry in entries:
        return text, False
    entries.append(entry)
    new_line = f"{indent}enabled=PackedStringArray({', '.join(json.dumps(item) for item in entries)}){newline}"
    if line.endswith("\r\n"):
        new_line = new_line
    lines[enabled_index] = new_line
    return "".join(lines), True


def install_bridge(config: Config, project_path: str) -> dict[str, Any]:
    target = project_root(project_path)
    require_visible_to_flatpak(target, config, label="project path")
    read_project_metadata(target)
    ensure_dir(config.config_dir, 0o700)
    stage_runtime(config)  # keep headless/capture scripts current too
    token = ensure_token(config.live_token_path)  # noqa: F841 (must exist with mode 0600)

    sources = _plugin_sources()
    dest = target / "addons" / PLUGIN_DIR_NAME
    existing = _existing_plugin_files(dest)
    same = dest.is_dir() and existing == sources
    backup_path: Path | None = None
    if dest.exists() and not same:
        stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
        backup_root = ensure_dir(config.backups_dir, 0o700) / f"godot-mcp-{stamp}"
        suffix = 1
        while backup_root.exists():
            suffix += 1
            backup_root = config.backups_dir / f"godot-mcp-{stamp}-{suffix}"
        backup_root.mkdir(parents=True, exist_ok=False)
        shutil.copytree(dest, backup_root / PLUGIN_DIR_NAME)
        backup_path = backup_root
        shutil.rmtree(dest)
    if not same:
        for relative, text in sources.items():
            atomic_write_text(dest / relative, text, mode=0o644)

    project_file = target / "project.godot"
    original = project_file.read_text(encoding="utf-8")
    updated, changed = enable_plugin_in_project_godot_text(original)
    if changed:
        atomic_write_text(project_file, updated, mode=0o644)

    return {
        "ok": True,
        "project_path": str(target),
        "plugin_dir": str(dest),
        "plugin_files_written": 0 if same else len(sources),
        "plugin_already_current": same,
        "project_godot_changed": changed,
        "enabled_entry": PLUGIN_ENTRY,
        "backup_path": str(backup_path) if backup_path else None,
        "token_file": str(config.live_token_path),
        "token_file_mode": "600",
        "next_step": NEXT_STEP,
    }
