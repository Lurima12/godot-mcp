from __future__ import annotations

from pathlib import Path

import pytest

from godot_mcp.config import Config
from godot_mcp.errors import GodotMcpError
from godot_mcp.projects import (
    list_project_files,
    parse_export_presets,
    parse_project_godot,
    read_project_metadata,
    resolve_output_path,
    safe_project_file,
    truncate_output,
)

PROJECT_GODOT = """\
; Engine configuration file.
config_version=5

[application]

config/name="Demo Project"
run/main_scene="res://scenes/main.tscn"
config/features=PackedStringArray("4.8", "Forward Plus")

[autoload]

Game="*res://autoload/game.gd"
Music="res://autoload/music.gd"
"""


def make_project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "project.godot").write_text(PROJECT_GODOT, encoding="utf-8")
    (root / "scenes").mkdir()
    (root / "scenes" / "main.tscn").write_text("[gd_scene format=3]\n", encoding="utf-8")
    (root / "scripts").mkdir()
    (root / "scripts" / "player.gd").write_text("extends Node\n", encoding="utf-8")
    (root / "assets").mkdir()
    (root / "assets" / "icon.svg").write_text("<svg/>", encoding="utf-8")
    (root / "assets" / "icon.svg.import").write_text("[remap]\n", encoding="utf-8")
    (root / ".godot").mkdir()
    (root / ".godot" / "cache.bin").write_bytes(b"\x00\x01")
    (root / ".hidden.gd").write_text("extends Node\n", encoding="utf-8")
    return root


def test_safe_project_file_accepts_res_and_relative(tmp_path):
    root = make_project(tmp_path)
    target, res = safe_project_file(root, "res://scripts/player.gd", suffixes=(".gd",), must_exist=True)
    assert target == root / "scripts" / "player.gd"
    assert res == "res://scripts/player.gd"
    target2, res2 = safe_project_file(root, str(root / "scripts" / "player.gd"), suffixes=(".gd",))
    assert target2 == target and res2 == res


def test_safe_project_file_rejects_escape_and_wrong_suffix(tmp_path):
    root = make_project(tmp_path)
    outside = tmp_path / "outside.gd"
    outside.write_text("extends Node\n", encoding="utf-8")
    with pytest.raises(GodotMcpError) as excinfo:
        safe_project_file(root, "../outside.gd", suffixes=(".gd",))
    assert excinfo.value.code == "invalid_path"
    with pytest.raises(GodotMcpError) as excinfo:
        safe_project_file(root, str(outside), suffixes=(".gd",))
    assert excinfo.value.code == "invalid_path"
    with pytest.raises(GodotMcpError) as excinfo:
        safe_project_file(root, "scripts/player.gd", suffixes=(".tscn",))
    assert excinfo.value.code == "invalid_path"
    with pytest.raises(GodotMcpError) as excinfo:
        safe_project_file(root, "scripts/missing.gd", suffixes=(".gd",), must_exist=True)
    assert excinfo.value.code == "file_not_found"
    link = root / "escape.gd"
    link.symlink_to(outside)
    with pytest.raises(GodotMcpError) as excinfo:
        safe_project_file(root, "escape.gd", suffixes=(".gd",))
    assert excinfo.value.code == "invalid_path"


def test_metadata_and_presets(tmp_path):
    root = make_project(tmp_path)
    values = parse_project_godot(PROJECT_GODOT)
    assert values["application/config/name"] == '"Demo Project"'
    meta = read_project_metadata(root)
    assert meta["name"] == "Demo Project"
    assert meta["main_scene"] == "res://scenes/main.tscn"
    assert meta["autoloads"] == {"Game": "res://autoload/game.gd", "Music": "res://autoload/music.gd"}

    preset_file = root / "export_presets.cfg"
    preset_file.write_text(
        '[preset.0]\n\nname="Linux"\nplatform="Linux"\nrunnable=true\nexport_path="build/game.x86_64"\nexport_filter="all_resources"\n\n'
        '[preset.0.options]\n\nbinary_format/architecture="x86_64"\n\n'
        '[preset.1]\n\nname="Web"\nplatform="Web"\nrunnable=false\n',
        encoding="utf-8",
    )
    presets = parse_export_presets(root)
    assert [p["name"] for p in presets] == ["Linux", "Web"]
    assert presets[0]["runnable"] is True
    assert presets[0]["export_path"] == "build/game.x86_64"
    assert presets[1]["runnable"] is False

    missing = tmp_path / "empty"
    missing.mkdir()
    assert parse_export_presets(missing) == []


def test_list_project_files_marks_imports_and_skips_hidden(tmp_path):
    root = make_project(tmp_path)
    everything = list_project_files(root, with_imported=True)
    paths = [item["path"] for item in everything["files"]]
    assert "res://assets/icon.svg" in paths
    assert "res://scripts/player.gd" in paths
    assert all("/.godot/" not in path and not path.rsplit("/", 1)[-1].startswith(".") for path in paths)
    icon = next(item for item in everything["files"] if item["path"] == "res://assets/icon.svg")
    assert icon["imported"] is True
    scripts = list_project_files(root, "scripts", suffixes=(".gd",))
    assert [item["path"] for item in scripts["files"]] == ["res://scripts/player.gd"]
    assert scripts["directory"] == "res://scripts"
    limited = list_project_files(root, limit=1)
    assert limited["truncated"] is True and limited["count"] == 1


def test_resolve_output_path_rules(tmp_path):
    root = make_project(tmp_path)
    cli_cfg = Config(cmd_override="godot")
    inside = resolve_output_path(root, "renders/frame.png", cli_cfg)
    assert inside == (root / "renders" / "frame.png").resolve()
    absolute = resolve_output_path(root, str(tmp_path / "outside.png"), cli_cfg)
    assert absolute == (tmp_path / "outside.png").resolve()
    with pytest.raises(GodotMcpError):
        resolve_output_path(root, "../outside.png", cli_cfg)
    flatpak_cfg = Config(config_dir=tmp_path / "cfg", runtime="flatpak")
    with pytest.raises(GodotMcpError) as excinfo:
        resolve_output_path(root, "/var/tmp/godot-mcp-test-out.png", flatpak_cfg)
    assert excinfo.value.code == "path_not_visible_to_flatpak"
    native_cfg = Config(config_dir=tmp_path / "cfg", cmd_override="godot")
    assert resolve_output_path(root, "/var/tmp/godot-mcp-test-out.png", native_cfg).name == "godot-mcp-test-out.png"


def test_truncate_output_keeps_tail():
    text = "x" * 100
    truncated = truncate_output(text, 20)
    assert truncated.endswith("x" * 20)
    assert "truncated 80 chars" in truncated
