from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

from godot_mcp import operations
from godot_mcp.backends import BackendManager
from godot_mcp.bridge import probe_live
from godot_mcp.config import Config
from godot_mcp.errors import GodotMcpError
from godot_mcp.install import PLUGIN_ENTRY, install_bridge

pytestmark = pytest.mark.integration

APP_ID = "org.godotengine.Godot"


def _app_available() -> bool:
    if shutil.which("flatpak") is None:
        return False
    proc = subprocess.run(["flatpak", "info", APP_ID], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return proc.returncode == 0


requires_app = pytest.mark.skipif(not _app_available(), reason="Flatpak Godot 4.8 is not installed")

EXPORT_PRESET = """\
[preset.0]

name="Linux"
platform="Linux"
runnable=true
advanced_options=false
dedicated_server=false
custom_features=""
export_filter="all_resources"
include_filter=""
exclude_filter=""
export_path="build/game.x86_64"
patches=PackedStringArray()
encryption_include_filters=""
encryption_exclude_filters=""
seed=0
encrypt_pck=false
encrypt_directory=false
script_export_mode=2

[preset.0.options]

custom_template/debug=""
custom_template/release=""
debug/export_console_wrapper=1
binary_format/embed_pck=true
texture_format/s3tc_bptc=true
texture_format/etc2_astc=false
binary_format/architecture="x86_64"
ssh_remote_deploy/enabled=false
"""


EXPORT_PRESET_WINDOWS = """\
[preset.1]

name="Windows Desktop"
platform="Windows Desktop"
runnable=true
advanced_options=false
dedicated_server=false
custom_features=""
export_filter="all_resources"
include_filter=""
exclude_filter=""
export_path="build/game.exe"
patches=PackedStringArray()
encryption_include_filters=""
encryption_exclude_filters=""
seed=0
encrypt_pck=false
encrypt_directory=false
script_export_mode=2

[preset.1.options]

custom_template/debug=""
custom_template/release=""
debug/export_console_wrapper=1
binary_format/embed_pck=true
texture_format/s3tc_bptc=true
texture_format/etc2_astc=false
binary_format/architecture="x86_64"
"""


@pytest.fixture
def home_tmp():
    base = Path.home() / ".cache" / "godot-mcp-tests"
    base.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix="run-", dir=base))
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def manager(home_tmp):
    cfg = Config(backend="auto", config_dir=home_tmp / "config", timeout=30)
    mgr = BackendManager(cfg)
    yield mgr
    mgr.close()


def _png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:24]
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def _stop_process(proc: subprocess.Popen):
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError, OSError):
            proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                proc.kill()
            proc.wait(timeout=5)


