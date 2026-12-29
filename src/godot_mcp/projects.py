"""Project-file helpers: safe paths, listing, and project.godot metadata."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .config import Config
from .errors import GodotMcpError

MAX_LIST_ENTRIES = 5000


def project_root(raw: str | Path) -> Path:
    return Path(raw).expanduser().resolve()


def require_visible_to_flatpak(path: Path, config: Config, *, label: str = "path") -> None:
    """Flatpak Godot sees $HOME (host) but not host /tmp; native/custom Godot is unrestricted."""
    if not config.uses_flatpak():
        return
    home = Path.home().resolve()
    resolved = path.expanduser().resolve()
    if not resolved.is_relative_to(home):
        raise GodotMcpError(
            "path_not_visible_to_flatpak",
            f"{label} must be inside your home directory for Flatpak Godot: {resolved}",
            hint=("Move the project or output under $HOME, or use a native Godot (GODOT_MCP_RUNTIME=native / GODOT_MCP_GODOT_CMD)."),
        )


def _safe_rel(root: Path, raw: str) -> tuple[Path, str]:
    value = (raw or "").strip().replace("\\", "/")
    if value.startswith("res://"):
        rel = value[6:]
    elif value.startswith("/"):
        candidate = Path(value).expanduser().resolve()
        try:
            rel = candidate.relative_to(root).as_posix()
        except ValueError as exc:
            raise GodotMcpError("invalid_path", "Path must stay inside the project") from exc
    else:
        rel = value
    target = (root / rel).resolve()
    try:
        resolved_rel = target.relative_to(root)
    except ValueError as exc:
        raise GodotMcpError("invalid_path", f"Path escapes the project: {raw}") from exc
    return target, resolved_rel.as_posix()


def safe_project_file(
    root: Path,
    raw: str,
    *,
    suffixes: Iterable[str] | None = None,
    must_exist: bool = False,
    allow_root: bool = False,
) -> tuple[Path, str]:
    """Resolve a project-relative path and return (host_path, res:// path)."""
    target, rel = _safe_rel(root, raw)
    if not allow_root and rel in ("", "."):
        raise GodotMcpError("invalid_path", "A file path inside the project is required")
    if suffixes is not None:
        allowed = tuple(s.lower() for s in suffixes)
        if target.suffix.lower() not in allowed:
            raise GodotMcpError("invalid_path", f"Expected one of {', '.join(allowed)}; got {raw!r}")
    if must_exist and not target.exists():
        raise GodotMcpError("file_not_found", f"File not found in project: {raw}")
    res_path = "res://" if rel in ("", ".") else f"res://{rel}"
    return target, res_path


def resolve_output_path(root: Path, raw: str, config: Config) -> Path:
    """Absolute output path; relative values resolve inside the project root."""
    value = (raw or "").strip()
    if not value:
        raise GodotMcpError("invalid_path", "output_path must not be empty")
    candidate = Path(value).expanduser()
    if candidate.is_absolute():
        target = candidate.resolve()
    else:
        target = (root / candidate).resolve()
        if not target.is_relative_to(root):
            raise GodotMcpError("invalid_path", "Relative output paths must stay inside the project")
    require_visible_to_flatpak(target, config, label="output_path")
    return target


def _unquote(raw: str) -> str:
    value = raw.strip()
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        inner = value[1:-1]
        inner = inner.replace('\\"', '"').replace("\\\\", "\\")
        return inner
    return value


def parse_project_godot(text: str) -> dict[str, str]:
    """Flatten the simple section/key=value structure of project.godot."""
    values: dict[str, str] = {}
    section = ""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith((";", "#")):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1].strip()
            continue
        if "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        full = f"{section}/{key}" if section else key
        values[full] = value.strip()
    return values


def read_project_metadata(root: Path) -> dict[str, Any]:
    project_file = root / "project.godot"
    if not project_file.exists():
        raise GodotMcpError(
            "project_not_found",
            f"No project.godot in {root}",
            hint="Pass an existing Godot project directory, or create one with godot_create_project.",
        )
    text = project_file.read_text(encoding="utf-8", errors="replace")
    values = parse_project_godot(text)
    autoloads: dict[str, str] = {}
    for key, raw_value in values.items():
        if key.startswith("autoload/"):
            autoloads[key.split("/", 1)[1]] = _unquote(raw_value).lstrip("*")
    main_scene = _unquote(values.get("application/run/main_scene", ""))
    return {
        "config_version": values.get("config_version", ""),
        "name": _unquote(values.get("application/config/name", "")) or root.name,
        "main_scene": main_scene or None,
        "autoloads": autoloads,
        "features": _unquote(values.get("application/config/features", "")),
    }


def list_project_files(
    root: Path,
    subdir: str = ".",
    *,
    suffixes: Iterable[str] | None = None,
    with_imported: bool = False,
    limit: int = MAX_LIST_ENTRIES,
) -> dict[str, Any]:
    base, base_res = safe_project_file(root, subdir or ".", allow_root=True)
    if not base.exists():
        raise GodotMcpError("file_not_found", f"Directory not found in project: {subdir}")
    if not base.is_dir():
        raise GodotMcpError("invalid_path", f"Not a directory: {subdir}")
    allowed = tuple(s.lower() for s in suffixes) if suffixes else None
    entries: list[dict[str, Any]] = []
    truncated = False
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in ("node_modules",))
        for filename in sorted(filenames):
            if filename.startswith("."):
                continue
            full = Path(dirpath) / filename
            if full.is_symlink():
                continue
            if allowed is not None and full.suffix.lower() not in allowed:
                continue
            try:
                rel = full.resolve().relative_to(root).as_posix()
                size = full.stat().st_size
            except (ValueError, OSError):
                continue
            item: dict[str, Any] = {
                "path": f"res://{rel}",
                "extension": full.suffix.lower(),
                "size_bytes": size,
            }
            if with_imported:
                item["imported"] = (full.parent / (full.name + ".import")).exists()
            entries.append(item)
            if len(entries) >= limit:
                truncated = True
                break
        if truncated:
            break
    return {
        "project_path": str(root),
        "directory": base_res,
        "files": entries,
        "count": len(entries),
        "truncated": truncated,
    }


def discover_project_files_lite(root: Path, suffixes: Iterable[str]) -> list[dict[str, Any]]:
    """Quiet listing used by project info and tests."""
    return list_project_files(root, suffixes=suffixes)["files"]


def parse_export_presets(root: Path) -> list[dict[str, Any]]:
    preset_file = root / "export_presets.cfg"
    if not preset_file.exists():
        return []
    sections: dict[str, dict[str, str]] = {}
    current = ""
    for line in preset_file.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith((";", "#")):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            current = stripped[1:-1].strip()
            sections.setdefault(current, {})
            continue
        if "=" in stripped and current:
            key, value = stripped.split("=", 1)
            sections[current][key.strip()] = value.strip()
    presets: list[dict[str, Any]] = []
    for section, values in sections.items():
        match = re.fullmatch(r"preset\.(\d+)", section)
        if not match:
            continue
        presets.append(
            {
                "index": int(match.group(1)),
                "name": _unquote(values.get("name", "")),
                "platform": _unquote(values.get("platform", "")),
                "runnable": values.get("runnable", "false").lower() == "true",
                "export_path": _unquote(values.get("export_path", "")) or None,
                "export_filter": _unquote(values.get("export_filter", "")),
            }
        )
    presets.sort(key=lambda item: item["index"])
    return presets


def truncate_output(text: str, limit: int = 20000) -> str:
    if len(text) <= limit:
        return text
    return f"...[truncated {len(text) - limit} chars]...\n" + text[-limit:]
