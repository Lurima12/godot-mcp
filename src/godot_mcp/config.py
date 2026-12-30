"""Environment-driven configuration for godot-mcp."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from .errors import GodotMcpError

SERVICE_NAME = "godot-mcp"
DEFAULT_FLATPAK_APP = "org.godotengine.Godot"
DEFAULT_TIMEOUT = 30.0
BACKENDS = ("auto", "live", "headless")
RUNTIMES = ("auto", "flatpak", "native")
NATIVE_GODOT_NAMES = ("godot", "godot4", "godot-4", "godot4.8")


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


def flatpak_app_installed(app: str) -> bool:
    flatpak = shutil.which("flatpak")
    if not flatpak:
        return False
    try:
        proc = subprocess.run(
            [flatpak, "info", app],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def find_native_godot() -> str | None:
    for name in NATIVE_GODOT_NAMES:
        found = shutil.which(name)
        if found:
            return found
    return None


@dataclass(frozen=True)
class RuntimeChoice:
    kind: str  # "flatpak" | "native" | "custom"
    prefix: tuple[str, ...]
    label: str


@dataclass(frozen=True)
class Config:
    backend: str = "auto"
    runtime: str = "auto"
    project: str | None = None
    live_project: str | None = None
    flatpak_app: str = DEFAULT_FLATPAK_APP
    cmd_override: str | None = None
    timeout: float = DEFAULT_TIMEOUT
    config_dir: Path = field(default_factory=lambda: Path("~/.config/godot-mcp").expanduser())
    templates_dir: Path | None = None

    @classmethod
    def from_env(cls) -> Config:
        backend = os.environ.get("GODOT_MCP_BACKEND", "auto").strip().lower() or "auto"
        if backend not in BACKENDS:
            raise GodotMcpError(
                "invalid_config",
                f"GODOT_MCP_BACKEND must be one of {', '.join(BACKENDS)}; got {backend!r}",
            )
        runtime = os.environ.get("GODOT_MCP_RUNTIME", "auto").strip().lower() or "auto"
        if runtime not in RUNTIMES:
            raise GodotMcpError(
                "invalid_config",
                f"GODOT_MCP_RUNTIME must be one of {', '.join(RUNTIMES)}; got {runtime!r}",
            )
        raw_dir = os.environ.get("GODOT_MCP_CONFIG_DIR", "").strip()
        config_dir = Path(raw_dir).expanduser() if raw_dir else Path("~/.config/godot-mcp").expanduser()
        raw_templates = os.environ.get("GODOT_MCP_TEMPLATES_DIR", "").strip()
        return cls(
            backend=backend,
            runtime=runtime,
            project=os.environ.get("GODOT_MCP_PROJECT", "").strip() or None,
            live_project=os.environ.get("GODOT_MCP_LIVE_PROJECT", "").strip() or None,
            flatpak_app=os.environ.get("GODOT_MCP_FLATPAK_APP", DEFAULT_FLATPAK_APP).strip() or DEFAULT_FLATPAK_APP,
            cmd_override=os.environ.get("GODOT_MCP_GODOT_CMD", "").strip() or None,
            timeout=_env_float("GODOT_MCP_TIMEOUT", DEFAULT_TIMEOUT),
            config_dir=config_dir,
            templates_dir=Path(raw_templates).expanduser() if raw_templates else None,
        )

    # --- runtime selection -------------------------------------------------------------
    @cached_property
    def runtime_choice(self) -> RuntimeChoice:
        """Resolve custom command -> flatpak -> native according to `runtime`."""
        if self.cmd_override:
            return RuntimeChoice("custom", tuple(shlex.split(self.cmd_override)), f"custom command ({self.cmd_override})")
        if self.runtime in ("auto", "flatpak") and flatpak_app_installed(self.flatpak_app):
            return RuntimeChoice("flatpak", ("flatpak", "run", "--command=godot", self.flatpak_app), f"Flatpak ({self.flatpak_app})")
        if self.runtime == "flatpak":
            raise GodotMcpError(
                "app_not_found",
                f"Flatpak app {self.flatpak_app} is not installed.",
                hint=(
                    "Install it with `flatpak install flathub org.godotengine.Godot`, "
                    "or use GODOT_MCP_RUNTIME=native / set GODOT_MCP_GODOT_CMD."
                ),
            )
        native = find_native_godot()
        if native:
            return RuntimeChoice("native", (native,), f"native ({native})")
        raise GodotMcpError(
            "app_not_found",
            "Godot was not found (no Flatpak app and no native binary on PATH).",
            hint=("Install Flatpak Godot, put a native `godot`/`godot4` binary on PATH, or set GODOT_MCP_GODOT_CMD to its full path."),
        )

    def uses_flatpak(self) -> bool:
        """True when commands run through the Flatpak sandbox (affects path rules and template dirs)."""
        if self.cmd_override:
            return False
        if self.runtime == "flatpak":
            return True
        if self.runtime == "native":
            return False
        return flatpak_app_installed(self.flatpak_app)

    def runtime_label(self) -> str:
        try:
            return self.runtime_choice.label
        except GodotMcpError:
            return "not found"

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

    @property
    def template_cache_dir(self) -> Path:
        return Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")).expanduser() / "godot-mcp" / "templates"

    def templates_root(self) -> Path:
        """Directory containing one subfolder per Godot version for export templates."""
        if self.templates_dir is not None:
            return self.templates_dir
        if self.uses_flatpak():
            return Path.home() / ".var" / "app" / self.flatpak_app / "data" / "godot" / "export_templates"
        xdg_data = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")).expanduser()
        return xdg_data / "godot" / "export_templates"

    # --- processes ---------------------------------------------------------------------
    def build_command(self, args: list[str], *, extra_env: dict[str, str] | None = None) -> tuple[list[str], dict[str, str]]:
        """Return (argv, env) for launching Godot with `args` on the selected runtime."""
        choice = self.runtime_choice
        env = dict(os.environ)
        env.update(extra_env or {})
        if choice.kind == "flatpak":
            cmd = ["flatpak", "run"]
            for key, value in (extra_env or {}).items():
                cmd.append(f"--env={key}={value}")
            cmd += ["--command=godot", self.flatpak_app, *args]
            return cmd, env
        return list(choice.prefix) + list(args), env

    def bridge_extra_env(self) -> dict[str, str]:
        """Environment the bridges need to find the same config directory."""
        return {"GODOT_MCP_CONFIG_DIR": str(self.config_dir)}
