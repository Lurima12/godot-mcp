"""Godot export template installer (official release TPZ, selective ZIP range download)."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import struct
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .config import Config
from .errors import GodotMcpError
from .files import atomic_write_json
from .operations import run_process

USER_AGENT = "godot-mcp-template-installer/0.2"
EOCD_SIG = b"PK\x05\x06"
CENTRAL_SIG = b"PK\x01\x02"
LOCAL_SIG = b"PK\x03\x04"
CHUNK = 1024 * 256

PLATFORM_MEMBERS: dict[str, tuple[str, ...]] = {
    "linux": ("templates/version.txt", "templates/linux_debug.x86_64", "templates/linux_release.x86_64"),
    "windows": (
        "templates/version.txt",
        "templates/windows_debug_x86_64.exe",
        "templates/windows_debug_x86_64_console.exe",
        "templates/windows_release_x86_64.exe",
        "templates/windows_release_x86_64_console.exe",
    ),
    "macos": ("templates/version.txt", "templates/macos.zip"),
    "web": (
        "templates/version.txt",
        "templates/web_debug.zip",
        "templates/web_release.zip",
        "templates/web_dlink_debug.zip",
        "templates/web_dlink_release.zip",
        "templates/web_nothreads_debug.zip",
        "templates/web_nothreads_release.zip",
        "templates/web_dlink_nothreads_debug.zip",
        "templates/web_dlink_nothreads_release.zip",
    ),
    "android": (
        "templates/version.txt",
        "templates/android_debug.apk",
        "templates/android_release.apk",
        "templates/android_source.zip",
    ),
    "ios": ("templates/version.txt", "templates/ios.zip"),
}
PLATFORMS = tuple(PLATFORM_MEMBERS) + ("all",)


def template_version_folder(version_line: str) -> str:
    """Map `4.8.stable.flathub.xxx` / `4.8.1.stable.official` -> `4.8.stable` / `4.8.1.stable`."""
    match = re.match(r"^(\d+\.\d+(?:\.\d+)?\.[A-Za-z]+\d*)", (version_line or "").strip())
    if not match:
        raise GodotMcpError("invalid_version", f"Could not derive the Godot version folder from {version_line!r}")
    return match.group(1)


def release_info(version_folder: str) -> dict[str, str]:
    """Return tag, asset name, and download URL for a stable Godot release."""
    if not version_folder.endswith(".stable"):
        raise GodotMcpError(
            "unsupported_template_version",
            f"Automatic template download supports stable Godot releases; detected {version_folder!r}.",
            hint="Install export templates manually through Godot (Editor > Manage Export Templates) for pre-releases.",
        )
    core = version_folder[: -len(".stable")]
    tag = f"{core}-stable"
    asset = f"Godot_v{core}-stable_export_templates.tpz"
    return {
        "version_folder": version_folder,
        "tag": tag,
        "asset": asset,
        "url": f"https://github.com/godotengine/godot/releases/download/{tag}/{asset}",
    }


def _http_open(url: str, *, method: str = "GET", headers: dict[str, str] | None = None, timeout: float = 60):
    request = urllib.request.Request(url, method=method, headers={"User-Agent": USER_AGENT, **(headers or {})})
    return urllib.request.urlopen(request, timeout=timeout)


def _fetch_checksums(tag: str, asset_name: str) -> dict[str, str]:
    """Best-effort official checksum lookup: SHA512-SUMS.txt, then GitHub API asset digest."""
    sums_url = f"https://github.com/godotengine/godot/releases/download/{tag}/SHA512-SUMS.txt"
    try:
        with _http_open(sums_url, timeout=30) as response:
            text = response.read().decode("utf-8", errors="replace")
        for line in text.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[-1].lstrip("*") == asset_name:
                return {"sha512": parts[0].lower()}
    except (OSError, urllib.error.URLError, ValueError):
        pass
    api_url = f"https://api.github.com/repos/godotengine/godot/releases/tags/{tag}"
    try:
        headers = {"Accept": "application/vnd.github+json"}
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        with _http_open(api_url, headers=headers, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8"))
        for asset in data.get("assets", []):
            if asset.get("name") == asset_name:
                digest = str(asset.get("digest") or "")
                if digest.startswith("sha256:"):
                    return {"sha256": digest.split(":", 1)[1].lower()}
    except (OSError, urllib.error.URLError, ValueError, TypeError):
        pass
    return {}


class RemoteZip:
    """Minimal read-only ZIP over HTTP range requests (standard ZIP, no ZIP64)."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.final_url = url
        self.size = 0
        self.entries: dict[str, dict[str, Any]] = {}
        self._open_remote()
        self._read_central_directory()

    def _open_remote(self) -> None:
        try:
            with _http_open(self.url, method="HEAD", timeout=45) as response:
                self.final_url = response.geturl()
                length = response.headers.get("Content-Length")
                if length and int(length) > 0:
                    self.size = int(length)
        except (OSError, urllib.error.URLError, ValueError) as exc:
            raise GodotMcpError("template_download_failed", f"Could not reach the template archive: {exc}") from exc
        if not self.size:
            try:
                with _http_open(self.final_url, headers={"Range": "bytes=0-0"}, timeout=45) as response:
                    content_range = response.headers.get("Content-Range", "")
                    self.size = int(content_range.rsplit("/", 1)[-1])
            except (OSError, urllib.error.URLError, ValueError) as exc:
                raise GodotMcpError("template_download_failed", f"Could not determine archive size: {exc}") from exc
        if self.size <= 0:
            raise GodotMcpError("template_download_failed", "The template archive reported an invalid size")

    def _get_range(self, start: int, end: int) -> bytes:
        if start > end or end >= self.size:
            raise GodotMcpError("template_download_failed", f"Invalid byte range {start}-{end} for archive of {self.size} bytes")
        last_error: Exception | None = None
        for attempt in range(4):
            try:
                with _http_open(self.final_url, headers={"Range": f"bytes={start}-{end}"}, timeout=90) as response:
                    if response.status != 206:
                        raise OSError(f"server returned HTTP {response.status} instead of 206 Partial Content")
                    data = response.read()
                if len(data) != end - start + 1:
                    raise OSError(f"short range response: got {len(data)} of {end - start + 1} bytes")
                return data
            except (OSError, urllib.error.URLError, ValueError) as exc:
                last_error = exc
                time.sleep(1.0 + attempt)
        raise GodotMcpError(
            "template_download_failed",
            f"Range download failed after retries ({start}-{end}): {last_error}",
            hint="Retry, check your connection, or pass --platform all / --archive with a local .tpz file.",
        )

    def _read_central_directory(self) -> None:
        tail_start = max(0, self.size - 65536)
        tail = self._get_range(tail_start, self.size - 1)
        index = tail.rfind(EOCD_SIG)
        if index < 0 or index + 22 > len(tail):
            raise GodotMcpError("template_download_failed", "Could not find the ZIP end-of-central-directory record")
        _sig, disk, cd_disk, _disk_entries, entries_total, cd_size, cd_offset, _comment = struct.unpack_from("<IHHHHIIH", tail, index)
        if disk != 0 or cd_disk != 0 or entries_total == 0xFFFF or cd_size == 0xFFFFFFFF or cd_offset == 0xFFFFFFFF:
            raise GodotMcpError("template_download_failed", "ZIP64 or multi-disk template archives are not supported")
        directory = self._get_range(cd_offset, cd_offset + cd_size - 1)
        position = 0
        while position < len(directory) and directory[position : position + 4] == CENTRAL_SIG:
            (
                _sig,
                _made_by,
                _needed,
                flags,
                method,
                _mtime,
                _mdate,
                crc,
                csize,
                usize,
                name_len,
                extra_len,
                comment_len,
                _disk_start,
                _internal,
                _external,
                local_offset,
            ) = struct.unpack_from("<IHHHHHHIIIHHHHHII", directory, position)
            name_bytes = directory[position + 46 : position + 46 + name_len]
            name = name_bytes.decode("utf-8" if flags & 0x800 else "cp437", errors="replace")
            self.entries[name] = {
                "method": method,
                "crc": crc,
                "csize": csize,
                "usize": usize,
                "offset": local_offset,
            }
            position += 46 + name_len + extra_len + comment_len

    def fetch_member(self, member: str, destination: Path, progress: Callable[[str], None] | None = None) -> dict[str, Any]:
        entry = self.entries.get(member)
        if entry is None:
            raise GodotMcpError("template_download_failed", f"Template archive does not contain {member}")
        if entry["method"] not in (0, 8):
            raise GodotMcpError("template_download_failed", f"Unsupported ZIP compression method {entry['method']} for {member}")
        header = self._get_range(entry["offset"], entry["offset"] + 29)
        if header[:4] != LOCAL_SIG:
            raise GodotMcpError("template_download_failed", f"Bad local header for {member}")
        _sig, _ver, _flags, _method, _mt, _md, _crc, _cs, _us, name_len, extra_len = struct.unpack_from("<IHHHHHIIIHH", header, 0)
        data_start = entry["offset"] + 30 + name_len + extra_len
        data_end = data_start + entry["csize"] - 1
        if progress:
            progress(f"Downloading {member.removeprefix('templates/')} ({entry['usize'] / 1_048_576:.1f} MB)...")
        compressed = self._get_range(data_start, data_end) if entry["csize"] else b""
        if entry["method"] == 8:
            try:
                content = zlib.decompress(compressed, -15)
            except zlib.error as exc:
                raise GodotMcpError("template_download_failed", f"Could not decompress {member}: {exc}") from exc
        else:
            content = compressed
        if len(content) != entry["usize"] or (zlib.crc32(content) & 0xFFFFFFFF) != entry["crc"]:
            raise GodotMcpError("template_download_failed", f"Integrity check failed for {member} (size or CRC32 mismatch)")
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{destination.name}.", dir=str(destination.parent))
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(content)
            os.chmod(tmp_name, 0o644)
            os.replace(tmp_name, destination)
        finally:
            if os.path.exists(tmp_name):
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
        return {"member": member, "size": len(content), "crc32": f"{entry['crc']:08x}"}


