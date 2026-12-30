"""Host-side project operations: info, files, run, render, import, export."""

from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import signal
import struct
import subprocess
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .backends import BackendManager, ResolvedBackend, stage_runtime
from .errors import GodotMcpError
from .files import atomic_write_text
from .projects import (
    list_project_files,
    parse_export_presets,
    read_project_metadata,
    resolve_output_path,
    safe_project_file,
    truncate_output,
)

MAX_SCRIPT_BYTES = 5 * 1024 * 1024


@dataclass
class ProcessResult:
    exit_code: int
    output: str
    timed_out: bool


def run_process(cmd: list[str], env: dict[str, str], timeout: float, *, cwd: Path | None = None) -> ProcessResult:
    """Run a Godot subprocess in its own process group and capture combined output."""
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            cwd=str(cwd) if cwd else None,
            start_new_session=True,
        )
    except FileNotFoundError as exc:
        raise GodotMcpError(
            "app_not_found",
            f"Executable not found: {cmd[0]}",
            hint="Install Flatpak and Godot, or set GODOT_MCP_GODOT_CMD.",
        ) from exc
    except OSError as exc:
        raise GodotMcpError("app_launch_failed", f"Could not launch {cmd[0]}: {exc}") from exc
    timed_out = False
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            proc.terminate()
        try:
            out, _ = proc.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                proc.kill()
            out, _ = proc.communicate()
    return ProcessResult(proc.returncode if proc.returncode is not None else -1, truncate_output(out or ""), timed_out)


def _bounded_seconds(value: float, name: str, minimum: float, maximum: float) -> float:
    try:
        seconds = float(value)
    except (TypeError, ValueError) as exc:
        raise GodotMcpError("invalid_params", f"{name} must be a number of seconds") from exc
    if not (minimum <= seconds <= maximum):
        raise GodotMcpError("invalid_params", f"{name} must be between {minimum:g} and {maximum:g} seconds")
    return seconds


def _save_before_change(resolved: ResolvedBackend) -> list[str]:
    """Save open scene(s) before run/render/export so files match what the user sees."""
    try:
        result = resolved.request("scene.save", {"all": True})
    except GodotMcpError as exc:
        if exc.code in ("no_scene", "scene_unsaved"):
            return []
        raise
    saved = result.get("saved")
    if isinstance(saved, list):
        return [str(item) for item in saved if item]
    if isinstance(saved, str) and saved:
        return [saved]
    return []


BACKUP_EXCLUDED_DIRS = {".godot", ".git", "__pycache__", "node_modules"}


def _safe_label(label: str | None) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", (label or "").strip()).strip("-._")
    return cleaned[:48]


