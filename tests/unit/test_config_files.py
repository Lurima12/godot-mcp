from __future__ import annotations

import os
import stat

import pytest

from godot_mcp import config as config_module
from godot_mcp.config import Config
from godot_mcp.errors import GodotMcpError
from godot_mcp.files import atomic_write_text, ensure_token, read_token


def test_config_defaults_and_paths(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith("GODOT_MCP_"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GODOT_MCP_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("GODOT_MCP_RUNTIME", "flatpak")
    monkeypatch.setattr(config_module, "flatpak_app_installed", lambda app: True)  # no Flatpak install needed on CI
    cfg = Config.from_env()
    assert cfg.backend == "auto"
    assert cfg.flatpak_app == "org.godotengine.Godot"
    assert cfg.live_token_path == tmp_path / "cfg" / "live.token"
    assert cfg.headless_ready_path == tmp_path / "cfg" / "headless.ready"
    assert cfg.http_token_path == tmp_path / "cfg" / "http.token"
    cmd, env = cfg.build_command(["--version"], extra_env={"GODOT_MCP_CONFIG_DIR": str(tmp_path / "cfg")})
    assert cmd[:3] == ["flatpak", "run", f"--env=GODOT_MCP_CONFIG_DIR={tmp_path / 'cfg'}"]
    assert cmd[3:6] == ["--command=godot", "org.godotengine.Godot", "--version"]
    assert env["GODOT_MCP_CONFIG_DIR"] == str(tmp_path / "cfg")


def test_config_custom_command_and_invalid_values(monkeypatch):
    for key in list(os.environ):
        if key.startswith("GODOT_MCP_"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GODOT_MCP_GODOT_CMD", "/opt/godot --quiet")
    cfg = Config.from_env()
    cmd, env = cfg.build_command(["--version"], extra_env={"X": "1"})
    assert cmd == ["/opt/godot", "--quiet", "--version"]
    assert env["X"] == "1"

    monkeypatch.setenv("GODOT_MCP_BACKEND", "bogus")
    with pytest.raises(GodotMcpError) as excinfo:
        Config.from_env()
    assert excinfo.value.code == "invalid_config"

    monkeypatch.setenv("GODOT_MCP_BACKEND", "auto")
    monkeypatch.setenv("GODOT_MCP_TIMEOUT", "-1")
    with pytest.raises(GodotMcpError) as excinfo:
        Config.from_env()
    assert excinfo.value.code == "invalid_config"


def test_token_creation_and_permission_tightening(tmp_path):
    token_path = tmp_path / "cfg" / "live.token"
    token = ensure_token(token_path)
    assert len(token) == 64
    assert stat.S_IMODE(token_path.stat().st_mode) == 0o600
    assert ensure_token(token_path) == token  # stable on second call

    os.chmod(token_path, 0o644)
    assert read_token(token_path) == token
    assert stat.S_IMODE(token_path.stat().st_mode) == 0o600

    atomic_write_text(tmp_path / "script.gd", "extends Node\n", mode=0o644)
    assert stat.S_IMODE((tmp_path / "script.gd").stat().st_mode) == 0o644