def _extract_local_archive(
    archive: Path, members: tuple[str, ...] | None, stage: Path, progress: Callable[[str], None]
) -> list[dict[str, Any]]:
    written: list[dict[str, Any]] = []
    try:
        with zipfile.ZipFile(archive) as zf:
            names = [info.filename for info in zf.infolist() if not info.is_dir() and info.filename.startswith("templates/")]
            selected = names if members is None else [name for name in members if name in names]
            missing = [] if members is None else [name for name in members if name not in names]
            if missing:
                raise GodotMcpError("template_download_failed", f"Archive is missing: {', '.join(missing)}")
            for name in selected:
                relative = name.removeprefix("templates/")
                if "/" in relative or "\\" in relative or relative in ("", ".", ".."):
                    raise GodotMcpError("template_download_failed", f"Unsafe archive member name: {name}")
                target = stage / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                progress(f"Extracting {relative}...")
                with zf.open(name) as source, open(target, "wb") as handle:
                    shutil.copyfileobj(source, handle, CHUNK)
                os.chmod(target, 0o644)
                digest = hashlib.sha256(target.read_bytes()).hexdigest()
                written.append({"file": relative, "size": target.stat().st_size, "sha256": digest})
    except zipfile.BadZipFile as exc:
        raise GodotMcpError("template_extract_failed", f"Not a valid template archive: {archive} ({exc})") from exc
    return written