def create_project_backup(project_root: Path, backup_root: Path, label: str | None = None) -> dict[str, Any]:
    """Zip project files (excluding caches/VCS) into backup_root and return details."""
    backup_root.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(backup_root, 0o700)
    except OSError:
        pass
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    safe = _safe_label(label)
    base = f"{project_root.name}-{stamp}" + (f"-{safe}" if safe else "")
    target = backup_root / f"{base}.zip"
    counter = 1
    while target.exists():
        counter += 1
        target = backup_root / f"{base}-{counter}.zip"
    partial = target.with_suffix(".zip.part")
    files = 0
    source_bytes = 0
    try:
        with zipfile.ZipFile(partial, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            for dirpath, dirnames, filenames in os.walk(project_root, followlinks=False):
                dirnames[:] = sorted(d for d in dirnames if d not in BACKUP_EXCLUDED_DIRS)
                for filename in sorted(filenames):
                    full = Path(dirpath) / filename
                    if full.is_symlink() or not full.is_file():
                        continue
                    relative = full.relative_to(project_root)
                    archive.write(full, relative.as_posix())
                    files += 1
                    source_bytes += full.stat().st_size
        os.replace(partial, target)
        os.chmod(target, 0o600)
    finally:
        partial.unlink(missing_ok=True)
    return {
        "path": str(target),
        "file_size_bytes": target.stat().st_size,
        "source_size_bytes": source_bytes,
        "file_count": files,
        "project_path": str(project_root),
        "label": safe or None,
        "excluded_dirs": sorted(BACKUP_EXCLUDED_DIRS),
    }


def backup_project(manager: BackendManager, label: str | None, backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    result = create_project_backup(resolved.project, manager.config.backups_dir / "projects", label)
    result["backend"] = resolved.mode
    return result


def create_project(manager: BackendManager, path: str, name: str | None, backend: str) -> dict[str, Any]:
    resolved = manager.create_project(path, name, backend)
    state = resolved.request("state")
    state["backend"] = resolved.mode
    state["project_path"] = str(resolved.project)
    state["created"] = True
    return state


def open_project(manager: BackendManager, path: str, backend: str) -> dict[str, Any]:
    resolved = manager.open_project(path, backend)
    state = manager.get_state(backend)
    state["opened"] = True
    state["project_path"] = str(resolved.project)
    return state


def get_state(manager: BackendManager, backend: str) -> dict[str, Any]:
    return manager.get_state(backend)


def project_info(manager: BackendManager, backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    root = resolved.project
    meta = read_project_metadata(root)
    scenes = list_project_files(root, suffixes=(".tscn", ".scn"))
    scripts = list_project_files(root, suffixes=(".gd",))
    state = resolved.request("state")
    return {
        "backend": resolved.mode,
        "project_path": str(root),
        "name": meta["name"],
        "config_version": meta["config_version"],
        "features": meta["features"],
        "main_scene": meta["main_scene"],
        "autoloads": meta["autoloads"],
        "scene_count": scenes["count"],
        "script_count": scripts["count"],
        "current_scene": state.get("current_scene") or None,
        "open_scenes": state.get("open_scenes", []),
        "godot_version": state.get("godot_version", ""),
    }


def list_scenes(manager: BackendManager, backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    result = list_project_files(resolved.project, suffixes=(".tscn", ".scn"))
    result["backend"] = resolved.mode
    return result


def list_scripts(manager: BackendManager, backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    result = list_project_files(resolved.project, suffixes=(".gd",))
    result["backend"] = resolved.mode
    return result


def list_assets(manager: BackendManager, subdir: str, backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    result = list_project_files(resolved.project, subdir, with_imported=True)
    result["backend"] = resolved.mode
    return result


def read_script(manager: BackendManager, path: str, backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    target, res_path = safe_project_file(resolved.project, path, suffixes=(".gd",), must_exist=True)
    if target.stat().st_size > MAX_SCRIPT_BYTES:
        raise GodotMcpError("file_too_large", f"Script is larger than {MAX_SCRIPT_BYTES} bytes: {res_path}")
    try:
        content = target.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise GodotMcpError("invalid_encoding", f"Script is not valid UTF-8: {res_path}") from exc
    return {
        "backend": resolved.mode,
        "path": res_path,
        "content": content,
        "lines": len(content.splitlines()),
        "bytes": target.stat().st_size,
    }


def write_script(manager: BackendManager, path: str, content: str, backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    target, res_path = safe_project_file(resolved.project, path, suffixes=(".gd",))
    if target.exists() and target.is_dir():
        raise GodotMcpError("invalid_path", f"Path is a directory: {res_path}")
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(target, content, mode=0o644)
    refreshed = False
    warning: str | None = None
    try:
        result = resolved.request("script.refresh", {"path": res_path})
        refreshed = bool(result.get("refreshed", False))
    except GodotMcpError as exc:
        warning = f"{exc.code}: {exc.message}"
    return {
        "backend": resolved.mode,
        "path": res_path,
        "bytes_written": len(content.encode("utf-8")),
        "lines": len(content.splitlines()),
        "refreshed": refreshed,
        "refresh_warning": warning,
    }


def import_assets(manager: BackendManager, backend: str, timeout_seconds: float = 300) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    timeout = _bounded_seconds(timeout_seconds, "timeout_seconds", 1, 3600)
    if resolved.mode == "live":
        result = resolved.request("asset.scan")
        return {"backend": "live", "project_path": str(resolved.project), "scan_started": bool(result.get("scan_started", False))}
    args = ["--headless", "--path", str(resolved.project), "--import"]
    cmd, env = manager.config.build_command(args, extra_env=manager.config.bridge_extra_env())
    proc = run_process(cmd, env, timeout, cwd=resolved.project)
    if proc.timed_out:
        raise GodotMcpError("import_timed_out", f"Asset import timed out after {timeout:g}s", details={"output": proc.output})
    if proc.exit_code != 0:
        raise GodotMcpError(
            "import_failed",
            f"Asset import failed with exit code {proc.exit_code}",
            details={"output": proc.output},
        )
    return {
        "backend": "headless",
        "project_path": str(resolved.project),
        "exit_code": proc.exit_code,
        "output": proc.output,
        "scan_started": True,
    }


def run_project(
    manager: BackendManager,
    *,
    scene: str | None,
    timeout_seconds: float,
    display: str,
    backend: str,
) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    root = resolved.project
    timeout = _bounded_seconds(timeout_seconds, "timeout_seconds", 1, 600)
    if display not in ("headless", "windowed"):
        raise GodotMcpError("invalid_params", "display must be 'headless' or 'windowed'")
    saved = _save_before_change(resolved)
    scene_host: str | None = None
    scene_res: str | None = None
    if scene:
        target, scene_res = safe_project_file(root, scene, suffixes=(".tscn", ".scn"), must_exist=True)
        scene_host = str(target)
    else:
        scene_res = read_project_metadata(root).get("main_scene")
    args: list[str] = []
    if display == "headless":
        args.append("--headless")
    args += ["--path", str(root)]
    if scene_host:
        args.append(scene_host)
    cmd, env = manager.config.build_command(args, extra_env=manager.config.bridge_extra_env())
    proc = run_process(cmd, env, timeout, cwd=root)
    return {
        "backend": resolved.mode,
        "project_path": str(root),
        "scene": scene_res,
        "display": display,
        "exit_code": proc.exit_code,
        "timed_out": proc.timed_out,
        "output": proc.output,
        "saved_before_run": saved,
    }


def _png_dimensions(path: Path) -> tuple[int, int] | None:
    try:
        with open(path, "rb") as handle:
            header = handle.read(24)
    except OSError:
        return None
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", header[16:24])
    return int(width), int(height)


def _stop_process_group(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.terminate()
        except OSError:
            pass
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.kill()
            except OSError:
                pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass


def _free_x_display() -> int:
    for number in range(90, 200):
        if not Path(f"/tmp/.X{number}-lock").exists() and not Path(f"/tmp/.X11-unix/X{number}").exists():
            return number
    raise GodotMcpError("virtual_display_unavailable", "No free X display number between :90 and :199 for Xvfb.")


def _start_xvfb(width: int, height: int) -> tuple[subprocess.Popen, int]:
    xvfb = shutil.which("Xvfb")
    if not xvfb:
        raise GodotMcpError("virtual_display_unavailable", "Xvfb was not found on PATH.")
    number = _free_x_display()
    try:
        proc = subprocess.Popen(
            [xvfb, f":{number}", "-screen", "0", f"{width}x{height}x24", "-nolisten", "tcp", "-noreset"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        raise GodotMcpError("virtual_display_unavailable", f"Could not start Xvfb: {exc}") from exc
    socket_path = Path(f"/tmp/.X11-unix/X{number}")
    deadline = time.monotonic() + 6.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise GodotMcpError("virtual_display_unavailable", f"Xvfb exited during startup (exit code {proc.returncode}).")
        if socket_path.exists():
            return proc, number
        time.sleep(0.05)
    _stop_process_group(proc)
    raise GodotMcpError("virtual_display_unavailable", "Xvfb did not create its X socket within 6 seconds.")


def _resolve_render_display(display: str) -> str:
    """Pick windowed, gamescope-headless ('virtual'), or Xvfb ('xvfb') rendering."""
    value = (display or "auto").strip().lower()
    if value not in ("auto", "window", "virtual"):
        raise GodotMcpError("invalid_params", "display must be 'auto', 'window', or 'virtual'")
    if value == "window":
        return "window"
    gamescope = shutil.which("gamescope")
    xvfb = shutil.which("Xvfb")
    if value == "virtual":
        if gamescope:
            return "virtual"
        if xvfb:
            return "xvfb"
        raise GodotMcpError(
            "virtual_display_unavailable",
            "display='virtual' needs gamescope or Xvfb on the host, but neither was found on PATH.",
            hint="Install gamescope or Xvfb (for example `sudo apt install gamescope xvfb`) or use display='window' on a desktop session.",
        )
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        return "window"
    if gamescope:
        return "virtual"
    if xvfb:
        return "xvfb"
    raise GodotMcpError(
        "no_display_available",
        "Rendering needs a display, and neither gamescope nor Xvfb is installed for virtual headless rendering.",
        hint="Run on a desktop session, install gamescope or Xvfb for headless rendering, or use pack_only exports.",
    )


def render_scene(
    manager: BackendManager,
    *,
    output_path: str,
    scene: str | None,
    width: int,
    height: int,
    frames: int,
    timeout_seconds: float,
    backend: str,
    display: str = "auto",
) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    root = resolved.project
    timeout = _bounded_seconds(timeout_seconds, "timeout_seconds", 1, 600)
    display_used = _resolve_render_display(display)
    if not (64 <= width <= 4096) or not (64 <= height <= 4096):
        raise GodotMcpError("invalid_params", "width and height must be between 64 and 4096")
    if not (1 <= frames <= 30):
        raise GodotMcpError("invalid_params", "frames must be between 1 and 30")
    saved = _save_before_change(resolved)
    state = resolved.request("state")
    if scene:
        scene_host_path, scene_res = safe_project_file(root, scene, suffixes=(".tscn", ".scn"), must_exist=True)
        scene_host = str(scene_host_path)
    else:
        current = state.get("current_scene") or ""
        main_scene = read_project_metadata(root).get("main_scene") or ""
        chosen = current or main_scene
        if not chosen:
            raise GodotMcpError(
                "no_scene",
                "No scene is open and the project has no main scene.",
                hint="Pass scene='res://path/to/scene.tscn' or call godot_open_scene first.",
            )
        scene_host_path, scene_res = safe_project_file(root, chosen, suffixes=(".tscn", ".scn"), must_exist=True)
        scene_host = str(scene_host_path)
    output = resolve_output_path(root, output_path, manager.config)
    if output.exists() and output.is_dir():
        raise GodotMcpError("invalid_path", f"output_path is a directory: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        output.unlink()
    except FileNotFoundError:
        pass
    runtime = stage_runtime(manager.config)
    args = [
        "--path",
        str(root),
        "--resolution",
        f"{width}x{height}",
        "--script",
        str(runtime / "capture_main.gd"),
        "--",
        scene_host,
        str(output),
        str(frames),
    ]
    cmd, env = manager.config.build_command(args, extra_env=manager.config.bridge_extra_env())
    xvfb_proc: subprocess.Popen | None = None
    try:
        if display_used == "virtual":
            gamescope = shutil.which("gamescope") or "gamescope"
            env = dict(env)
            # Run gamescope headless with its own Xwayland; do not let it pick up a host display.
            env.pop("DISPLAY", None)
            env.pop("WAYLAND_DISPLAY", None)
            cmd = [
                gamescope,
                "--backend",
                "headless",
                "--xwayland-count",
                "1",
                "-W",
                str(width),
                "-H",
                str(height),
                "--",
                *cmd,
            ]
        elif display_used == "xvfb":
            xvfb_proc, xvfb_number = _start_xvfb(width, height)
            env = dict(env)
            env.pop("WAYLAND_DISPLAY", None)
            env["DISPLAY"] = f":{xvfb_number}"
            # Flatpak only exposes the host X socket that matches DISPLAY when flatpak run starts;
            # put the private Xvfb display both in the host env and inside the sandbox.
            if manager.config.uses_flatpak() and not manager.config.cmd_override:
                cmd = ["flatpak", "run", f"--env=DISPLAY=:{xvfb_number}", *cmd[2:]]
        proc = run_process(cmd, env, timeout, cwd=root)
    finally:
        if xvfb_proc is not None:
            _stop_process_group(xvfb_proc)
    dimensions = _png_dimensions(output) if output.exists() else None
    if proc.timed_out or proc.exit_code != 0 or dimensions is None:
        try:
            output.unlink()
        except OSError:
            pass
        reason = "timed out" if proc.timed_out else f"failed with exit code {proc.exit_code}"
        if display_used == "virtual":
            mode_hint = "virtual display (gamescope headless)"
        elif display_used == "xvfb":
            mode_hint = "virtual display (Xvfb)"
        else:
            mode_hint = "a windowed display"
        raise GodotMcpError(
            "render_failed",
            f"Godot render {reason} using {mode_hint}.",
            details={"output": proc.output, "scene": scene_res, "timed_out": proc.timed_out, "display": display_used},
        )
    return {
        "backend": resolved.mode,
        "project_path": str(root),
        "scene": scene_res,
        "output_path": str(output),
        "width": dimensions[0],
        "height": dimensions[1],
        "requested_width": width,
        "requested_height": height,
        "frames": frames,
        "display": display_used,
        "display_requested": display,
        "exit_code": proc.exit_code,
        "output": proc.output,
        "saved_before_render": saved,
    }


def list_export_presets(manager: BackendManager, backend: str) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    presets = parse_export_presets(resolved.project)
    return {"backend": resolved.mode, "project_path": str(resolved.project), "presets": presets, "count": len(presets)}


def export_project(
    manager: BackendManager,
    *,
    preset_name: str | None,
    output_path: str | None,
    debug: bool,
    pack_only: bool = False,
    timeout_seconds: float,
    backend: str,
) -> dict[str, Any]:
    resolved = manager.resolve(backend)
    root = resolved.project
    timeout = _bounded_seconds(timeout_seconds, "timeout_seconds", 1, 3600)
    if debug and pack_only:
        raise GodotMcpError("invalid_params", "debug and pack_only cannot both be true")
    presets = parse_export_presets(root)
    if not presets:
        raise GodotMcpError(
            "no_export_presets",
            "No export presets are configured in export_presets.cfg.",
            hint="Add an export preset in Godot (Project > Export) and save the project first.",
        )
    if preset_name:
        matches = [preset for preset in presets if preset["name"] == preset_name]
        if not matches:
            raise GodotMcpError(
                "preset_not_found",
                f"No export preset named {preset_name!r}.",
                details={"available_presets": [preset["name"] for preset in presets]},
            )
        preset = matches[0]
    elif len(presets) == 1:
        preset = presets[0]
    else:
        raise GodotMcpError(
            "preset_name_required",
            "Multiple export presets exist; pass preset_name.",
            details={"available_presets": [preset["name"] for preset in presets]},
        )
    saved = _save_before_change(resolved)
    if pack_only:
        if output_path:
            output = resolve_output_path(root, output_path, manager.config)
            if output.suffix == "":
                output = output.with_suffix(".pck")
            elif output.suffix.lower() != ".pck":
                raise GodotMcpError("invalid_path", f"pack_only output must end with .pck, got: {output_path}")
        elif preset.get("export_path"):
            preset_output = Path(str(preset["export_path"]))
            if preset_output.suffix.lower() != ".pck":
                preset_output = preset_output.with_suffix(".pck")
            output = resolve_output_path(root, str(preset_output), manager.config)
        else:
            output = resolve_output_path(root, "build/game.pck", manager.config)
    elif output_path:
        output = resolve_output_path(root, output_path, manager.config)
    elif preset.get("export_path"):
        output = resolve_output_path(root, str(preset["export_path"]), manager.config)
    else:
        raise GodotMcpError("output_path_required", "The preset has no export_path; pass output_path.")
    if output.exists() and output.is_dir():
        raise GodotMcpError("invalid_path", f"Export output is a directory: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        output.unlink()
    except FileNotFoundError:
        pass
    flag = "--export-pack" if pack_only else ("--export-debug" if debug else "--export-release")
    args = ["--headless", "--path", str(root), flag, preset["name"], str(output)]
    cmd, env = manager.config.build_command(args, extra_env=manager.config.bridge_extra_env())
    proc = run_process(cmd, env, timeout, cwd=root)
    if proc.timed_out or proc.exit_code != 0 or not output.exists() or output.stat().st_size == 0:
        if proc.timed_out:
            reason = f"timed out after {timeout:g}s"
        elif proc.exit_code != 0:
            reason = f"exited with code {proc.exit_code}"
        elif pack_only:
            reason = "finished without producing the .pck file"
        else:
            reason = "finished without producing the output file (are export templates installed?)"
        hint = None
        if not pack_only:
            hint = (
                "Install matching Godot export templates (Editor > Manage Export Templates) if the log says "
                "they are missing, or use pack_only=true to export a .pck without templates."
            )
        raise GodotMcpError(
            "export_failed",
            f"Godot export of preset {preset['name']!r} {reason}.",
            hint=hint,
            details={"output": proc.output, "preset": preset["name"], "timed_out": proc.timed_out, "pack_only": pack_only},
        )
    return {
        "backend": resolved.mode,
        "project_path": str(root),
        "preset": preset["name"],
        "platform": preset["platform"],
        "debug": debug,
        "pack_only": pack_only,
        "output_path": str(output),
        "size_bytes": output.stat().st_size,
        "exit_code": proc.exit_code,
        "output": proc.output,
        "saved_before_export": saved,
    }
