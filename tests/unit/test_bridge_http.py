from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager

import httpx2
import pytest
from mcp import Client

from godot_mcp.bridge import BridgeClient, probe_live, probe_live_instances, read_live_infos, select_live
from godot_mcp.config import Config
from godot_mcp.errors import GodotMcpError
from godot_mcp.files import atomic_write_json, atomic_write_text
from godot_mcp.http import build_http_app, is_loopback_host, resolve_http_token
from godot_mcp.server import create_server


class FakeBridge(threading.Thread):
    """Accept one request per connection and reply according to the action."""

    def __init__(self, token: str, handler=None):
        super().__init__(daemon=True)
        self.token = token
        self.handler = handler
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self._stop_event = threading.Event()
        self.received_tokens: list[str] = []

    def run(self):
        self.sock.settimeout(0.1)
        while not self._stop_event.is_set():
            try:
                conn, _ = self.sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with conn:
                conn.settimeout(2)
                data = b""
                while b"\n" not in data:
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    data += chunk
                if not data:
                    continue
                request = json.loads(data.split(b"\n", 1)[0])
                self.received_tokens.append(str(request.get("token", "")))
                response = self._handle(request)
                if response is not None:
                    conn.sendall((json.dumps(response) + "\n").encode())

    def _handle(self, request):
        if self.handler is not None:
            return self.handler(self, request)
        action = request.get("action")
        rid = request.get("id")
        if request.get("token") != self.token:
            return {"id": rid, "ok": False, "error": {"code": "unauthorized", "message": "bad token"}}
        if action == "ping":
            return {"id": rid, "ok": True, "result": {"service": "godot-mcp", "mode": "live", "version": "test"}}
        if action == "echo":
            return {"id": rid, "ok": True, "result": dict(request.get("params", {}))}
        if action == "fail":
            return {"id": rid, "ok": False, "error": {"code": "boom", "message": "exploded"}}
        if action == "slow":
            time.sleep(0.5)
            return {"id": rid, "ok": True, "result": {}}
        if action == "badid":
            return {"id": "wrong", "ok": True, "result": {}}
        if action == "garbage":
            return None  # closes without a reply
        return {"id": rid, "ok": False, "error": {"code": "unknown_action", "message": "?"}}

    def close(self):
        self._stop_event.set()
        try:
            self.sock.close()
        except OSError:
            pass


@pytest.fixture
def fake_bridge():
    token = "a" * 64

    @contextmanager
    def factory(handler=None):
        server = FakeBridge(token, handler)
        server.start()
        try:
            yield server
        finally:
            server.close()
            server.join(timeout=2)

    return token, factory


def test_bridge_client_success_errors_and_timeouts(fake_bridge):
    token, factory = fake_bridge
    with factory() as server:
        client = BridgeClient(server.port, token, timeout=2)
        assert client.request("echo", {"x": 1}) == {"x": 1}
        with pytest.raises(GodotMcpError) as excinfo:
            client.request("fail")
        assert excinfo.value.code == "boom"
        with pytest.raises(GodotMcpError) as excinfo:
            BridgeClient(server.port, "b" * 64).request("ping")
        assert excinfo.value.code == "unauthorized"
        with pytest.raises(GodotMcpError) as excinfo:
            client.request("slow", timeout=0.1)
        assert excinfo.value.code == "bridge_timeout"
        with pytest.raises(GodotMcpError) as excinfo:
            client.request("badid")
        assert excinfo.value.code == "bridge_protocol_error"
        with pytest.raises(GodotMcpError) as excinfo:
            client.request("garbage")
        assert excinfo.value.code == "bridge_protocol_error"
        assert token not in json.dumps(client.request("echo", {"safe": True}))
    unused = socket.socket()
    unused.bind(("127.0.0.1", 0))
    port = unused.getsockname()[1]
    unused.close()
    with pytest.raises(GodotMcpError) as excinfo:
        BridgeClient(port, token, timeout=0.2).request("ping")
    assert excinfo.value.code == "bridge_unreachable"


