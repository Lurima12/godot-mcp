"""Small filesystem helpers with explicit permissions for secrets."""

from __future__ import annotations

import json
import os
import secrets
import tempfile
from pathlib import Path
from typing import Any

from .errors import GodotMcpError


def ensure_dir(path: Path, mode: int = 0o700) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, mode)
    except OSError:
        pass
    return path


def atomic_write_text(path: Path, text: str, *, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        os.chmod(path, mode)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def atomic_write_json(path: Path, data: dict[str, Any], *, mode: int = 0o644) -> None:
    atomic_write_text(path, json.dumps(data, indent=2, sort_keys=True) + "\n", mode=mode)


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def generate_token() -> str:
    return secrets.token_hex(32)


def read_token(path: Path, *, tighten: bool = True) -> str | None:
    """Read a token file. Tightens overly broad permissions on our own token files."""
    try:
        st = path.stat()
    except OSError:
        return None
    if st.st_mode & 0o077:
        if not tighten:
            raise GodotMcpError("insecure_token_permissions", f"{path.name} must not be readable by other users")
        try:
            os.chmod(path, 0o600)
        except OSError as exc:
            raise GodotMcpError("insecure_token_permissions", f"Could not restrict permissions on {path.name}") from exc
    try:
        token = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return token or None


def ensure_token(path: Path) -> str:
    """Return an existing token or create a 32-byte hex token with mode 0600."""
    ensure_dir(path.parent)
    existing = read_token(path, tighten=False) if path.exists() else None
    if existing:
        os.chmod(path, 0o600)
        return existing
    token = generate_token()
    atomic_write_text(path, token + "\n", mode=0o600)
    return token
