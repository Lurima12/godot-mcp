"""Backend selection and the managed headless Godot session."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

from .bridge import BridgeClient, LiveProbe, normalize_backend, probe_live_instances, select_live
from .config import SERVICE_NAME, Config
from .errors import GodotMcpError
from .files import (
    atomic_write_text,
    ensure_dir,
    generate_token,
    read_json,
)
from .projects import project_root, read_project_metadata, require_visible_to_flatpak, truncate_output

RUNTIME_FILES = ("headless_main.gd", "bridge_actions.gd", "bridge_server.gd", "capture_main.gd")
START_TIMEOUT = 20.0
LIVE_ERROR_HINT = (
    "Open the project in the Godot editor with the bridge plugin enabled "
    "(run `godot-mcp install-bridge --project <path>`, then reopen the project), or pass backend='headless'."
)


def stage_runtime(config: Config) -> Path:
    """Copy the headless scripts into the user's config dir so Flatpak Godot can read them."""
    destination = ensure_dir(config.runtime_dir, 0o700)
    package_files = resources.files("godot_mcp").joinpath("bridge")
    for name in RUNTIME_FILES:
        text = package_files.joinpath(name).read_text(encoding="utf-8")
        target = destination / name
        try:
            unchanged = target.exists() and target.read_text(encoding="utf-8") == text
        except OSError:
            unchanged = False
        if not unchanged:
            atomic_write_text(target, text, mode=0o600)
    return destination


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class HeadlessSession:
    """One managed `godot --headless --script headless_main.gd` process."""

    def __init__(self, config: Config, project: Path) -> None:
        self.config = config
        self.project = project
        self.port: int = 0
        self.client: BridgeClient | None = None
        self.proc: subprocess.Popen[bytes] | None = None
        self._log = None
        self.started_at: float | None = None
        self.start_seconds: float | None = None
        # Per-session file names let multiple MCP servers share one config dir without racing.
        self.session_id = uuid.uuid4().hex[:10]
        self.token_path = config.config_dir / f"headless-{self.session_id}.token"
        self.port_path = config.config_dir / f"headless-{self.session_id}.port"
        self.ready_path = config.config_dir / f"headless-{self.session_id}.ready"

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _log_tail(self, limit: int = 4000) -> str:
        try:
            data = self.config.headless_log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return truncate_output(data, limit)

    def _remove_runtime_files(self) -> None:
        for path in (self.ready_path, self.token_path, self.port_path):
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                pass

    def start(self) -> None:
        cfg = self.config
        ensure_dir(cfg.config_dir, 0o700)
        stage_runtime(cfg)
        token = generate_token()
        atomic_write_text(self.token_path, token + "\n", mode=0o600)
        self.port = free_port()
        atomic_write_text(self.port_path, f"{self.port}\n", mode=0o644)
        try:
            self.ready_path.unlink()
        except FileNotFoundError:
            pass
        self._log = open(cfg.headless_log_path, "wb")
        try:
            os.chmod(cfg.headless_log_path, 0o600)
        except OSError:
            pass
        args = [
            "--headless",
            "--path",
            str(self.project),
            "--script",
            str(cfg.runtime_dir / "headless_main.gd"),
        ]
        extra_env = {**cfg.bridge_extra_env(), "GODOT_MCP_HEADLESS_ID": self.session_id}
        cmd, env = cfg.build_command(args, extra_env=extra_env)
        started = time.monotonic()
        try:
            self.proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=self._log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                env=env,
            )
        except OSError as exc:
            self._close_log()
            self._remove_runtime_files()
            raise GodotMcpError(
                "app_launch_failed",
                f"Could not launch Godot: {exc}",
                hint="Check that Flatpak and org.godotengine.Godot are installed, or set GODOT_MCP_GODOT_CMD.",
            ) from exc
        deadline = time.monotonic() + START_TIMEOUT
        ready: dict[str, Any] | None = None
        try:
            while time.monotonic() < deadline:
                if self.proc.poll() is not None:
                    raise GodotMcpError(
                        "headless_start_failed",
                        f"Headless Godot exited during startup (exit code {self.proc.returncode})",
                        details={"output": self._log_tail()},
                    )
                if self.ready_path.exists():
                    data = read_json(self.ready_path)
                    if data and data.get("service") == SERVICE_NAME and data.get("mode") == "headless":
                        ready = data
                        break
                time.sleep(0.05)
            if ready is None:
                raise GodotMcpError(
                    "headless_start_failed",
                    f"Headless Godot did not become ready within {START_TIMEOUT:g}s",
                    details={"output": self._log_tail()},
                )
            port = int(ready.get("port", 0))
            if port <= 0:
                raise GodotMcpError("headless_start_failed", "Headless Godot reported an invalid port")
            self.client = BridgeClient(port, token, timeout=cfg.timeout)
            ping = self.client.request("ping", timeout=5.0)
            if ping.get("service") != SERVICE_NAME or ping.get("mode") != "headless":
                raise GodotMcpError("headless_start_failed", "Headless bridge answered with unexpected identity")
            self.started_at = started
            self.start_seconds = round(time.monotonic() - started, 3)
        except GodotMcpError:
            self._terminate()
            raise
        except Exception as exc:  # pragma: no cover - defensive startup path
            self._terminate()
            raise GodotMcpError("headless_start_failed", f"Headless Godot failed to start: {exc}") from exc

    def _close_log(self) -> None:
        if self._log is not None:
            try:
                self._log.close()
            except OSError:
                pass
            self._log = None

    def _terminate(self) -> None:
        proc = self.proc
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError, OSError):
                try:
                    proc.terminate()
                except OSError:
                    pass
            try:
                proc.wait(timeout=3)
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
        self._close_log()
        self._remove_runtime_files()
        self.client = None

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None and self.client is not None:
            try:
                self.client.request("shutdown", timeout=2.0)
            except GodotMcpError:
                pass
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
        self._terminate()
        self.proc = None

    def request(self, action: str, params: dict[str, Any] | None = None, *, timeout: float | None = None) -> dict[str, Any]:
        if not self.alive or self.client is None:
            raise GodotMcpError(
                "headless_not_running",
                "The managed headless Godot process is not running.",
                hint="Call godot_open_project again to restart it, or check ~/.config/godot-mcp/headless.log.",
            )
        return self.client.request(action, params, timeout=timeout)