def _download_full_archive(
    url: str, asset_name: str, tag: str, cache_dir: Path, *, verify: bool, progress: Callable[[str], None]
) -> tuple[Path, dict[str, str]]:
    target = cache_dir / asset_name
    checksums: dict[str, str] = {}
    if verify:
        checksums = _fetch_checksums(tag, asset_name)
        if not checksums:
            raise GodotMcpError(
                "checksum_unavailable",
                f"Could not obtain an official checksum for {asset_name}.",
                hint="Retry later, or pass --no-verify to download without whole-archive checksum verification.",
            )
    if target.exists():
        if not verify or _verify_file(target, checksums):
            progress(f"Using cached archive {target}")
            return target, checksums
        progress("Cached archive failed checksum verification; downloading again.")
        target.unlink(missing_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)
    with _http_open(url, timeout=90) as response:
        total = int(response.headers.get("Content-Length") or 0)
        if total:
            free = shutil.disk_usage(cache_dir).free
            if total + 128 * 1024 * 1024 > free:
                raise GodotMcpError(
                    "template_disk_space",
                    f"Not enough disk space: archive needs {total / 1_048_576:.0f} MB plus extraction space.",
                    hint="Free disk space, or use a specific --platform (selective download, e.g. linux needs ~60 MB).",
                )
        part = target.with_suffix(target.suffix + ".part")
        hasher = hashlib.sha256() if "sha256" in checksums and "sha512" not in checksums else hashlib.sha512()
        done = 0
        last_report = 0.0
        try:
            with open(part, "wb") as handle:
                while True:
                    chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    handle.write(chunk)
                    hasher.update(chunk)
                    done += len(chunk)
                    now = time.monotonic()
                    if now - last_report >= 2.0:
                        last_report = now
                        percent = f" ({done * 100 / total:.0f}%)" if total else ""
                        progress(f"Downloading {asset_name}: {done / 1_048_576:.0f} MB{percent}")
            if verify:
                expected = checksums.get("sha512") or checksums.get("sha256")
                if expected and hasher.hexdigest().lower() != expected:
                    raise GodotMcpError(
                        "template_checksum_mismatch",
                        f"Checksum mismatch for {asset_name}; the download was discarded.",
                        hint="Retry the command. If it repeats, do not use the archive.",
                    )
            os.replace(part, target)
        finally:
            part.unlink(missing_ok=True)
    progress(f"Downloaded {asset_name} ({done / 1_048_576:.0f} MB) and verified its integrity.")
    return target, checksums


