"""Authenticated Streamable HTTP transport for godot-mcp."""

from __future__ import annotations

import hmac
import ipaddress
import os
import sys
from pathlib import Path

import uvicorn
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .config import Config
from .errors import GodotMcpError
from .files import ensure_token, read_token

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
LOOPBACK_ORIGINS = ("http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*")
MIN_TOKEN_LENGTH = 16


def is_loopback_host(host: str) -> bool:
    value = host.strip().lower()
    if value == "localhost":
        return True
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


class BearerAuthMiddleware:
    """Reject every HTTP request without the exact bearer token before MCP sees it."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self._expected = f"Bearer {token}".encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        supplied = b""
        for key, value in scope.get("headers", []):
            if key.lower() == b"authorization":
                supplied = value
                break
        if not hmac.compare_digest(supplied, self._expected):
            response = JSONResponse(
                {"error": "unauthorized", "message": "A valid Authorization: Bearer token is required."},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


def resolve_http_token(config: Config, token_file: str | None = None) -> tuple[str, str]:
    """Return (token, source description). Never log the token itself."""
    if token_file:
        path = Path(token_file).expanduser()
        if not path.exists():
            raise GodotMcpError("http_token_missing", f"HTTP token file not found: {path}")
        token = read_token(path)
        if not token:
            raise GodotMcpError("http_token_missing", f"HTTP token file is empty: {path}")
        source = f"token file {path}"
    else:
        env_token = os.environ.get("GODOT_MCP_HTTP_TOKEN", "").strip()
        if env_token:
            token = env_token
            source = "environment variable GODOT_MCP_HTTP_TOKEN"
        else:
            token = ensure_token(config.http_token_path)
            source = f"auto-generated token file {config.http_token_path}"
    if len(token) < MIN_TOKEN_LENGTH:
        raise GodotMcpError(
            "weak_http_token",
            f"HTTP bearer token must be at least {MIN_TOKEN_LENGTH} characters.",
            hint="Use a long random token, for example the one generated in ~/.config/godot-mcp/http.token.",
        )
    return token, source


def _normalize_hosts(hosts: list[str]) -> list[str]:
    result: list[str] = []
    for raw in hosts:
        value = raw.strip()
        if not value:
            continue
        result.append(value)
        if "*" not in value and value not in LOOPBACK_HOSTS:
            result.append(f"{value}:*")
    return list(dict.fromkeys(result))


def _normalize_origins(origins: list[str]) -> list[str]:
    result: list[str] = []
    for raw in origins:
        value = raw.strip().rstrip("/")
        if not value:
            continue
        result.append(value)
        if (
            "://" in value
            and "*" not in value
            and (value.count(":") == 1 or (value.startswith("https://") and ":" not in value.split("://", 1)[1]))
        ):
            result.append(f"{value}:*")
    return list(dict.fromkeys(result))


def build_http_app(
    mcp_server,
    *,
    host: str,
    token: str,
    allowed_hosts: list[str] | None = None,
    allowed_origins: list[str] | None = None,
):
    from mcp.server.transport_security import TransportSecuritySettings

    hosts = list(allowed_hosts or [])
    origins = list(allowed_origins or [])
    if is_loopback_host(host):
        host_patterns = ["127.0.0.1:*", "localhost:*", "[::1]:*"] + _normalize_hosts(hosts)
        origin_patterns = list(LOOPBACK_ORIGINS) + _normalize_origins(origins)
    else:
        host_patterns = ["127.0.0.1:*", "localhost:*"] + _normalize_hosts(hosts)
        origin_patterns = _normalize_origins(origins)
    settings = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=list(dict.fromkeys(host_patterns)),
        allowed_origins=list(dict.fromkeys(origin_patterns)),
        validate_host=True,
        validate_origin=True,
    )
    app = mcp_server.streamable_http_app(streamable_http_path="/mcp", host=host, transport_security=settings)
    return BearerAuthMiddleware(app, token)


def run_http_server(
    mcp_server,
    config: Config,
    *,
    host: str,
    port: int,
    allow_remote: bool,
    allowed_hosts: list[str] | None = None,
    allowed_origins: list[str] | None = None,
    token_file: str | None = None,
) -> None:
    hosts = [h.strip() for h in (allowed_hosts or []) if h.strip()]
    origins = [o.strip() for o in (allowed_origins or []) if o.strip()]
    loopback = is_loopback_host(host)
    if not loopback:
        if not allow_remote:
            raise GodotMcpError(
                "remote_bind_refused",
                f"Refusing to bind HTTP transport to non-loopback host {host!r} without --allow-remote.",
                hint=(
                    "Prefer binding 127.0.0.1 and using an SSH tunnel or TLS reverse proxy. "
                    "For direct remote binds pass --allow-remote --allowed-host <public-host>."
                ),
            )
        if not hosts:
            raise GodotMcpError(
                "allowed_host_required",
                "Remote HTTP binds require at least one --allowed-host entry.",
                hint="Example: --host 0.0.0.0 --allow-remote --allowed-host mcp.example.com",
            )
    if not (1 <= int(port) <= 65535):
        raise GodotMcpError("invalid_port", "port must be between 1 and 65535")
    token, source = resolve_http_token(config, token_file)
    app = build_http_app(
        mcp_server,
        host=host,
        token=token,
        allowed_hosts=hosts,
        allowed_origins=origins,
    )
    print(f"godot-mcp Streamable HTTP MCP: http://{host}:{port}/mcp", file=sys.stderr, flush=True)
    print(f"Bearer auth required (source: {source})", file=sys.stderr, flush=True)
    if not loopback:
        print(
            "WARNING: binding a non-loopback address serves plain HTTP unless a TLS reverse proxy is in front. "
            "Use HTTPS for remote clients.",
            file=sys.stderr,
            flush=True,
        )
    try:
        uvicorn.run(app, host=host, port=int(port), log_level="warning", access_log=False, timeout_graceful_shutdown=2)
    except SystemExit:
        raise
    except OSError as exc:
        raise GodotMcpError("http_bind_failed", f"Could not bind HTTP server on {host}:{port}: {exc}") from exc