@dataclass
class ResolvedBackend:
    mode: str
    client: BridgeClient
    project: Path
    live: LiveProbe | None = None

    def request(self, action: str, params: dict[str, Any] | None = None, *, timeout: float | None = None) -> dict[str, Any]:
        return self.client.request(action, params, timeout=timeout)


class BackendManager:
    """Resolves auto/live/headless, serializes backend switching, owns headless lifetime."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self._lock = threading.RLock()
        self._headless: HeadlessSession | None = None

    def _requested(self, backend: str) -> str:
        value = normalize_backend(backend)
        if value == "auto" and self.config.backend in ("live", "headless"):
            return self.config.backend
        return value

    def _ensure_headless_locked(self, project: Path | None = None) -> ResolvedBackend:
        if project is not None:
            target = project_root(project)
            read_project_metadata(target)
            if self._headless is not None and self._headless.project == target and self._headless.alive:
                return ResolvedBackend("headless", self._headless.client, target)  # type: ignore[arg-type]
            if self._headless is not None:
                self._headless.stop()
                self._headless = None
            session = HeadlessSession(self.config, target)
            session.start()
            self._headless = session
            return ResolvedBackend("headless", session.client, target)  # type: ignore[arg-type]
        if self._headless is not None:
            if self._headless.alive:
                return ResolvedBackend("headless", self._headless.client, self._headless.project)  # type: ignore[arg-type]
            # The process died; restart it on the same project so saved files remain usable.
            target = self._headless.project
            self._headless.stop()
            self._headless = None
            session = HeadlessSession(self.config, target)
            session.start()
            self._headless = session
            return ResolvedBackend("headless", session.client, target)  # type: ignore[arg-type]
        configured = self.config.project
        if not configured:
            raise GodotMcpError(
                "project_not_open",
                "No project is open in this MCP session.",
                hint=(
                    "Call godot_open_project (or godot_create_project) first, set GODOT_MCP_PROJECT, "
                    "or open the project in the Godot editor."
                ),
            )
        return self._ensure_headless_locked(Path(configured))

    def resolve(self, backend: str = "auto") -> ResolvedBackend:
        with self._lock:
            requested = self._requested(backend)
            if requested in ("auto", "live"):
                probe = select_live(self.config)
                if probe is not None:
                    return ResolvedBackend("live", probe.client, project_root(probe.info.project_path), probe)
                if requested == "live":
                    raise GodotMcpError("live_bridge_unavailable", "No live Godot editor bridge is answering.", hint=LIVE_ERROR_HINT)
            return self._ensure_headless_locked(None)

    def _project_mismatch(self, live_project: Path, target: Path) -> GodotMcpError:
        return GodotMcpError(
            "project_mismatch",
            f"The live Godot editor has {live_project} open, not {target}.",
            hint="Open the requested project in the editor, or pass backend='headless' to use a separate headless session.",
        )

    def create_project(self, path: str, name: str | None = None, backend: str = "auto") -> ResolvedBackend:
        with self._lock:
            target = project_root(path)
            require_visible_to_flatpak(target, self.config, label="project path")
            if (target / "project.godot").exists():
                raise GodotMcpError(
                    "project_exists",
                    f"A Godot project already exists at {target}",
                    hint="Use godot_open_project instead.",
                )
            requested = self._requested(backend)
            if requested == "live":
                raise GodotMcpError(
                    "live_cannot_create",
                    "A project cannot be created through a live editor attached to another project.",
                    hint="Use backend='headless' (or 'auto' without an editor open), then open the project in Godot.",
                )
            if requested == "auto":
                probe = select_live(self.config)
                if probe is not None and project_root(probe.info.project_path) != target:
                    raise self._project_mismatch(project_root(probe.info.project_path), target)
            target.mkdir(parents=True, exist_ok=True)
            project_name = (name or target.name or "Godot Project").replace("\n", " ").strip() or "Godot Project"
            escaped = project_name.replace("\\", "\\\\").replace('"', '\\"')
            text = f'; Engine configuration file.\nconfig_version=5\n\n[application]\n\nconfig/name="{escaped}"\n'
            atomic_write_text(target / "project.godot", text, mode=0o644)
            return self._ensure_headless_locked(target)

    def open_project(self, path: str, backend: str = "auto") -> ResolvedBackend:
        with self._lock:
            target = project_root(path)
            require_visible_to_flatpak(target, self.config, label="project path")
            read_project_metadata(target)
            requested = self._requested(backend)
            if requested == "headless":
                return self._ensure_headless_locked(target)
            probes = probe_live_instances(self.config)
            for probe in probes:
                if project_root(probe.info.project_path) == target:
                    return ResolvedBackend("live", probe.client, target, probe)
            if probes:
                # At least one live editor is reachable, but none has the requested project open.
                raise self._project_mismatch(project_root(probes[0].info.project_path), target)
            if requested == "live":
                raise GodotMcpError("live_bridge_unavailable", "No live Godot editor bridge is answering.", hint=LIVE_ERROR_HINT)
            return self._ensure_headless_locked(target)

    def get_state(self, backend: str = "auto") -> dict[str, Any]:
        with self._lock:
            resolved = self.resolve(backend)
            state = resolved.request("state")
            state["backend"] = resolved.mode
            state["managed_headless"] = bool(self._headless is not None and self._headless.alive)
            state["live_available"] = resolved.mode == "live"
            if self._headless is not None and self._headless.start_seconds is not None and resolved.mode == "headless":
                state["headless_start_seconds"] = self._headless.start_seconds
            return state

    def headless_pid(self) -> int | None:
        if self._headless is not None and self._headless.alive and self._headless.proc is not None:
            return self._headless.proc.pid
        return None

    def close(self) -> None:
        with self._lock:
            if self._headless is not None:
                self._headless.stop()
                self._headless = None
