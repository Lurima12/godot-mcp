"""Command-line entry point for godot-mcp."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence

from . import __version__
from .config import BACKENDS, RUNTIMES, Config
from .doctor import run_doctor
from .errors import GodotMcpError
from .http import run_http_server
from .install import install_bridge
from .server import create_server
from .templates import PLATFORMS, install_templates


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="godot-mcp",
        description="MCP server for Godot 4.8 (Flatpak or native): typed tools, GDScript fallback, headless and live editor bridges.",
    )
    parser.add_argument("--version", action="version", version=f"godot-mcp {__version__}")
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="Run the MCP server (default command: stdio).")
    serve.add_argument("--transport", choices=("stdio", "http"), default="stdio", help="Transport (default: stdio).")
    serve.add_argument("--host", default="127.0.0.1", help="HTTP bind host (default: 127.0.0.1).")
    serve.add_argument("--port", type=int, default=8765, help="HTTP port (default: 8765).")
    serve.add_argument("--allow-remote", action="store_true", help="Allow binding HTTP to a non-loopback address.")
    serve.add_argument("--allowed-host", action="append", default=[], help="Allowed Host header for HTTP (repeatable).")
    serve.add_argument("--allowed-origin", action="append", default=[], help="Allowed Origin header for HTTP (repeatable).")
    serve.add_argument("--token-file", help="Read the HTTP bearer token from this file (mode 0600).")
    serve.add_argument("--backend", choices=BACKENDS, help="Override GODOT_MCP_BACKEND for this run.")
    serve.add_argument("--runtime", choices=RUNTIMES, help="Override GODOT_MCP_RUNTIME for this run (auto, flatpak, native).")
    serve.add_argument("--project", help="Override GODOT_MCP_PROJECT for this run.")
    serve.add_argument("--live-project", help="Choose one live editor when several share a config dir (GODOT_MCP_LIVE_PROJECT).")

    install = sub.add_parser("install-bridge", help="Install and enable the live editor plugin in a Godot project.")
    install.add_argument("--project", required=True, help="Path to the Godot project directory (contains project.godot).")
    install.add_argument("--json", action="store_true", help="Print the result as JSON.")

    templates = sub.add_parser("install-templates", help="Install matching Godot export templates (Flatpak or native).")
    templates.add_argument(
        "--platform",
        choices=PLATFORMS,
        default="linux",
        help="Template platform to install (default: linux; 'all' downloads the full archive).",
    )
    templates.add_argument("--archive", help="Use a local Godot export template .tpz instead of downloading.")
    templates.add_argument("--force", action="store_true", help="Reinstall even if the requested templates already exist.")
    templates.add_argument("--no-verify", action="store_true", help="For --platform all, skip whole-archive checksum verification.")
    templates.add_argument("--runtime", choices=RUNTIMES, help="Override GODOT_MCP_RUNTIME for this run.")
    templates.add_argument("--json", action="store_true", help="Print the result as JSON (progress goes to stderr).")

    doctor = sub.add_parser("doctor", help="Check Godot (Flatpak or native), tokens, templates, and bridge reachability.")
    doctor.add_argument("--runtime", choices=RUNTIMES, help="Override GODOT_MCP_RUNTIME for this run.")
    doctor.add_argument("--json", action="store_true", help="Print the report as JSON.")
    return parser


def _run_serve(args: argparse.Namespace) -> int:
    if args.backend:
        os.environ["GODOT_MCP_BACKEND"] = args.backend
    if args.runtime:
        os.environ["GODOT_MCP_RUNTIME"] = args.runtime
    if args.project:
        os.environ["GODOT_MCP_PROJECT"] = args.project
    if getattr(args, "live_project", None):
        os.environ["GODOT_MCP_LIVE_PROJECT"] = args.live_project
    config = Config.from_env()
    server = create_server(config)
    if args.transport == "stdio":
        server.run(transport="stdio")
        return 0
    run_http_server(
        server,
        config,
        host=args.host,
        port=args.port,
        allow_remote=args.allow_remote,
        allowed_hosts=args.allowed_host,
        allowed_origins=args.allowed_origin,
        token_file=args.token_file,
    )
    return 0


def _run_install(args: argparse.Namespace) -> int:
    result = install_bridge(Config.from_env(), args.project)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    print(f"Bridge installed for {result['project_path']}")
    print(f"Plugin: {result['plugin_dir']}")
    if result["backup_path"]:
        print(f"Backup of previous plugin: {result['backup_path']}")
    print(f"Project file updated: {'yes' if result['project_godot_changed'] else 'no (already enabled)'}")
    print(f"Live token: {result['token_file']} (mode 600)")
    print(f"Next: {result['next_step']}")
    return 0


def _run_install_templates(args: argparse.Namespace) -> int:
    if args.runtime:
        os.environ["GODOT_MCP_RUNTIME"] = args.runtime
    stream = sys.stderr if args.json else sys.stdout
    result = install_templates(
        Config.from_env(),
        platform=args.platform,
        archive=args.archive,
        force=args.force,
        verify=not args.no_verify,
        progress=lambda message: print(message, file=stream, flush=True),
    )
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    if result["already_installed"]:
        print(f"Already installed: {result['platform']} templates for {result['version_folder']} at {result['destination']}")
    else:
        print(f"Installed {result['platform']} templates for {result['version_folder']} at {result['destination']}")
        print(f"Files: {', '.join(result['files'])}")
        print("Next: ask the assistant to export the project (godot_export_project) now that matching templates exist.")
    return 0


def _run_doctor(args: argparse.Namespace) -> int:
    if args.runtime:
        os.environ["GODOT_MCP_RUNTIME"] = args.runtime
    report = run_doctor(Config.from_env())
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f"godot-mcp doctor — {'OK' if report['ok'] else 'ISSUES FOUND'}")
        print(f"Godot: {report['godot_version'] or 'not available'}")
        if report.get("godot_error"):
            print(f"  error: {report['godot_error']}")
        print(f"Runtime: {report.get('runtime', {}).get('label', 'unknown')}")
        print(f"Config dir: {report['config_dir']}")
        print(f"Live bridge: {'reachable' if report['live']['reachable'] else 'not reachable'}")
        if report["live"].get("project_path"):
            print(f"  project: {report['live']['project_path']}")
        print(f"Live token: {'present' if report['live']['token_present'] else 'missing'} (secure: {report['live']['token_secure']})")
        print(f"HTTP token file: {report['http']['token_file']} ({'present' if report['http']['token_present'] else 'not created yet'})")
        for check in report["checks"]:
            print(f"  [{check['status']}] {check['name']}: {check['detail']}")
    return 0 if report["ok"] else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command in (None, "serve"):
            if args.command is None:
                # No subcommand: default to stdio serve.
                args = parser.parse_args(["serve", *(list(argv) if argv is not None else sys.argv[1:])])
            return _run_serve(args)
        if args.command == "install-bridge":
            return _run_install(args)
        if args.command == "install-templates":
            return _run_install_templates(args)
        if args.command == "doctor":
            return _run_doctor(args)
        parser.print_help()
        return 2
    except GodotMcpError as exc:
        print(f"error [{exc.code}]: {exc.message}", file=sys.stderr)
        if exc.hint:
            print(f"hint: {exc.hint}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