@requires_app
def test_headless_full_workflow(manager, home_tmp):
    project = home_tmp / "proj"
    state = operations.create_project(manager, str(project), "Headless Test", "auto")
    assert state["backend"] == "headless"
    assert state["created"] is True
    assert (project / "project.godot").exists()
    assert manager.headless_pid() is not None

    opened = operations.open_project(manager, str(project), "auto")
    assert opened["backend"] == "headless" and opened["opened"] is True
    info = operations.project_info(manager, "headless")
    assert info["name"] == "Headless Test" and info["backend"] == "headless"

    resolved = manager.resolve("headless")
    created = resolved.request("scene.create", {"path": "scenes/main.tscn", "root_type": "Node3D", "root_name": "Main"})
    assert created["path"] == "res://scenes/main.tscn"
    assert created["root"]["name"] == "Main"

    cam = resolved.request(
        "node.add",
        {"parent_path": ".", "node_type": "Camera3D", "name": "Cam", "properties": {"position": [0, 1.5, 6]}},
    )
    light = resolved.request(
        "node.add",
        {"parent_path": ".", "node_type": "OmniLight3D", "name": "Light", "properties": {"position": [2, 3, 2]}},
    )
    player = resolved.request(
        "node.add",
        {"parent_path": ".", "node_type": "Node3D", "name": "Player", "properties": {"position": [1, 2, 3], "visible": True}},
    )
    assert cam["type"] == "Camera3D" and light["type"] == "OmniLight3D" and player["path"] == "Player"

    updated = resolved.request("node.set", {"node_path": "Player", "properties": {"position": [4, 5, 6], "visible": False}})
    assert updated["properties"]["position"] == [4.0, 5.0, 6.0]
    assert updated["properties"]["visible"] is False

    with pytest.raises(GodotMcpError) as excinfo:
        resolved.request("node.set", {"node_path": "Player", "properties": {"position": [9, 9, 9], "not_a_property": 1}})
    assert excinfo.value.code == "invalid_property"
    node = resolved.request("node.get", {"node_path": "Player"})
    assert node["properties"]["position"] == [4.0, 5.0, 6.0]  # failed call did not partially apply

    tree = resolved.request("scene.tree", {"max_depth": 2})
    assert tree["tree"]["name"] == "Main"
    assert [child["name"] for child in tree["tree"]["children"]] == ["Cam", "Light", "Player"]

    with pytest.raises(GodotMcpError) as excinfo:
        resolved.request("node.delete", {"node_path": "."})
    assert excinfo.value.code == "cannot_delete_root"

    saved = resolved.request("scene.save", {})
    assert saved["saved"] == "res://scenes/main.tscn"

    script = 'extends Node3D\n\nfunc greet() -> String:\n\treturn "hello from script"\n'
    written = operations.write_script(manager, "scripts/player.gd", script, "headless")
    assert written["path"] == "res://scripts/player.gd" and written["lines"] == 4
    read = operations.read_script(manager, "res://scripts/player.gd", "headless")
    assert read["content"] == script
    scripts = operations.list_scripts(manager, "headless")
    assert [item["path"] for item in scripts["files"]] == ["res://scripts/player.gd"]
    attached = resolved.request("script.attach", {"node_path": "Player", "script_path": "res://scripts/player.gd"})
    assert attached["script"] == "res://scripts/player.gd"

    executed = resolved.request(
        "script.execute",
        {
            "code": (
                'var node = current_root.get_node("Player")\n'
                'return {"greet": node.greet(), "pos": node.position, "root": current_root.name, "mode": mode}\n'
            )
        },
    )
    assert executed["result"] == {
        "greet": "hello from script",
        "pos": [4.0, 5.0, 6.0],
        "root": "Main",
        "mode": "headless",
    }
    assert resolved.request("scene.save", {})["saved"] == "res://scenes/main.tscn"

    with pytest.raises(GodotMcpError) as excinfo:
        resolved.request("script.execute", {"code": "return )broken("})
    assert excinfo.value.code == "script_compile_failed"
    assert "GDScript compilation failed" in excinfo.value.message

    # Runtime GDScript errors are captured through a Logger instead of only appearing in the log.
    runtime_error = resolved.request("script.execute", {"code": "var nothing = null\nreturn nothing.some_property"})
    assert runtime_error["result"] is None
    assert runtime_error["errors"], "expected captured GDScript runtime error"
    assert any("some_property" in str(item.get("message", "")) for item in runtime_error["errors"])

    # Project backup: zipped project without cache/VCS folders.
    import zipfile

    backup = operations.backup_project(manager, "before-assets", "headless")
    backup_path = Path(backup["path"])
    assert backup_path.exists() and backup["file_count"] >= 2
    assert backup_path == (home_tmp / "config" / "backups" / "projects").resolve() / backup_path.name
    with zipfile.ZipFile(backup_path) as archive:
        names_in_backup = set(archive.namelist())
    assert "project.godot" in names_in_backup and "scenes/main.tscn" in names_in_backup
    assert not any(name.startswith(".godot/") for name in names_in_backup)

    assets_dir = project / "assets"
    assets_dir.mkdir()
    (assets_dir / "icon.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="#ff8800"/></svg>',
        encoding="utf-8",
    )
    listed = operations.list_assets(manager, ".", "headless")
    icon = next(item for item in listed["files"] if item["path"] == "res://assets/icon.svg")
    assert icon["imported"] is False
    imported = operations.import_assets(manager, "headless", timeout_seconds=120)
    assert imported["exit_code"] == 0
    listed_after = operations.list_assets(manager, "assets", "headless")
    assert next(item for item in listed_after["files"] if item["path"] == "res://assets/icon.svg")["imported"] is True

    runner_script = 'extends Node\n\nfunc _ready() -> void:\n\tprint("RUN_OK: hello from godot")\n\tget_tree().quit(0)\n'
    operations.write_script(manager, "scripts/runner.gd", runner_script, "headless")
    resolved.request("scene.create", {"path": "scenes/runner.tscn", "root_type": "Node", "root_name": "Runner"})
    resolved.request("script.attach", {"node_path": ".", "script_path": "res://scripts/runner.gd"})
    resolved.request("scene.save", {})
    ran = operations.run_project(manager, scene="res://scenes/runner.tscn", timeout_seconds=20, display="headless", backend="headless")
    assert ran["exit_code"] == 0 and ran["timed_out"] is False
    assert "RUN_OK: hello from godot" in ran["output"]
    assert ran["saved_before_run"] == ["res://scenes/runner.tscn"]

    resolved.request("scene.open", {"path": "res://scenes/main.tscn"})
    reopened = resolved.request("node.get", {"node_path": "Player"})
    assert reopened["properties"]["position"] == [4.0, 5.0, 6.0]
    assert reopened["properties"]["visible"] is False
    assert reopened["script"] == "res://scripts/player.gd"

    timed = operations.run_project(manager, scene="res://scenes/main.tscn", timeout_seconds=2, display="headless", backend="headless")
    assert timed["timed_out"] is True and timed["exit_code"] != 0

    rendered = operations.render_scene(
        manager, output_path="renders/frame.png", scene=None, width=320, height=180, frames=3, timeout_seconds=30, backend="headless"
    )
    output = Path(rendered["output_path"])
    assert output.exists() and output.stat().st_size > 500
    assert (rendered["width"], rendered["height"]) == (320, 180)
    assert _png_size(output) == (320, 180)
    assert rendered["display"] == "window"  # a desktop session is available in this test

    import shutil as _shutil

    if _shutil.which("gamescope"):
        virtual = operations.render_scene(
            manager,
            output_path="renders/virtual.png",
            scene=None,
            width=160,
            height=90,
            frames=3,
            timeout_seconds=45,
            backend="headless",
            display="virtual",
        )
        virtual_path = Path(virtual["output_path"])
        assert virtual["display"] == "virtual" and virtual["display_requested"] == "virtual"
        assert virtual_path.exists() and _png_size(virtual_path) == (160, 90)
        assert "GODOT_MCP_RENDERED" in virtual["output"]

    with pytest.raises(GodotMcpError) as excinfo:
        operations.export_project(manager, preset_name=None, output_path=None, debug=False, timeout_seconds=60, backend="headless")
    assert excinfo.value.code == "no_export_presets"

    (project / "export_presets.cfg").write_text(EXPORT_PRESET, encoding="utf-8")
    presets = operations.list_export_presets(manager, "headless")
    assert presets["count"] == 1 and presets["presets"][0]["name"] == "Linux"
    packed = operations.export_project(
        manager, preset_name=None, output_path=None, debug=False, pack_only=True, timeout_seconds=120, backend="headless"
    )
    pck_path = Path(packed["output_path"])
    assert packed["pack_only"] is True and packed["preset"] == "Linux"
    assert pck_path == (project / "build" / "game.pck").resolve()
    assert pck_path.exists() and pck_path.stat().st_size > 0
    assert pck_path.read_bytes()[:4] == b"GDPC"  # Godot 4 PCK magic; a real export succeeded without templates
    from godot_mcp.templates import detect_godot_version, template_version_folder

    folder = template_version_folder(detect_godot_version(manager.config))
    template_file = manager.config.templates_root() / folder / "linux_release.x86_64"
    if template_file.exists():
        # With matching templates installed, the full binary export must succeed.
        exported = operations.export_project(
            manager, preset_name="Linux", output_path="build/game.x86_64", debug=False, timeout_seconds=180, backend="headless"
        )
        binary = Path(exported["output_path"])
        assert binary.exists() and binary.stat().st_size > 1_000_000
        assert exported["pack_only"] is False and exported["preset"] == "Linux"
        windows_template = manager.config.templates_root() / folder / "windows_release_x86_64.exe"
        if windows_template.exists():
            # G-2: non-Linux export (Windows PE .exe) from the installed full template set.
            (project / "export_presets.cfg").write_text(EXPORT_PRESET + "\n" + EXPORT_PRESET_WINDOWS, encoding="utf-8")
            presets = operations.list_export_presets(manager, "headless")
            assert [preset["name"] for preset in presets["presets"]] == ["Linux", "Windows Desktop"]
            exported_windows = operations.export_project(
                manager,
                preset_name="Windows Desktop",
                output_path="build/game.exe",
                debug=False,
                timeout_seconds=180,
                backend="headless",
            )
            windows_binary = Path(exported_windows["output_path"])
            assert windows_binary.exists() and windows_binary.stat().st_size > 1_000_000
            assert windows_binary.read_bytes()[:2] == b"MZ"  # Windows PE executable
    else:
        # Without templates, Godot's own message must mention templates clearly.
        with pytest.raises(GodotMcpError) as excinfo:
            operations.export_project(
                manager, preset_name="Linux", output_path="build/game.x86_64", debug=False, timeout_seconds=180, backend="headless"
            )
        detail = str((excinfo.value.details or {}).get("output", "")).lower()
        assert excinfo.value.code == "export_failed" and "template" in detail

    deleted = resolved.request("node.delete", {"node_path": "Player"})
    assert deleted["deleted"] == "Player"
    resolved.request("scene.save", {})
    assert "Player" not in [child["name"] for child in resolved.request("scene.tree", {"max_depth": 1})["tree"]["children"]]