def _verify_file(path: Path, checksums: dict[str, str]) -> bool:
    if "sha512" in checksums:
        hasher = hashlib.sha512()
        expected = checksums["sha512"]
    elif "sha256" in checksums:
        hasher = hashlib.sha256()
        expected = checksums["sha256"]
    else:
        return False
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(CHUNK)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest().lower() == expected


def detect_godot_version(config: Config) -> str:
    cmd, env = config.build_command(["--version"], extra_env=config.bridge_extra_env())
    proc = run_process(cmd, env, 25)
    if proc.timed_out or proc.exit_code != 0:
        raise GodotMcpError(
            "version_check_failed",
            f"Could not read the Godot version (exit code {proc.exit_code}).",
            details={"output": proc.output},
        )
    lines = [line.strip() for line in proc.output.splitlines() if line.strip()]
    if not lines:
        raise GodotMcpError("version_check_failed", "Godot --version produced no output")
    return lines[0]


def _finalize_stage(stage: Path, destination: Path, metadata: dict[str, Any]) -> None:
    version_file = stage / "version.txt"
    if not version_file.exists():
        raise GodotMcpError("template_extract_failed", "Downloaded templates did not include version.txt")
    if version_file.read_text(encoding="utf-8", errors="replace").strip() != metadata["version_folder"]:
        raise GodotMcpError(
            "template_version_mismatch",
            f"Template archive version does not match {metadata['version_folder']}.",
        )
    destination.mkdir(parents=True, exist_ok=True)
    for path in sorted(stage.rglob("*")):
        if path.is_file():
            relative = path.relative_to(stage)
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(path, target)
    metadata_path = destination / ".godot-mcp-templates.json"
    atomic_write_json(metadata_path, metadata, mode=0o644)


