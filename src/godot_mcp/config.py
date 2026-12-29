"""Environment-driven configuration for godot-mcp."""

from __future__ import annotations

import os
import shlex
from dataclasses import dataclass
from pathlib import Path

from .errors import GodotMcpError

SERVICE_NAME = "godot-mcp"
DEFAULT_FLATPAK_APP = "org.godotengine.Godot"
DEFAULT_TIMEOUT = 30.0
BACKENDS = ("auto", "live", "headless")


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise GodotMcpError("invalid_config", f"{name} must be a number, got {raw!r}") from exc
    if value <= 0:
        raise GodotMcpError("invalid_config", f"{name} must be greater than zero")
    return value


@dataclass(frozen=True)
class Config:
    backend: str = "auto"
    project: str | None = None
    flatpak_app: str = DEFAULT_FLATPAK_APP
    cmd_override: str | None = None
    timeout: float = DEFAULT_TIMEOUT
    config_dir: Path = Path("~/.config/godot-mcp")

    @classmethod
    def from_env(cls) -> Config:
        backend = os.environ.get("GODOT_MCP_BACKEND", "auto").strip().lower() or "auto"
        if backend not in BACKENDS:
            raise GodotMcpError(
                "invalid_config",
                f"GODOT_MCP_BACKEND must be one of {', '.join(BACKENDS)}; got {backend!r}",
            )
        raw_dir = os.environ.get("GODOT_MCP_CONFIG_DIR", "").strip()
        config_dir = Path(raw_dir).expanduser() if raw_dir else Path("~/.config/godot-mcp").expanduser()
        return cls(
            backend=backend,
            project=os.environ.get("GODOT_MCP_PROJECT", "").strip() or None,
            flatpak_app=os.environ.get("GODOT_MCP_FLATPAK_APP", DEFAULT_FLATPAK_APP).strip() or DEFAULT_FLATPAK_APP,
            cmd_override=os.environ.get("GODOT_MCP_GODOT_CMD", "").strip() or None,
            timeout=_env_float("GODOT_MCP_TIMEOUT", DEFAULT_TIMEOUT),
            config_dir=config_dir,
        )

    # --- paths -------------------------------------------------------------------------
    @property
    def live_token_path(self) -> Path:
        return self.config_dir / "live.token"

    @property
    def live_info_path(self) -> Path:
        return self.config_dir / "live.json"

    @property
    def headless_token_path(self) -> Path:
        return self.config_dir / "headless.token"

    @property
    def headless_port_path(self) -> Path:
        return self.config_dir / "headless.port"

    @property
    def headless_ready_path(self) -> Path:
        return self.config_dir / "headless.ready"

    @property
    def runtime_dir(self) -> Path:
        return self.config_dir / "runtime"

    @property
    def http_token_path(self) -> Path:
        return self.config_dir / "http.token"

    @property
    def backups_dir(self) -> Path:
        return self.config_dir / "backups"

    @property
    def headless_log_path(self) -> Path:
        return self.config_dir / "headless.log"

    # --- processes ---------------------------------------------------------------------
    def build_command(self, args: list[str], *, extra_env: dict[str, str] | None = None) -> tuple[list[str], dict[str, str]]:
        """Return (argv, env) for launching the Godot binary with `args`."""
        env = dict(os.environ)
        env.update(extra_env or {})
        if self.cmd_override:
            return shlex.split(self.cmd_override) + list(args), env
        cmd = ["flatpak", "run"]
        for key, value in (extra_env or {}).items():
            cmd.append(f"--env={key}={value}")
        cmd += ["--command=godot", self.flatpak_app, *args]
        return cmd, env

    def bridge_extra_env(self) -> dict[str, str]:
        """Environment the bridges need to find the same config directory."""
        return {"GODOT_MCP_CONFIG_DIR": str(self.config_dir)}
