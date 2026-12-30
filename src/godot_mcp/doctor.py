"""Environment diagnostics for `godot-mcp doctor`."""

from __future__ import annotations

import stat
from pathlib import Path
from typing import Any

from .backends import RUNTIME_FILES
from .bridge import probe_live_instances, read_live_infos
from .config import Config
from .errors import GodotMcpError
from .files import read_json
from .operations import run_process
from .templates import template_version_folder


def _mode_octal(path: Path) -> str | None:
    try:
        return oct(stat.S_IMODE(path.stat().st_mode))
    except OSError:
        return None


def _secure(path: Path) -> bool:
    try:
        return (path.stat().st_mode & 0o077) == 0
    except OSError:
        return False


def _app_version(config: Config) -> tuple[str | None, str | None]:
    try:
        cmd, env = config.build_command(["--version"], extra_env=config.bridge_extra_env())
        result = run_process(cmd, env, 20)
    except GodotMcpError as exc:
        return None, f"{exc.code}: {exc.message}"
    if result.timed_out:
        return None, "version check timed out"
    if result.exit_code != 0:
        return None, f"exit code {result.exit_code}: {result.output.strip()[:400]}"
    lines = [line.strip() for line in result.output.splitlines() if line.strip()]
    return (lines[0] if lines else None), None


def run_doctor(config: Config) -> dict[str, Any]:
    version, version_error = _app_version(config)
    try:
        choice = config.runtime_choice
        runtime_kind, runtime_label = choice.kind, choice.label
    except GodotMcpError:
        runtime_kind, runtime_label = "not_found", "not found"
    checks: list[dict[str, Any]] = []
    checks.append(
        {
            "name": "godot_responds",
            "status": "pass" if version else "fail",
            "detail": f"{version} via {runtime_label}" if version else (version_error or "no output"),
        }
    )

    templates_info: dict[str, Any] = {"version_folder": None, "destination": None, "installed": False, "files": []}
    if version:
        try:
            folder = template_version_folder(version)
            destination = config.templates_root() / folder
            files = []
            if destination.is_dir():
                files = sorted(
                    p.name for p in destination.iterdir() if p.is_file() and not p.name.startswith(".") and p.name != "version.txt"
                )
            version_file = destination / "version.txt"
            valid_version = version_file.exists() and version_file.read_text(encoding="utf-8", errors="replace").strip() == folder
            templates_info = {
                "version_folder": folder,
                "destination": str(destination),
                "installed": bool(valid_version and files),
                "files": files,
            }
        except GodotMcpError as exc:
            templates_info["error"] = exc.message
    if templates_info["installed"]:
        templates_detail = (
            f"{len(templates_info['files'])} template files for {templates_info['version_folder']} at {templates_info['destination']}"
        )
    else:
        templates_detail = (
            "not installed (optional; run `godot-mcp install-templates --platform linux`). "
            f"Detected version folder: {templates_info.get('version_folder')}"
        )
    checks.append(
        {
            "name": "export_templates",
            "status": "pass" if templates_info["installed"] else "info",
            "detail": templates_detail,
        }
    )

    live_token_present = config.live_token_path.exists()
    live_token_secure = _secure(config.live_token_path) if live_token_present else None
    if live_token_present:
        checks.append(
            {
                "name": "live_token_permissions",
                "status": "pass" if live_token_secure else "fail",
                "detail": "0600" if live_token_secure else f"mode {_mode_octal(config.live_token_path)}; run install-bridge to repair",
            }
        )

    infos = read_live_infos(config)
    probes = probe_live_instances(config)
    live_ports = {probe.info.port for probe in probes}
    live_instances = [{"port": info.port, "project_path": info.project_path, "reachable": info.port in live_ports} for info in infos]
    info = infos[0] if infos else None
    if not infos:
        live_status = "not running (no live discovery files)"
        live_ok = True
    elif probes:
        if len(probes) == 1:
            live_status = f"reachable on 127.0.0.1:{probes[0].info.port} (project: {probes[0].info.project_path})"
        else:
            live_status = (
                f"{len(probes)} live editors reachable (ports {', '.join(str(p.info.port) for p in probes)}); "
                "set GODOT_MCP_LIVE_PROJECT to choose one"
            )
        live_ok = True
    else:
        live_status = "stale live discovery; bridge is not answering (will fall back to headless)"
        live_ok = False
    checks.append({"name": "live_bridge", "status": "pass" if live_ok else "warn", "detail": live_status})

    http_token_present = config.http_token_path.exists()
    if http_token_present:
        checks.append(
            {
                "name": "http_token_permissions",
                "status": "pass" if _secure(config.http_token_path) else "fail",
                "detail": "0600" if _secure(config.http_token_path) else f"mode {_mode_octal(config.http_token_path)}",
            }
        )

    runtime_present = [name for name in RUNTIME_FILES if (config.runtime_dir / name).exists()]
    runtime_ok = len(runtime_present) == len(RUNTIME_FILES)
    checks.append(
        {
            "name": "runtime_scripts",
            "status": "pass" if runtime_ok else "info",
            "detail": f"{len(runtime_present)}/{len(RUNTIME_FILES)} present (populated on first use or install-bridge)",
        }
    )

    headless_files: list[dict[str, Any]] = []
    for ready_path in sorted(config.config_dir.glob("headless*.ready")):
        ready = read_json(ready_path)
        if ready and ready.get("service") == "godot-mcp":
            headless_files.append(
                {
                    "file": ready_path.name,
                    "port": ready.get("port"),
                    "project_path": ready.get("project_path"),
                    "project_name": ready.get("project_name"),
                    "note": "A ready file exists; it may belong to another MCP server process or be stale.",
                }
            )

    return {
        "ok": not any(check["status"] == "fail" for check in checks),
        "service": "godot-mcp",
        "config_dir": str(config.config_dir),
        "backend_setting": config.backend,
        "runtime_setting": config.runtime,
        "runtime": {"kind": runtime_kind, "label": runtime_label, "uses_flatpak": config.uses_flatpak()},
        "config_project": config.project,
        "flatpak_app": config.flatpak_app,
        "custom_command": bool(config.cmd_override),
        "export_templates": templates_info,
        "godot_version": version,
        "godot_error": version_error,
        "live": {
            "reachable": bool(probes),
            "discovery_present": bool(infos),
            "project_path": info.project_path if info else None,
            "port": info.port if info else None,
            "instances": live_instances,
            "token_present": live_token_present,
            "token_secure": live_token_secure,
        },
        "headless": {"ready_files": headless_files},
        "http": {
            "token_file": str(config.http_token_path),
            "token_present": http_token_present,
            "token_secure": _secure(config.http_token_path) if http_token_present else None,
        },
        "checks": checks,
    }
