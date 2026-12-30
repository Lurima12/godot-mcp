from __future__ import annotations

import os
import zipfile
from pathlib import Path

import pytest

from godot_mcp import config as config_module
from godot_mcp.config import Config
from godot_mcp.errors import GodotMcpError
from godot_mcp.templates import PLATFORM_MEMBERS, RemoteZip, _extract_local_archive, release_info, template_version_folder


def _no_env(monkeypatch):
    for key in list(os.environ):
        if key.startswith("GODOT_MCP_"):
            monkeypatch.delenv(key, raising=False)


def test_runtime_selection_auto_flatpak_native_custom(tmp_path, monkeypatch):
    _no_env(monkeypatch)
    monkeypatch.setenv("GODOT_MCP_CONFIG_DIR", str(tmp_path / "cfg"))
    # auto prefers Flatpak when the app is installed, even if a native binary also exists
    monkeypatch.setattr(config_module, "flatpak_app_installed", lambda app: True)
    monkeypatch.setattr(config_module, "find_native_godot", lambda: "/usr/bin/godot")
    cfg = Config.from_env()
    choice = cfg.runtime_choice
    assert choice.kind == "flatpak" and choice.prefix == ("flatpak", "run", "--command=godot", "org.godotengine.Godot")
    assert cfg.uses_flatpak() is True
    cmd, _env = cfg.build_command(["--version"], extra_env={"GODOT_MCP_CONFIG_DIR": str(tmp_path / "cfg")})
    assert cmd[:6] == [
        "flatpak",
        "run",
        f"--env=GODOT_MCP_CONFIG_DIR={tmp_path / 'cfg'}",
        "--command=godot",
        "org.godotengine.Godot",
        "--version",
    ]

    # auto without Flatpak falls back to a native binary on PATH and passes normal env vars
    monkeypatch.setattr(config_module, "flatpak_app_installed", lambda app: False)
    cfg_native = Config.from_env()
    choice = cfg_native.runtime_choice
    assert choice.kind == "native" and choice.prefix == ("/usr/bin/godot",)
    assert cfg_native.uses_flatpak() is False
    cmd, env = cfg_native.build_command(["--version"], extra_env={"GODOT_MCP_CONFIG_DIR": str(tmp_path / "cfg")})
    assert cmd == ["/usr/bin/godot", "--version"]
    assert env["GODOT_MCP_CONFIG_DIR"] == str(tmp_path / "cfg")

    # explicit native ignores an installed Flatpak; explicit flatpak never silently falls back
    monkeypatch.setenv("GODOT_MCP_RUNTIME", "native")
    monkeypatch.setattr(config_module, "flatpak_app_installed", lambda app: True)
    assert Config.from_env().runtime_choice.kind == "native"
    monkeypatch.setenv("GODOT_MCP_RUNTIME", "flatpak")
    monkeypatch.setattr(config_module, "flatpak_app_installed", lambda app: False)
    with pytest.raises(GodotMcpError) as excinfo:
        _ = Config.from_env().runtime_choice
    assert excinfo.value.code == "app_not_found"

    # custom command overrides runtime selection
    cfg_custom = Config(cmd_override="/opt/godot --quiet", runtime="flatpak")
    assert cfg_custom.runtime_choice.kind == "custom" and cfg_custom.uses_flatpak() is False
    assert cfg_custom.build_command(["--version"])[0][:3] == ["/opt/godot", "--quiet", "--version"]

    # invalid runtime value
    monkeypatch.setenv("GODOT_MCP_RUNTIME", "snap")
    with pytest.raises(GodotMcpError) as excinfo:
        Config.from_env()
    assert excinfo.value.code == "invalid_config"


def test_runtime_missing_binaries_has_clear_error(monkeypatch):
    monkeypatch.setattr(config_module, "flatpak_app_installed", lambda app: False)
    monkeypatch.setattr(config_module, "find_native_godot", lambda: None)
    cfg = Config()
    with pytest.raises(GodotMcpError) as excinfo:
        _ = cfg.runtime_choice
    assert excinfo.value.code == "app_not_found"
    assert "GODOT_MCP_GODOT_CMD" in (excinfo.value.hint or "")


def test_templates_root_native_flatpak_override(tmp_path, monkeypatch):
    _no_env(monkeypatch)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    native = Config(config_dir=tmp_path / "cfg", runtime="native", cmd_override="godot")
    assert native.templates_root() == (tmp_path / "xdg" / "godot" / "export_templates").resolve()
    flatpak = Config(config_dir=tmp_path / "cfg", runtime="flatpak")
    assert flatpak.templates_root() == Path.home() / ".var" / "app" / "org.godotengine.Godot" / "data" / "godot" / "export_templates"
    override = Config(config_dir=tmp_path / "cfg", runtime="flatpak", templates_dir=tmp_path / "tmpl")
    assert override.templates_root() == tmp_path / "tmpl"
    monkeypatch.setenv("GODOT_MCP_TEMPLATES_DIR", str(tmp_path / "envtmpl"))
    assert Config.from_env().templates_root() == tmp_path / "envtmpl"


