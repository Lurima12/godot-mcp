from __future__ import annotations

import stat

import pytest

from godot_mcp.config import Config
from godot_mcp.errors import GodotMcpError
from godot_mcp.install import PLUGIN_ENTRY, enable_plugin_in_project_godot_text, install_bridge

BASE_PROJECT = """\
config_version=5

[application]

config/name="Install Test"

[autoload]

Game="*res://game.gd"
"""


def test_enable_plugin_adds_section_and_preserves_rest():
    updated, changed = enable_plugin_in_project_godot_text(BASE_PROJECT)
    assert changed is True
    assert 'config/name="Install Test"' in updated
    assert 'Game="*res://game.gd"' in updated
    assert "[editor_plugins]" in updated
    assert f'enabled=PackedStringArray("{PLUGIN_ENTRY}")' in updated
    again, changed_again = enable_plugin_in_project_godot_text(updated)
    assert changed_again is False and again == updated


def test_enable_plugin_extends_existing_array_and_inserts_missing_key():
    text = '[editor_plugins]\n\nenabled=PackedStringArray("res://addons/other/plugin.cfg")\n\n[display]\n\nwindow/size/viewport_width=640\n'
    updated, changed = enable_plugin_in_project_godot_text(text)
    assert changed is True
    assert 'PackedStringArray("res://addons/other/plugin.cfg", "res://addons/godot_mcp_bridge/plugin.cfg")' in updated
    assert "window/size/viewport_width=640" in updated

    text_no_key = "[editor_plugins]\n\n[display]\n\nwindow/size/viewport_width=640\n"
    updated2, changed2 = enable_plugin_in_project_godot_text(text_no_key)
    assert changed2 is True
    assert f'enabled=PackedStringArray("{PLUGIN_ENTRY}")' in updated2
    assert updated2.index("enabled=") < updated2.index("[display]")

    with pytest.raises(GodotMcpError) as excinfo:
        enable_plugin_in_project_godot_text('[editor_plugins]\nenabled="nope"\n')
    assert excinfo.value.code == "project_godot_unexpected_format"


def test_install_bridge_idempotent_backup_and_secret_hygiene(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    (project / "project.godot").write_text(BASE_PROJECT, encoding="utf-8")
    cfg = Config(config_dir=tmp_path / "cfg", cmd_override="godot")

    first = install_bridge(cfg, str(project))
    assert first["ok"] is True
    assert first["plugin_files_written"] == 4
    assert first["project_godot_changed"] is True
    assert first["backup_path"] is None
    token_path = cfg.live_token_path
    token = token_path.read_text().strip()
    assert len(token) == 64
    assert stat.S_IMODE(token_path.stat().st_mode) == 0o600
    assert (project / "addons" / "godot_mcp_bridge" / "plugin.cfg").exists()
    assert PLUGIN_ENTRY in (project / "project.godot").read_text()
    for path in project.rglob("*"):
        if path.is_file():
            assert token not in path.read_text(errors="replace")
    assert first["next_step"]

    second = install_bridge(cfg, str(project))
    assert second["plugin_already_current"] is True
    assert second["project_godot_changed"] is False
    assert second["backup_path"] is None
    assert second["plugin_files_written"] == 0

    plugin_gd = project / "addons" / "godot_mcp_bridge" / "plugin.gd"
    plugin_gd.write_text("# local edit\n", encoding="utf-8")
    third = install_bridge(cfg, str(project))
    assert third["plugin_already_current"] is False
    assert third["backup_path"] is not None
    backup = tmp_path / "cfg" / "backups"
    backups = list(backup.rglob("plugin.gd"))
    assert backups and backups[0].read_text(encoding="utf-8") == "# local edit\n"
    assert "extends EditorPlugin" in plugin_gd.read_text(encoding="utf-8")
