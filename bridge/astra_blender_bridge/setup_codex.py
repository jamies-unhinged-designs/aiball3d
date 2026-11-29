# SPDX-License-Identifier: GPL-3.0-or-later
"""One-time MCP client setup for AIBALL 3D (Codex, Claude Code, or generic stdio-MCP).

Uses this Python executable and the detected bundled mcp_server.py path;
installs no packages and preserves unrelated configuration.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shlex
import sys
import tomllib

if __package__:
    from .recovery import executable_path
else:
    from recovery import executable_path

SERVER_KEY = "astra_blender_bridge"
_TOML_SECTION_RE = re.compile(r"^\s*\[\s*mcp_servers\.astra_blender_bridge\s*\]\s*(?:#.*)?$")
_TOML_ANY_TABLE_RE = re.compile(r"^\s*\[")


def _detected_paths():
    mcp_path = Path(__file__).resolve().with_name("mcp_server.py")
    if not mcp_path.is_file():
        raise SystemExit(f"Could not find mcp_server.py next to {__file__}")
    return sys.executable, mcp_path


def _is_owned_entry(existing):
    if not isinstance(existing, dict):
        return False
    if not set(existing.keys()).issubset({"command", "args", "enabled"}):
        return False
    cmd = existing.get("command")
    args = existing.get("args")
    if not isinstance(cmd, str) or not cmd:
        return False
    if not isinstance(args, list) or not args or not isinstance(args[0], str):
        return False
    return Path(args[0]).name == "mcp_server.py"


def _atomic_write_with_backup(config: Path, original: bytes, updated: str, label: str) -> None:
    config.parent.mkdir(parents=True, exist_ok=True)
    if original:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup = config.with_name(f"{config.name}.astra-backup-{stamp}")
        with backup.open("xb") as handle:
            handle.write(original)
        print(f"Existing config backed up to {backup.name}.")
    if (config.read_bytes() if config.exists() else b"") != original:
        raise SystemExit("Config changed during setup; run setup again.")
    temporary = config.with_name(f"{config.name}.astra-new")
    with temporary.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(updated)
    temporary.replace(config)
    print(label)


def _remove_toml_section(text: str, original_parsed: dict) -> str:
    lines = text.splitlines(keepends=True)
    start = None
    for idx, line in enumerate(lines):
        if _TOML_SECTION_RE.match(line):
            start = idx
            break
    if start is None:
        raise SystemExit(
            "Could not safely locate [mcp_servers.astra_blender_bridge] section; "
            "remove it manually in config.toml."
        )
    end = start + 1
    while end < len(lines) and not _TOML_ANY_TABLE_RE.match(lines[end]):
        end += 1
    while start > 0 and not lines[start - 1].strip():
        start -= 1
    remaining = "".join(lines[:start] + lines[end:])
    if remaining and not remaining.endswith("\n"):
        remaining += "\n"
    new_parsed = tomllib.loads(remaining)
    expected = json.loads(json.dumps(original_parsed))
    servers = expected.get("mcp_servers")
    if isinstance(servers, dict):
        servers.pop(SERVER_KEY, None)
        if not servers:
            expected.pop("mcp_servers", None)
    # Compare remaining keys; if an empty [mcp_servers] header remained, allow empty dict equality.
    norm_new = dict(new_parsed)
    if norm_new.get("mcp_servers") == {} and "mcp_servers" not in expected:
        norm_new.pop("mcp_servers")
    if norm_new != expected:
        raise SystemExit("Removal verification failed; refusing to modify config.toml.")
    return remaining


def _handle_codex(config: Path, entry: dict, *, check: bool, remove: bool) -> None:
    original = config.read_bytes() if config.exists() else b""
    text = original.decode("utf-8")
    parsed = tomllib.loads(text)
    existing = parsed.get("mcp_servers", {}).get(SERVER_KEY)

    if remove:
        if existing is None:
            print("No AIBALL 3D MCP entry found in Codex config; nothing to remove.")
            return
        if not _is_owned_entry(existing):
            raise SystemExit(
                f"Existing {SERVER_KEY} entry was not created by this setup script; refusing to remove it."
            )
        updated = _remove_toml_section(text, parsed)
        if check:
            print("Configuration is valid. Removal will delete only the AIBALL 3D entry and preserve existing entries.")
            return
        _atomic_write_with_backup(config, original, updated, "Removed AIBALL 3D MCP entry from Codex config.")
        return

    if existing is not None:
        if all(existing.get(k) == v for k, v in entry.items()) and existing.get("enabled", True):
            print("AIBALL 3D is already configured for Codex. Restart Codex's MCP connection, then ask for AIBALL 3D status.")
            return
        raise SystemExit(
            "An AIBALL 3D / Astra entry already exists with different settings. "
            "Remove it with --remove (if owned) or update it in Codex Settings > MCP servers; no files changed."
        )
    addition = f"\n\n[mcp_servers.{SERVER_KEY}]\n" + "".join(
        f"{key} = {json.dumps(value, ensure_ascii=True)}\n" for key, value in entry.items()
    )
    updated = text + addition
    tomllib.loads(updated)
    if check:
        print("Configuration is valid. Setup will add AIBALL 3D and preserve existing entries.")
        return
    _atomic_write_with_backup(config, original, updated, "AIBALL 3D configured for Codex. Keep the add-on installed in place.")
    _print_connection_step(entry)
    print("Restart Codex's MCP connection (or quit and reopen Codex).")
    print('In normal chat ask: "Is AIBALL 3D connected?"')


def _handle_claude_code(config: Path, entry: dict, *, check: bool, remove: bool) -> None:
    original = config.read_bytes() if config.exists() else b""
    if original.strip():
        data = json.loads(original.decode("utf-8"))
        if not isinstance(data, dict):
            raise SystemExit(f"Expected a JSON object in {config}")
    else:
        data = {}

    servers = data.get("mcpServers")
    if servers is None:
        servers = {}
    elif not isinstance(servers, dict):
        raise SystemExit(f"Expected 'mcpServers' to be a JSON object in {config}")
    existing = servers.get(SERVER_KEY)

    if remove:
        if existing is None:
            print("No AIBALL 3D MCP entry found in Claude Code config; nothing to remove.")
            return
        if not _is_owned_entry(existing):
            raise SystemExit(
                f"Existing {SERVER_KEY} entry was not created by this setup script; refusing to remove it."
            )
        new_data = dict(data)
        new_servers = dict(servers)
        new_servers.pop(SERVER_KEY, None)
        new_data["mcpServers"] = new_servers
        updated = json.dumps(new_data, indent=2, ensure_ascii=True) + "\n"
        if check:
            print("Configuration is valid. Removal will delete only the AIBALL 3D entry and preserve existing entries.")
            return
        _atomic_write_with_backup(config, original, updated, "Removed AIBALL 3D MCP entry from Claude Code config.")
        return

    if existing is not None:
        if existing == entry:
            print("AIBALL 3D is already configured for Claude Code.")
            return
        raise SystemExit(
            "An AIBALL 3D / Astra entry already exists with different settings in Claude Code config; no files changed."
        )
    new_data = dict(data)
    new_servers = dict(servers)
    new_servers[SERVER_KEY] = entry
    new_data["mcpServers"] = new_servers
    updated = json.dumps(new_data, indent=2, ensure_ascii=True) + "\n"
    if check:
        print("Configuration is valid. Setup will add AIBALL 3D and preserve existing entries.")
        return
    _atomic_write_with_backup(config, original, updated, "AIBALL 3D configured for Claude Code. Keep the add-on installed in place.")
    _print_connection_step(entry)
    print("Restart Claude Code (or reconnect MCP), then ask: \"Is AIBALL 3D connected?\"")


def _print_connection_step(entry: dict) -> None:
    if "--enable-recovery" in entry["args"]:
        print("GUI recovery enabled. Call astra_recover, then astra_status to verify permissions.")
        print("For fully unattended editing, save Hands-free (trusted machine) and YOLO in Blender preferences.")
    else:
        print("In Blender: 3D Viewport > N > AIBALL 3D > Start Bridge.")


def _handle_generic(entry: dict) -> None:
    snippet = {"mcpServers": {SERVER_KEY: entry}}
    print("Add this stdio MCP server entry to your client's configuration:")
    print(json.dumps(snippet, indent=2, ensure_ascii=True))
    command = [entry["command"], *entry["args"]]
    quoted = ("& " + " ".join("'" + part.replace("'", "''") + "'" for part in command)
              if sys.platform == "win32" else shlex.join(command))
    print(f"\nEquivalent CLI command:\n  {quoted}")
    if "--enable-recovery" in entry["args"]:
        _print_connection_step(entry)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--enable-recovery", type=Path, metavar="BLENDER_EXECUTABLE",
                        help="Opt in to astra_recover using this Blender GUI executable")
    parser.add_argument(
        "--client",
        choices=("codex", "claude-code", "generic"),
        default="codex",
        help="Target MCP client (default: codex)",
    )
    parser.add_argument("--config", type=Path, help="Alternative config file (for testing)")
    parser.add_argument("--check", action="store_true", help="Validate without writing")
    parser.add_argument(
        "--remove", "--uninstall",
        dest="remove",
        action="store_true",
        help="Safely remove only the AIBALL 3D MCP entry created by this script",
    )
    args = parser.parse_args(argv)
    if not 1024 <= args.port <= 65535:
        parser.error("Port must be between 1024 and 65535")

    python_exe, mcp_path = _detected_paths()
    entry = {"command": python_exe, "args": [str(mcp_path), "--port", str(args.port)]}
    if args.enable_recovery is not None and not args.remove:
        try:
            blender = executable_path(args.enable_recovery)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        entry["args"].extend(["--enable-recovery", str(blender)])

    if args.client == "generic":
        _handle_generic(entry)
        return
    if args.client == "claude-code":
        config = args.config or (Path.home() / ".claude.json")
        _handle_claude_code(config, entry, check=args.check, remove=args.remove)
        return
    config = args.config or Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))) / "config.toml"
    _handle_codex(config, entry, check=args.check, remove=args.remove)


if __name__ == "__main__":
    main()
