"""Loopback JSON-line bridge client and live-bridge discovery."""

from __future__ import annotations

import json
import socket
import uuid
from dataclasses import dataclass
from typing import Any

from .config import SERVICE_NAME, Config
from .errors import GodotMcpError
from .files import read_json, read_token

MAX_RESPONSE_BYTES = 64 * 1024 * 1024


@dataclass(frozen=True)
class LiveInfo:
    port: int
    pid: int
    project_path: str
    project_name: str
    godot_version: str
    started_at: str


def normalize_backend(backend: str) -> str:
    value = (backend or "auto").strip().lower()
    if value not in ("auto", "live", "headless"):
        raise GodotMcpError("invalid_backend", "backend must be one of: auto, live, headless")
    return value


def read_live_info(config: Config) -> LiveInfo | None:
    data = read_json(config.live_info_path)
    if not data or data.get("service") != SERVICE_NAME or data.get("mode") != "live":
        return None
    try:
        port = int(data["port"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (1 <= port <= 65535):
        return None
    return LiveInfo(
        port=port,
        pid=int(data.get("pid", 0) or 0),
        project_path=str(data.get("project_path", "")),
        project_name=str(data.get("project_name", "")),
        godot_version=str(data.get("godot_version", "")),
        started_at=str(data.get("started_at", "")),
    )


@dataclass
class LiveProbe:
    info: LiveInfo
    token: str
    client: BridgeClient
    ping: dict[str, Any]


def probe_live(config: Config, timeout: float = 0.5) -> LiveProbe | None:
    """Return a live bridge that answers ping, else None. Never raises for a stale bridge."""
    info = read_live_info(config)
    if info is None:
        return None
    try:
        token = read_token(config.live_token_path)
    except GodotMcpError:
        return None
    if not token:
        return None
    client = BridgeClient(info.port, token, timeout=max(timeout, 0.2))
    try:
        ping = client.request("ping", timeout=timeout)
    except GodotMcpError:
        return None
    if not isinstance(ping, dict) or ping.get("service") != SERVICE_NAME or ping.get("mode") != "live":
        return None
    return LiveProbe(info=info, token=token, client=client, ping=ping)


class BridgeClient:
    """One request per TCP connection, one JSON line each way. Loopback only."""

    def __init__(self, port: int, token: str, *, timeout: float = 30.0) -> None:
        self.port = port
        self._token = token
        self.timeout = timeout

    def request(self, action: str, params: dict[str, Any] | None = None, *, timeout: float | None = None) -> dict[str, Any]:
        wait = self.timeout if timeout is None else timeout
        request_id = uuid.uuid4().hex[:12]
        payload = (
            json.dumps(
                {"id": request_id, "token": self._token, "action": action, "params": params or {}},
                separators=(",", ":"),
            ).encode("utf-8")
            + b"\n"
        )
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=min(wait, 5.0)) as sock:
                sock.settimeout(wait)
                sock.sendall(payload)
                chunks: list[bytes] = []
                size = 0
                while True:
                    chunk = sock.recv(65536)
                    if not chunk:
                        break
                    newline = chunk.find(b"\n")
                    if newline != -1:
                        chunks.append(chunk[:newline])
                        break
                    chunks.append(chunk)
                    size += len(chunk)
                    if size > MAX_RESPONSE_BYTES:
                        raise GodotMcpError("bridge_protocol_error", "Bridge response exceeded the size limit")
        except TimeoutError as exc:
            raise GodotMcpError(
                "bridge_timeout",
                f"The Godot bridge did not answer '{action}' within {wait:g}s. Check the editor or headless log.",
            ) from exc
        except OSError as exc:
            raise GodotMcpError(
                "bridge_unreachable",
                f"Could not reach the Godot bridge on 127.0.0.1:{self.port}: {exc.strerror or exc}",
            ) from exc
        raw = b"".join(chunks)
        if not raw:
            raise GodotMcpError("bridge_protocol_error", "The Godot bridge closed the connection without replying")
        try:
            response = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise GodotMcpError("bridge_protocol_error", "The Godot bridge returned invalid JSON") from exc
        if not isinstance(response, dict) or response.get("id") != request_id:
            raise GodotMcpError("bridge_protocol_error", "The Godot bridge returned an unexpected response id")
        if not response.get("ok", False):
            error = response.get("error") or {}
            raise GodotMcpError(
                str(error.get("code", "bridge_error")),
                str(error.get("message", "The Godot bridge reported an error")),
            )
        result = response.get("result", {})
        if not isinstance(result, dict):
            raise GodotMcpError("bridge_protocol_error", "The Godot bridge returned a non-object result")
        return result