def test_probe_live_requires_matching_ping_and_secure_token(tmp_path, fake_bridge):
    token, factory = fake_bridge
    cfg = Config(config_dir=tmp_path / "cfg")

    @contextmanager
    def live_server():
        def handler(server, request):
            if request.get("action") == "ping" and request.get("token") == token:
                return {"id": request["id"], "ok": True, "result": {"service": "godot-mcp", "mode": "live"}}
            return {"id": request.get("id"), "ok": False, "error": {"code": "unauthorized", "message": "no"}}

        with factory(handler) as server:
            atomic_write_json(
                cfg.live_info_path, {"service": "godot-mcp", "mode": "live", "port": server.port, "pid": 1, "project_path": "/tmp/proj"}
            )
            yield server

    assert probe_live(cfg) is None  # token file missing
    atomic_write_text(cfg.live_token_path, token + "\n", mode=0o600)
    with live_server() as server:
        probe = probe_live(cfg)
        assert probe is not None
        assert probe.info.port == server.port
        discovery = json.loads(cfg.live_info_path.read_text())
        assert token not in json.dumps(discovery)
    atomic_write_text(cfg.live_token_path, "c" * 64 + "\n", mode=0o600)
    with live_server():
        assert probe_live(cfg) is None
    atomic_write_json(cfg.live_info_path, {"service": "other", "mode": "live", "port": 1})
    assert probe_live(cfg) is None


def test_multiple_live_editors_discovery_and_selection(tmp_path, fake_bridge):
    token, factory = fake_bridge
    cfg = Config(config_dir=tmp_path / "cfg")
    atomic_write_text(cfg.live_token_path, token + "\n", mode=0o600)
    with factory() as first, factory() as second:
        atomic_write_json(
            cfg.config_dir / "live-101.json",
            {"service": "godot-mcp", "mode": "live", "port": first.port, "pid": 101, "project_path": "/tmp/projA", "project_name": "A"},
        )
        atomic_write_json(
            cfg.config_dir / "live-102.json",
            {"service": "godot-mcp", "mode": "live", "port": second.port, "pid": 102, "project_path": "/tmp/projB", "project_name": "B"},
        )
        # Legacy live.json must be ignored while per-pid discovery files exist.
        atomic_write_json(
            cfg.live_info_path,
            {"service": "godot-mcp", "mode": "live", "port": 1, "pid": 1, "project_path": "/tmp/legacy", "project_name": "Legacy"},
        )
        infos = read_live_infos(cfg)
        assert {info.port for info in infos} == {first.port, second.port}
        probes = probe_live_instances(cfg)
        assert {probe.info.port for probe in probes} == {first.port, second.port}
        with pytest.raises(GodotMcpError) as excinfo:
            select_live(cfg)
        assert excinfo.value.code == "multiple_live_editors"
        assert set(excinfo.value.details["projects"]) == {"/tmp/projA", "/tmp/projB"}
        chosen = select_live(Config(config_dir=cfg.config_dir, live_project="/tmp/projB"))
        assert chosen is not None and chosen.info.port == second.port
        assert select_live(Config(config_dir=cfg.config_dir, live_project="/tmp/projC")) is None
    # Stale per-pid files fall through without falling back to the legacy file when they still parse.
    assert probe_live_instances(cfg) == []
    assert read_live_infos(cfg)[0].project_path == "/tmp/projA"


