from __future__ import annotations

import asyncio
import os
import sys

from mcp import Client
from mcp.client.stdio import StdioServerParameters


def _env(tmp_path):
    env = dict(os.environ)
    env["GODOT_MCP_CONFIG_DIR"] = str(tmp_path / "cfg")
    env["GODOT_MCP_PROJECT"] = ""
    env["GODOT_MCP_BACKEND"] = "auto"
    env.pop("GODOT_MCP_GODOT_CMD", None)
    return env


def test_stdio_lists_tools_and_returns_structured_errors(tmp_path):
    async def check():
        params = StdioServerParameters(command=sys.executable, args=["-m", "godot_mcp"], env=_env(tmp_path))
        async with Client(params) as client:
            tools = await client.list_tools()
            names = [tool.name for tool in tools.tools]
            assert len(names) == 25
            assert names[0] == "godot_backup_project"
            assert "godot_execute_script" in names and "godot_export_project" in names and "godot_get_state" in names
            state_tool = next(tool for tool in tools.tools if tool.name == "godot_get_state")
            assert state_tool.input_schema["properties"]["backend"]["enum"] == ["auto", "live", "headless"]
            assert "backend" not in state_tool.input_schema.get("required", [])
            for tool in tools.tools:
                assert "backend" in tool.input_schema["properties"]

            result = await client.call_tool("godot_get_state", {})
            assert result.is_error is True
            text = result.content[0].text
            assert "project_not_open" in text
            assert "hint" in text

            bad = await client.call_tool("godot_get_state", {"backend": "bogus"})
            assert bad.is_error is True

            missing = await client.call_tool("godot_read_script", {"path": "x.gd"})
            assert missing.is_error is True
            assert "project_not_open" in missing.content[0].text

    asyncio.run(check())
