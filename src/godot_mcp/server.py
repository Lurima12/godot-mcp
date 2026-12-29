"""MCPServer assembly and typed godot_* tools."""

from __future__ import annotations

import atexit
import json
import sys
import traceback
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import __version__, operations
from .backends import BackendManager
from .config import Config
from .errors import GodotMcpError

BackendMode = Literal["auto", "live", "headless"]
DisplayMode = Literal["headless", "windowed"]
RenderDisplay = Literal["auto", "window", "virtual"]

INSTRUCTIONS = (
    "Controls Godot 4.8 projects through a headless engine process or a live editor bridge. "
    "Call godot_get_state first to see the resolved backend and open project. Use "
    "godot_open_project or godot_create_project when no editor is open. Every tool accepts "
    "backend='auto' (live editor when reachable, otherwise headless). Paths inside a project "
    "are project-relative or res:// paths. Use godot_execute_script for anything the typed "
    "tools do not cover. Run, render, and export save the current scene before acting."
)


def _call(func, *args, **kwargs):
    try:
        return func(*args, **kwargs)
    except GodotMcpError as exc:
        payload = {"ok": False, "error": exc.to_dict()}
        raise ToolError(json.dumps(payload, ensure_ascii=False)) from None
    except Exception as exc:  # keep MCP errors structured while logging details locally
        traceback.print_exc(file=sys.stderr)
        payload = {"ok": False, "error": {"code": "internal_error", "message": f"{type(exc).__name__}: {exc}"}}
        raise ToolError(json.dumps(payload, ensure_ascii=False)) from None