def test_template_version_and_release_info():
    assert template_version_folder("4.8.stable.flathub.6b1d9928d") == "4.8.stable"
    assert template_version_folder("4.8.1.stable.official.abc") == "4.8.1.stable"
    info = release_info("4.8.stable")
    assert info["tag"] == "4.8-stable"
    assert info["asset"] == "Godot_v4.8-stable_export_templates.tpz"
    assert info["url"] == "https://github.com/godotengine/godot/releases/download/4.8-stable/Godot_v4.8-stable_export_templates.tpz"
    with pytest.raises(GodotMcpError) as excinfo:
        release_info("4.8.beta1")
    assert excinfo.value.code == "unsupported_template_version"
    with pytest.raises(GodotMcpError):
        template_version_folder("not-a-version")


def _make_fake_tpz(path: Path, version: str = "4.8.stable") -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("templates/version.txt", version + "\n")
        zf.writestr("templates/linux_debug.x86_64", b"DEBUG" * 100)
        zf.writestr("templates/linux_release.x86_64", b"RELEASE" * 100)
        zf.writestr("templates/macos.zip", b"MACOS" * 100)
    return path


def test_local_archive_extraction_selected_and_all(tmp_path):
    archive = _make_fake_tpz(tmp_path / "fake.tpz")
    stage = tmp_path / "stage"
    stage.mkdir()
    written = _extract_local_archive(archive, PLATFORM_MEMBERS["linux"], stage, lambda _m: None)
    assert sorted(item["file"] for item in written) == ["linux_debug.x86_64", "linux_release.x86_64", "version.txt"]
    assert (stage / "version.txt").read_text() == "4.8.stable\n"
    assert (stage / "linux_release.x86_64").read_bytes() == b"RELEASE" * 100
    assert not (stage / "macos.zip").exists()
    # 'all' (members=None) extracts every template, including non-Linux platforms
    stage_all = tmp_path / "stage_all"
    stage_all.mkdir()
    all_written = _extract_local_archive(archive, None, stage_all, lambda _m: None)
    assert "macos.zip" in {item["file"] for item in all_written}
    assert (stage_all / "macos.zip").exists()
    # missing member is reported
    stage_missing = tmp_path / "stage_missing"
    stage_missing.mkdir()
    with pytest.raises(GodotMcpError) as excinfo:
        _extract_local_archive(archive, ("templates/linux_release.x86_64", "templates/nope"), stage_missing, lambda _m: None)
    assert excinfo.value.code == "template_download_failed"


def test_verify_file_checksums(tmp_path):
    import hashlib

    from godot_mcp.templates import _verify_file

    data = b"godot templates test payload" * 100
    path = tmp_path / "archive.tpz"
    path.write_bytes(data)
    assert _verify_file(path, {"sha512": hashlib.sha512(data).hexdigest()}) is True
    assert _verify_file(path, {"sha512": "0" * 128}) is False
    assert _verify_file(path, {"sha256": hashlib.sha256(data).hexdigest()}) is True
    assert _verify_file(path, {"sha256": "0" * 64}) is False
    assert _verify_file(path, {}) is False


def test_render_display_selection(monkeypatch):
    from godot_mcp.operations import _resolve_render_display

    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert _resolve_render_display("auto") == "window"
    assert _resolve_render_display("window") == "window"
    monkeypatch.setattr("godot_mcp.operations.shutil.which", lambda name: None)
    with pytest.raises(GodotMcpError) as excinfo:
        _resolve_render_display("virtual")
    assert excinfo.value.code == "virtual_display_unavailable"
    monkeypatch.delenv("DISPLAY", raising=False)
    with pytest.raises(GodotMcpError) as excinfo:
        _resolve_render_display("auto")
    assert excinfo.value.code == "no_display_available"
    # Xvfb-only host: virtual/auto fall back to Xvfb when gamescope is absent.
    monkeypatch.setattr("godot_mcp.operations.shutil.which", lambda name: "/usr/bin/Xvfb" if name == "Xvfb" else None)
    assert _resolve_render_display("auto") == "xvfb"
    assert _resolve_render_display("virtual") == "xvfb"
    monkeypatch.setattr(
        "godot_mcp.operations.shutil.which",
        lambda name: "/usr/bin/gamescope" if name == "gamescope" else ("/usr/bin/Xvfb" if name == "Xvfb" else None),
    )
    assert _resolve_render_display("auto") == "virtual"
    assert _resolve_render_display("virtual") == "virtual"
    with pytest.raises(GodotMcpError) as excinfo:
        _resolve_render_display("bogus")
    assert excinfo.value.code == "invalid_params"


def test_remote_zip_rejects_non_range_server(monkeypatch):
    class FakeResponse:
        status = 200
        headers = {"Content-Length": "100"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def geturl(self):
            return "https://example.invalid/archive.tpz"

    monkeypatch.setattr("godot_mcp.templates._http_open", lambda *a, **k: FakeResponse())
    monkeypatch.setattr("godot_mcp.templates.time.sleep", lambda _s: None)
    with pytest.raises(GodotMcpError) as excinfo:
        RemoteZip("https://example.invalid/archive.tpz")
    assert excinfo.value.code == "template_download_failed"