def install_templates(
    config: Config,
    *,
    platform: str = "linux",
    archive: str | None = None,
    force: bool = False,
    verify: bool = True,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Install export templates for the selected Godot runtime.

    - A specific platform uses selective HTTP range extraction from the official TPZ
      (for example `linux` downloads about 60 MB instead of the full 1.35 GB archive),
      checking each member's size and ZIP CRC32.
    - `all` downloads the whole archive to the cache, verifies its official checksum,
      then extracts every template.
    - `archive` uses a local .tpz instead of the network.
    """
    platform = (platform or "linux").strip().lower()
    if platform not in PLATFORMS:
        raise GodotMcpError("unsupported_platform", f"platform must be one of: {', '.join(PLATFORMS)}")
    say = progress or (lambda _message: None)
    version_line = detect_godot_version(config)
    folder = template_version_folder(version_line)
    info = release_info(folder)
    destination = config.templates_root() / folder
    requested = None if platform == "all" else PLATFORM_MEMBERS[platform]
    requested_files = None if requested is None else [name.removeprefix("templates/") for name in requested]

    def already_installed() -> bool:
        version_file = destination / "version.txt"
        if not version_file.exists() or version_file.read_text(encoding="utf-8", errors="replace").strip() != folder:
            return False
        if requested_files is None:
            return any(p.is_file() for p in destination.iterdir() if p.name not in (".godot-mcp-templates.json", "version.txt"))
        return all((destination / name).exists() and (destination / name).stat().st_size > 0 for name in requested_files)

    base = {
        "runtime": config.runtime_label(),
        "godot_version": version_line,
        "version_folder": folder,
        "destination": str(destination),
        "platform": platform,
        "source": info["url"],
    }
    if not force and already_installed():
        say(f"Templates for {folder} ({platform}) are already installed at {destination}")
        return {**base, "installed": False, "already_installed": True, "files": requested_files or []}

    destination.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{folder}.stage-", dir=str(destination.parent)))
    written: list[dict[str, Any]] = []
    mode = "local_archive"
    checksums: dict[str, str] = {}
    try:
        if archive:
            archive_path = Path(archive).expanduser().resolve()
            if not archive_path.is_file():
                raise GodotMcpError("template_download_failed", f"Archive not found: {archive_path}")
            mode = "local_archive"
            say(f"Extracting {platform} templates from {archive_path.name}...")
            written = _extract_local_archive(archive_path, requested, stage, say)
        elif platform == "all":
            mode = "full_archive"
            archive_path, checksums = _download_full_archive(
                info["url"], info["asset"], info["tag"], config.template_cache_dir, verify=verify, progress=say
            )
            say("Extracting all templates...")
            written = _extract_local_archive(archive_path, None, stage, say)
        else:
            mode = "range"
            say(f"Fetching {info['asset']} index from the official Godot {info['tag']} release...")
            remote = RemoteZip(info["url"])
            missing = [member for member in requested or () if member not in remote.entries]
            if missing:
                raise GodotMcpError("template_download_failed", f"Template archive is missing: {', '.join(missing)}")
            required = sum(remote.entries[member]["usize"] for member in requested or ())
            free = shutil.disk_usage(destination.parent).free
            if required + 32 * 1024 * 1024 > free:
                raise GodotMcpError(
                    "template_disk_space",
                    f"Not enough disk space for {platform} templates (need about {required / 1_048_576:.0f} MB).",
                )
            for member in requested or ():
                target = stage / member.removeprefix("templates/")
                result = remote.fetch_member(member, target, progress=say)
                written.append({"file": target.name, "size": result["size"], "crc32": result["crc32"], "member": member})
        metadata = {
            **base,
            "mode": mode,
            "installed_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            "files": written,
            "checksums": checksums or None,
            "integrity": "sha512/sha256 whole archive"
            if checksums
            else ("local archive" if mode == "local_archive" else "official HTTPS + per-member ZIP size/CRC32"),
        }
        _finalize_stage(stage, destination, metadata)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    say(f"Installed {platform} templates for Godot {folder} at {destination}")
    return {
        **base,
        "installed": True,
        "already_installed": False,
        "mode": mode,
        "files": [item["file"] for item in written],
        "file_details": written,
        "checksums": checksums or None,
    }