def create_server(config: Config | None = None, manager: BackendManager | None = None) -> MCPServer:
    cfg = config or Config.from_env()
    mgr = manager or BackendManager(cfg)
    atexit.register(mgr.close)
    server = MCPServer(
        "godot-mcp",
        version=__version__,
        instructions=INSTRUCTIONS,
    )

    # --- project lifecycle -------------------------------------------------------------
    @server.tool()
    def godot_backup_project(label: str | None = None, backend: BackendMode = "auto") -> dict[str, Any]:
        """Create a zip backup of the open project under the server config backups/projects folder (excludes .godot, .git, node_modules)."""
        return _call(operations.backup_project, mgr, label, backend)

    @server.tool()
    def godot_get_state(backend: BackendMode = "auto") -> dict[str, Any]:
        """Show the resolved backend, Godot version, open project, current/open scenes, and live/headless status."""
        return _call(operations.get_state, mgr, backend)

    @server.tool()
    def godot_create_project(path: str, name: str | None = None, backend: BackendMode = "auto") -> dict[str, Any]:
        """Create a minimal Godot project (project.godot) at an absolute path and open it in the selected backend."""
        return _call(operations.create_project, mgr, path, name, backend)

    @server.tool()
    def godot_open_project(path: str, backend: BackendMode = "auto") -> dict[str, Any]:
        """Open a Godot project directory.

        Auto attaches to the live editor when it already has this project open; otherwise it starts a headless session.
        """
        return _call(operations.open_project, mgr, path, backend)

    @server.tool()
    def godot_get_project_info(backend: BackendMode = "auto") -> dict[str, Any]:
        """Return project name, path, main scene, autoloads, scene/script counts, and current scene."""
        return _call(operations.project_info, mgr, backend)

    # --- scenes ------------------------------------------------------------------------
    @server.tool()
    def godot_list_scenes(backend: BackendMode = "auto") -> dict[str, Any]:
        """List project scene files (.tscn/.scn) with res:// paths and sizes."""
        return _call(operations.list_scenes, mgr, backend)

    @server.tool()
    def godot_create_scene(
        path: str,
        root_type: str = "Node3D",
        root_name: str | None = None,
        backend: BackendMode = "auto",
    ) -> dict[str, Any]:
        """Create and save a new scene at a project-relative .tscn path, then make it the current scene."""

        def run():
            resolved = mgr.resolve(backend)
            params: dict[str, Any] = {"path": path, "root_type": root_type}
            if root_name is not None:
                params["root_name"] = root_name
            result = resolved.request("scene.create", params)
            result["backend"] = resolved.mode
            return result

        return _call(run)

    @server.tool()
    def godot_open_scene(path: str, backend: BackendMode = "auto") -> dict[str, Any]:
        """Open a scene file as the current scene in the live editor or the headless session."""

        def run():
            resolved = mgr.resolve(backend)
            result = resolved.request("scene.open", {"path": path})
            result["backend"] = resolved.mode
            return result

        return _call(run)

    @server.tool()
    def godot_save_scene(all: bool = False, backend: BackendMode = "auto") -> dict[str, Any]:
        """Save the current scene, or all open scenes when all=true (live editor saves all open tabs; headless saves the current scene)."""

        def run():
            resolved = mgr.resolve(backend)
            result = resolved.request("scene.save", {"all": all})
            result["backend"] = resolved.mode
            return result

        return _call(run)

    # --- nodes -------------------------------------------------------------------------
    @server.tool()
    def godot_get_scene_tree(max_depth: int = 4, backend: BackendMode = "auto") -> dict[str, Any]:
        """Return the current scene's node tree (paths, names, types, scripts) up to max_depth levels."""

        def run():
            resolved = mgr.resolve(backend)
            result = resolved.request("scene.tree", {"max_depth": max_depth})
            result["backend"] = resolved.mode
            return result

        return _call(run)

    @server.tool()
    def godot_get_node(node_path: str, backend: BackendMode = "auto") -> dict[str, Any]:
        """Get one node's summary, editable properties, script, and direct children. Use '.' for the scene root."""

        def run():
            resolved = mgr.resolve(backend)
            result = resolved.request("node.get", {"node_path": node_path})
            result["backend"] = resolved.mode
            return result

        return _call(run)

    @server.tool()
    def godot_add_node(
        parent_path: str = ".",
        node_type: str = "Node3D",
        name: str | None = None,
        properties: dict[str, Any] | None = None,
        backend: BackendMode = "auto",
    ) -> dict[str, Any]:
        """Add a node to the current scene. Properties use JSON values; Vectors/Colors/NodePaths are coerced to the target type."""

        def run():
            resolved = mgr.resolve(backend)
            params: dict[str, Any] = {"parent_path": parent_path, "node_type": node_type}
            if name is not None:
                params["name"] = name
            if properties is not None:
                params["properties"] = properties
            result = resolved.request("node.add", params)
            result["backend"] = resolved.mode
            return result

        return _call(run)

    @server.tool()
    def godot_set_node_properties(
        node_path: str,
        properties: dict[str, Any],
        backend: BackendMode = "auto",
    ) -> dict[str, Any]:
        """Set editable properties on a node. Include name to rename it. Unknown properties fail without partial changes."""

        def run():
            resolved = mgr.resolve(backend)
            result = resolved.request("node.set", {"node_path": node_path, "properties": properties})
            result["backend"] = resolved.mode
            return result

        return _call(run)

    @server.tool()
    def godot_delete_node(node_path: str, backend: BackendMode = "auto") -> dict[str, Any]:
        """Delete a non-root node from the current scene."""

        def run():
            resolved = mgr.resolve(backend)
            result = resolved.request("node.delete", {"node_path": node_path})
            result["backend"] = resolved.mode
            return result

        return _call(run)

    # --- scripts and assets ------------------------------------------------------------
    @server.tool()
    def godot_list_scripts(backend: BackendMode = "auto") -> dict[str, Any]:
        """List project GDScript files (.gd) with res:// paths and sizes."""
        return _call(operations.list_scripts, mgr, backend)

    @server.tool()
    def godot_read_script(path: str, backend: BackendMode = "auto") -> dict[str, Any]:
        """Read a project .gd script file."""
        return _call(operations.read_script, mgr, path, backend)

    @server.tool()
    def godot_write_script(path: str, content: str, backend: BackendMode = "auto") -> dict[str, Any]:
        """Create or replace a project .gd script and refresh it in the editor filesystem when live."""
        return _call(operations.write_script, mgr, path, content, backend)

    @server.tool()
    def godot_attach_script(node_path: str, script_path: str, backend: BackendMode = "auto") -> dict[str, Any]:
        """Load a .gd script and attach it to a node in the current scene."""

        def run():
            resolved = mgr.resolve(backend)
            result = resolved.request("script.attach", {"node_path": node_path, "script_path": script_path})
            result["backend"] = resolved.mode
            return result

        return _call(run)

    @server.tool()
    def godot_list_assets(path: str = ".", backend: BackendMode = "auto") -> dict[str, Any]:
        """List files under a project subdirectory with res:// paths, sizes, extensions, and imported flags."""
        return _call(operations.list_assets, mgr, path, backend)

    @server.tool()
    def godot_import_assets(backend: BackendMode = "auto") -> dict[str, Any]:
        """Import/reimport project assets: headless runs `godot --headless --import`; live asks the editor filesystem to scan."""
        return _call(operations.import_assets, mgr, backend)

    # --- run, render, export -----------------------------------------------------------
    @server.tool()
    def godot_run_project(
        scene: str | None = None,
        timeout_seconds: float = 15,
        display: DisplayMode = "headless",
        backend: BackendMode = "auto",
    ) -> dict[str, Any]:
        """Run the project (or a scene) and capture output. Saves the current scene first; kills the process at the timeout."""

        def run():
            return operations.run_project(mgr, scene=scene, timeout_seconds=timeout_seconds, display=display, backend=backend)

        return _call(run)

    @server.tool()
    def godot_render_scene(
        output_path: str,
        scene: str | None = None,
        width: int = 1152,
        height: int = 648,
        frames: int = 3,
        timeout_seconds: float = 30,
        display: RenderDisplay = "auto",
        backend: BackendMode = "auto",
    ) -> dict[str, Any]:
        """Render one frame of a scene (or the current/main scene) to PNG.

        display='auto' uses a short-lived window on a desktop, or a gamescope headless virtual display
        when no desktop display is available. 'window' forces the visible window; 'virtual' forces
        gamescope headless + Xwayland (no visible window, needs gamescope on the host).
        """

        def run():
            return operations.render_scene(
                mgr,
                output_path=output_path,
                scene=scene,
                width=width,
                height=height,
                frames=frames,
                timeout_seconds=timeout_seconds,
                backend=backend,
                display=display,
            )

        return _call(run)

    @server.tool()
    def godot_list_export_presets(backend: BackendMode = "auto") -> dict[str, Any]:
        """List export presets parsed from export_presets.cfg."""
        return _call(operations.list_export_presets, mgr, backend)

    @server.tool()
    def godot_export_project(
        preset_name: str | None = None,
        output_path: str | None = None,
        debug: bool = False,
        pack_only: bool = False,
        timeout_seconds: float = 300,
        backend: BackendMode = "auto",
    ) -> dict[str, Any]:
        """Export the project with a configured preset (auto-selected when only one exists).

        A release/debug binary needs matching export templates. Set pack_only=true to export just a .pck
        resource pack, which Godot can build without templates.
        """

        def run():
            return operations.export_project(
                mgr,
                preset_name=preset_name,
                output_path=output_path,
                debug=debug,
                pack_only=pack_only,
                timeout_seconds=timeout_seconds,
                backend=backend,
            )

        return _call(run)

    # --- fallback ----------------------------------------------------------------------
    @server.tool()
    def godot_execute_script(code: str, timeout_seconds: float = 30, backend: BackendMode = "auto") -> dict[str, Any]:
        """Run a GDScript function body in the backend and return its value.

        `return` a JSON-compatible value. `current_root`, `current_scene_path`, `mode`, and `bridge` are in scope.
        Live scripts may use EditorInterface; non-@tool scripts attached to nodes do not run inside the editor.
        """

        def run():
            resolved = mgr.resolve(backend)
            timeout = float(timeout_seconds)
            if not (1 <= timeout <= 600):
                raise GodotMcpError("invalid_params", "timeout_seconds must be between 1 and 600 seconds")
            result = resolved.request("script.execute", {"code": code}, timeout=timeout)
            result["backend"] = resolved.mode
            return result

        return _call(run)

    return server