@requires_app
def test_two_headless_sessions_share_one_config_dir(home_tmp):
    from godot_mcp.config import Config

    shared = Config(backend="headless", config_dir=home_tmp / "shared-config", timeout=30)
    first = BackendManager(shared)
    second = BackendManager(shared)
    try:
        project_a = home_tmp / "project-a"
        project_b = home_tmp / "project-b"
        operations.create_project(first, str(project_a), "Project A", "headless")
        operations.create_project(second, str(project_b), "Project B", "headless")
        state_a = first.get_state("headless")
        state_b = second.get_state("headless")
        assert Path(state_a["project_path"]) == project_a.resolve()
        assert Path(state_b["project_path"]) == project_b.resolve()
        ready_files = sorted(p.name for p in (home_tmp / "shared-config").glob("headless-*.ready"))
        assert len(ready_files) == 2 and all(name != "headless.ready" for name in ready_files)
        resolved_a = first.resolve("headless")
        resolved_b = second.resolve("headless")
        resolved_a.request("scene.create", {"path": "main.tscn", "root_name": "RootA"})
        resolved_b.request("scene.create", {"path": "main.tscn", "root_name": "RootB"})
        assert resolved_a.request("state")["current_scene_root"] == "RootA"
        assert resolved_b.request("state")["current_scene_root"] == "RootB"
    finally:
        first.close()
        second.close()