def test_http_helpers(tmp_path, monkeypatch):
    assert is_loopback_host("127.0.0.1") and is_loopback_host("localhost") and is_loopback_host("::1")
    assert not is_loopback_host("0.0.0.0") and not is_loopback_host("example.com")
    cfg = Config(config_dir=tmp_path / "cfg")
    monkeypatch.delenv("GODOT_MCP_HTTP_TOKEN", raising=False)
    token, source = resolve_http_token(cfg)
    assert len(token) == 64 and str(cfg.http_token_path) in source
    assert (cfg.http_token_path.stat().st_mode & 0o077) == 0
    monkeypatch.setenv("GODOT_MCP_HTTP_TOKEN", "short")
    with pytest.raises(GodotMcpError) as excinfo:
        resolve_http_token(cfg)
    assert excinfo.value.code == "weak_http_token"
    server = create_server(cfg)
    app = build_http_app(server, host="127.0.0.1", token="d" * 32)
    assert app is not None


class BearerAuth(httpx2.Auth):
    def __init__(self, token: str):
        self.token = token

    def auth_flow(self, request):
        request.headers["Authorization"] = f"Bearer {self.token}"
        yield request


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_http_streamable_server_auth_and_mcp_client(tmp_path):
    cfg_dir = tmp_path / "cfg"
    port = _free_port()
    env = dict(os.environ)
    env["GODOT_MCP_CONFIG_DIR"] = str(cfg_dir)
    log_path = tmp_path / "http.log"
    log = open(log_path, "wb")
    proc = subprocess.Popen(
        [sys.executable, "-m", "godot_mcp", "serve", "--transport", "http", "--port", str(port)],
        stdout=log,
        stderr=subprocess.STDOUT,
        env=env,
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise AssertionError(f"HTTP server exited: {log_path.read_text()[:1000]}")
            if (cfg_dir / "http.token").exists():
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        break
                except OSError:
                    pass
            time.sleep(0.05)
        token = (cfg_dir / "http.token").read_text().strip()
        assert len(token) == 64
        assert (cfg_dir / "http.token").stat().st_mode & 0o077 == 0
        assert "godot-mcp Streamable HTTP MCP" in log_path.read_text(errors="replace")

        async def check():
            async with httpx2.AsyncClient(timeout=5) as client:
                no_auth = await client.post(f"http://127.0.0.1:{port}/mcp", json={})
                assert no_auth.status_code == 401
                assert no_auth.headers.get("www-authenticate") == "Bearer"
                wrong = await client.post(
                    f"http://127.0.0.1:{port}/mcp",
                    json={},
                    headers={"Authorization": "Bearer " + "0" * 64},
                )
                assert wrong.status_code == 401
                rebinding = await client.post(
                    f"http://127.0.0.1:{port}/mcp",
                    json={},
                    headers={"Authorization": f"Bearer {token}", "Host": "evil.example"},
                )
                assert rebinding.status_code >= 400
            async with Client(f"http://127.0.0.1:{port}/mcp", auth=BearerAuth(token)) as mcp_client:
                tools = await mcp_client.list_tools()
                assert len(tools.tools) >= 20
                names = {tool.name for tool in tools.tools}
                assert {"godot_get_state", "godot_execute_script", "godot_render_scene"} <= names
                result = await mcp_client.call_tool("godot_get_state", {})
                assert result.is_error is True
                assert "project_not_open" in result.content[0].text

        asyncio.run(check())
        log.flush()
        text = log_path.read_text(errors="replace")
        assert token not in text
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        log.close()


def test_http_refuses_public_bind_without_opt_in(tmp_path):
    env = dict(os.environ)
    env["GODOT_MCP_CONFIG_DIR"] = str(tmp_path / "cfg")
    proc = subprocess.run(
        [sys.executable, "-m", "godot_mcp", "serve", "--transport", "http", "--host", "0.0.0.0", "--port", str(_free_port())],
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert proc.returncode == 1
    assert "remote_bind_refused" in proc.stderr
    proc2 = subprocess.run(
        [
            sys.executable,
            "-m",
            "godot_mcp",
            "serve",
            "--transport",
            "http",
            "--host",
            "0.0.0.0",
            "--allow-remote",
            "--port",
            str(_free_port()),
        ],
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert proc2.returncode == 1
    assert "allowed_host_required" in proc2.stderr