@requires_app
@pytest.mark.skipif(not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")), reason="no graphical display")
def test_live_gui_and_auto_fallback(home_tmp):
    project = home_tmp / "proj"
    project.mkdir(parents=True)
    (project / "project.godot").write_text('config_version=5\n\n[application]\n\nconfig/name="Live Test"\n', encoding="utf-8")
    cfg = Config(backend="auto", config_dir=home_tmp / "config", project=str(project), timeout=30)
    installed = install_bridge(cfg, str(project))
    assert installed["project_godot_changed"] is True
    assert PLUGIN_ENTRY in (project / "project.godot").read_text()
    assert cfg.live_token_path.stat().st_mode & 0o077 == 0

    log_path = home_tmp / "editor.log"
    log = open(log_path, "wb")
    cmd, env = cfg.build_command(["--editor", "--path", str(project)], extra_env=cfg.bridge_extra_env())
    editor = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True)
    mgr = BackendManager(cfg)
    try:
        deadline = time.monotonic() + 60
        live = None
        while time.monotonic() < deadline:
            if editor.poll() is not None:
                raise AssertionError("Godot editor exited during startup: " + log_path.read_text(errors="replace")[-1500:])
            live = probe_live(cfg)
            if live is not None:
                break
            time.sleep(0.25)
        assert live is not None, "live bridge did not appear: " + log_path.read_text(errors="replace")[-1500:]

        state = operations.get_state(mgr, "auto")
        assert state["backend"] == "live" and state["project_name"] == "Live Test"
        resolved = mgr.resolve("auto")
        assert resolved.mode == "live"

        created = resolved.request("scene.create", {"path": "scenes/live.tscn", "root_type": "Node3D", "root_name": "LiveRoot"})
        assert created["path"] == "res://scenes/live.tscn"

        def editor_history(operation: str) -> dict:
            script = (
                "var ur = EditorInterface.get_editor_undo_redo()\n"
                "var hid = ur.get_object_history_id(current_root)\n"
                "var hist = ur.get_history_undo_redo(hid)\n"
                f"hist.{operation}()\n"
                "var names = []\n"
                "for c in current_root.get_children():\n"
                "\tnames.append(str(c.name))\n"
                'return {"names": names, "hid": hid}\n'
            )
            result = resolved.request("script.execute", {"code": script})
            assert not result["errors"], result["errors"]
            return result["result"]

        # G-1: live node add is an editor undo/redo step.
        resolved.request(
            "node.add",
            {"parent_path": ".", "node_type": "Node3D", "name": "UndoNode", "properties": {"position": [7, 8, 9]}},
        )
        add_undo = editor_history("undo")
        assert "UndoNode" not in add_undo["names"]
        add_redo = editor_history("redo")
        assert "UndoNode" in add_redo["names"]
        # Delete via the bridge, undo restores it, redo removes it again.
        resolved.request("node.delete", {"node_path": "UndoNode"})
        assert "UndoNode" not in [child["name"] for child in resolved.request("scene.tree", {"max_depth": 1})["tree"]["children"]]
        assert "UndoNode" in editor_history("undo")["names"]
        assert "UndoNode" not in editor_history("redo")["names"]

        resolved.request(
            "node.add",
            {"parent_path": ".", "node_type": "Node3D", "name": "FromMCP", "properties": {"position": [1, 2, 3]}},
        )
        resolved.request("node.set", {"node_path": "FromMCP", "properties": {"position": [4, 5, 6], "visible": False}})
        # G-1: node.set is one undo step; undo restores the old transform and visibility, redo reapplies.
        set_undo = editor_history("undo")
        assert "FromMCP" in set_undo["names"]
        reverted = resolved.request("node.get", {"node_path": "FromMCP"})["properties"]
        assert reverted["position"] == [1.0, 2.0, 3.0] and reverted["visible"] is True
        set_redo = editor_history("redo")
        assert "FromMCP" in set_redo["names"]
        reapplied = resolved.request("node.get", {"node_path": "FromMCP"})["properties"]
        assert reapplied["position"] == [4.0, 5.0, 6.0] and reapplied["visible"] is False
        # @tool is required for a script method to be callable inside the running editor.
        helper = '@tool\nextends Node3D\n\nfunc ping() -> String:\n\treturn "pong"\n'
        operations.write_script(mgr, "scripts/helper.gd", helper, "live")
        attached = resolved.request("script.attach", {"node_path": "FromMCP", "script_path": "res://scripts/helper.gd"})
        assert attached["script"] == "res://scripts/helper.gd"
        executed = resolved.request(
            "script.execute",
            {
                "code": (
                    'var p = current_root.get_node("FromMCP")\n'
                    'return {"root": current_root.name, "editor": Engine.is_editor_hint(), "ping": p.ping(), "pos": p.position}\n'
                )
            },
        )
        assert executed["result"] == {"root": "LiveRoot", "editor": True, "ping": "pong", "pos": [4.0, 5.0, 6.0]}
        saved = resolved.request("scene.save", {})
        assert saved["saved"] == "res://scenes/live.tscn"
        scene_text = (project / "scenes" / "live.tscn").read_text(encoding="utf-8")
        assert 'name="FromMCP"' in scene_text and "res://scripts/helper.gd" in scene_text
        assert "FromMCP" in [child["name"] for child in resolved.request("scene.tree", {"max_depth": 1})["tree"]["children"]]
    finally:
        _stop_process(editor)
        log.close()
        time.sleep(0.3)

    try:
        with pytest.raises(GodotMcpError) as excinfo:
            mgr.resolve("live")
        assert excinfo.value.code == "live_bridge_unavailable"
        fallback = mgr.get_state("auto")
        assert fallback["backend"] == "headless" and fallback["live_available"] is False
        resolved = mgr.resolve("headless")
        opened = resolved.request("scene.open", {"path": "res://scenes/live.tscn"})
        assert opened["root"]["name"] == "LiveRoot"
        tree = resolved.request("scene.tree", {"max_depth": 1})
        names = [child["name"] for child in tree["tree"]["children"]]
        assert "FromMCP" in names
        node = resolved.request("node.get", {"node_path": "FromMCP"})
        assert node["properties"]["position"] == [4.0, 5.0, 6.0]
        assert node["properties"]["visible"] is False
        assert node["script"] == "res://scripts/helper.gd"
        ran = operations.run_project(mgr, scene="res://scenes/live.tscn", timeout_seconds=2, display="headless", backend="headless")
        assert ran["timed_out"] is True  # scene has no quit; proves it executed and was killed on timeout
    finally:
        mgr.close()
