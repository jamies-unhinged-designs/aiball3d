# SPDX-License-Identifier: GPL-3.0-or-later
"""Launch one GUI Blender and bootstrap its enabled AIBALL 3D add-on on request."""
import csv
import errno
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time

BLENDER_NAMES = {"blender", "blender-bin", "blender.exe", "blender-launcher.exe"}
SUPPORTED = {(5, 2), (5, 3)}
STARTUP_SECONDS = 25
TASKLIST_TIMEOUT = 15
PERMISSIONS = ("edit_scene", "python", "delete", "file_operations")


def failure(code, message, *, error_type="ConnectionError"):
    return {"ok": False, "error": {"type": error_type, "code": code, "message": message}}


def blender_running(pid=None):
    """Treat even a headless Blender as a reason to leave existing processes alone."""
    if sys.platform == "win32":
        command = [str(Path(os.environ["SystemRoot"]) / "System32" / "tasklist.exe"),
                   "/FI", "IMAGENAME eq blender*", "/FO", "CSV", "/NH"]
        for attempt in range(2):
            try:
                output = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace",
                                        check=True, timeout=TASKLIST_TIMEOUT).stdout
                break
            except (OSError, subprocess.SubprocessError) as exc:
                if attempt == 1:
                    raise OSError(f"Windows tasklist could not check Blender after two attempts "
                                  f"({TASKLIST_TIMEOUT} seconds each): {exc}") from exc
        # /FO CSV quotes process rows. The informational no-match line is localized.
        rows = list(csv.reader(line for line in output.splitlines() if line.startswith('"')))
        if any(len(row) < 2 or not row[1].isdigit() for row in rows):
            raise ValueError("Windows tasklist returned an unexpected process list.")
        return any(row[0].casefold() in BLENDER_NAMES and (pid is None or int(row[1]) == pid) for row in rows)
    command = ["/bin/ps", "-Aww", "-o", "pid=", "-o", "state=", "-o", "comm="]
    output = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace",
                            check=True, timeout=3).stdout
    for line in output.splitlines():
        process_id, state, name = line.strip().split(maxsplit=2)
        if (not state.startswith("Z") and Path(name).name.casefold() in BLENDER_NAMES
                and (pid is None or int(process_id) == pid)):
            return True
    return False


def port_listening(port):
    try:
        # Winsock retries a refused loopback connection before reporting it.
        timeout = 3 if sys.platform == "win32" else 0.25
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except ConnectionRefusedError:
        return False


def port_conflict(port):
    return failure("port_conflict", f"Port {port} is in use without a usable AIBALL 3D session. "
                   "Check which application owns the port and match the adapter and add-on ports.")


def check_status(status, port, version):
    """Validate the live astra_status result without changing its payload."""
    if (not isinstance(status, dict) or status.get("bridge") != "AIBALL 3D"
            or status.get("connected") is not True or status.get("port") != port
            or status.get("version") != version):
        return failure("wrong_installation", f"Expected the AIBALL 3D {version} bridge on port {port}.")
    blender_version = status.get("blender_version")
    match = re.match(r"^(\d+)\.(\d+)(?:\.|\s|$)", blender_version) if isinstance(blender_version, str) else None
    if not match or tuple(map(int, match.groups())) not in SUPPORTED:
        return failure("unsupported_blender", "AIBALL 3D requires Blender 5.2 LTS or 5.3.")
    toolkit = status.get("toolkit")
    if (not isinstance(toolkit, dict) or toolkit.get("importable") is not True
            or toolkit.get("version") != version or toolkit.get("conflict") is not False):
        return failure("wrong_installation", f"Expected importable AIBALL 3D toolkit {version} with no active package conflict.")
    permissions = status.get("effective_permissions")
    if (status.get("mode") not in ("ask", "yolo") or type(status.get("explicit_lock")) is not bool
            or not isinstance(permissions, dict) or permissions.get("inspect") is not True
            or any(type(permissions.get(key)) is not bool for key in PERMISSIONS)
            or (status["explicit_lock"] and any(permissions[key] for key in PERMISSIONS))):
        return failure("permission_status_invalid", "AIBALL 3D returned invalid permission status. Check the Blender sidebar.")
    return {"ok": True, "result": status}


def executable_path(path):
    path = path.expanduser().absolute()
    expected = {"blender.exe"} if sys.platform == "win32" else {"blender", "blender-bin"}
    if path.name.casefold() not in expected or not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError("Select the installed Blender GUI executable (not a shortcut or launcher).")
    return path


class Recovery:
    def __init__(self, executable):
        self.executable = executable
        self.process = None

    def recover(self, client, version):
        timeout = 3 if sys.platform == "win32" else 2
        status = client.call("status", {}, timeout=timeout)
        if not status["ok"] and status["error"].get("code") == "port_conflict":
            # Discovery may have read the session file just before Hands-free created it.
            status = client.call("status", {}, timeout=timeout)
        if status["ok"]:
            return {**status, "recovery": "reused"}
        if status["error"].get("code") not in {"blender_not_running", "missing_session", "stale_session"}:
            return status
        try:
            if port_listening(client.port):
                # Hands-free may have started after the first discovery read.
                status = client.call("status", {}, timeout=2)
                if status["ok"]:
                    return {**status, "recovery": "reused"}
                if status["error"].get("code") == "client_slots_full":
                    return status
                return port_conflict(client.port)
        except OSError:
            return failure("port_check_failed", f"Could not check availability of loopback port {client.port}.")
        try:
            executable = executable_path(self.executable)
        except (OSError, ValueError) as exc:
            return failure("wrong_installation", f"Check the Blender path configured in setup_codex.py. {exc}")
        try:
            return self._launch(client, version, executable)
        except OSError as exc:
            return failure("launch_failed", f"Could not start or verify Blender using {executable}: {exc}")

    def _launch(self, client, version, executable):
        with tempfile.TemporaryDirectory(prefix="aiball3d-start-") as temporary:
            report = Path(temporary) / "startup.json"
            try:
                if (self.process is not None and self.process.poll() is None) or blender_running():
                    if port_listening(client.port):
                        status = client.call("status", {}, timeout=2)
                        return {**status, "recovery": "reused"} if status["ok"] else status
                    return failure("bridge_unavailable", "Blender is already running. Use Start Bridge in its AIBALL 3D "
                                   "sidebar and verify the port. Recovery leaves that Blender session alone.")
            except (OSError, KeyError, ValueError, subprocess.SubprocessError) as exc:
                return failure("process_check_failed", f"Could not confirm whether Blender is running: {exc}")
            deadline = time.monotonic() + STARTUP_SECONDS
            launch_options = ({"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
                              if sys.platform == "win32" else {"start_new_session": True})
            self.process = subprocess.Popen(
                [str(executable), "--python", str(Path(__file__).resolve()), "--",
                 str(client.port), version, str(deadline), str(report)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **launch_options,
            )
            while (remaining := deadline - time.monotonic()) > 0:
                try:
                    started = json.loads(report.read_text(encoding="utf-8"))
                except FileNotFoundError:
                    started = None
                if started is not None and not started["ok"]:
                    return started
                if (exit_code := self.process.poll()) is not None:
                    return failure("blender_exited", f"Blender exited during startup (code {exit_code}). Check the configured installation and GUI environment.")
                if started is not None:
                    status = client.call("status", {}, timeout=min(1, remaining))
                    if status["ok"]:
                        return {**status, "recovery": "launched"}
                    if status["error"].get("code") in {"port_conflict", "client_slots_full", "wrong_installation",
                                                        "unsupported_blender", "permission_status_invalid"}:
                        return status
                time.sleep(min(0.25, max(0, deadline - time.monotonic())))
        return failure("startup_timeout", f"AIBALL 3D did not become ready within {STARTUP_SECONDS} seconds. "
                       "If Blender opened, check its AIBALL 3D sidebar and retry.")


def start_in_blender(bpy, port, version, deadline):
    if bpy.app.background or bpy.app.version[:2] not in SUPPORTED or sys.version_info[:2] != (3, 13):
        return failure("unsupported_blender", "Recovery requires GUI Blender 5.2 LTS or 5.3 with Python 3.13.")
    addon = sys.modules.get("astra_blender_bridge")
    prefs = addon.api.preferences() if addon is not None and hasattr(addon, "api") else None
    if prefs is None:
        return failure("wrong_installation", "Install and enable the unified AIBALL 3D add-on in this Blender installation.")
    if addon.api.configured_port() != port:
        return failure("wrong_installation", f"The saved AIBALL 3D port differs from adapter port {port}. Match both ports.")
    ready = check_status(addon.status(), port, version)
    if not ready["ok"]:
        return ready
    if time.monotonic() >= deadline:
        return failure("startup_timeout", "The recovery request expired before the bridge could start.")
    # A prior YOLO Lock is unknowable after process exit. Hands-free opts in to saved YOLO on startup.
    if not (addon.api.mode() == "yolo" and getattr(prefs, "hands_free", False)):
        addon.api.lock()
    if addon.bridge.listener is None:
        try:
            addon.start(port)
        except OSError as exc:
            if exc.errno in (errno.EADDRINUSE, 10048):
                return port_conflict(port)
            raise
    return {"ok": True}


if __name__ == "__main__" and "--" in sys.argv:
    import bpy

    port, version, deadline, report_path = sys.argv[sys.argv.index("--") + 1:]
    report = Path(report_path)
    try:
        result = start_in_blender(bpy, int(port), version, float(deadline))
    except Exception as exc:
        result = failure("bootstrap_failed", f"AIBALL 3D could not start in Blender: {exc}")
    temporary = report.with_suffix(".tmp")
    temporary.write_text(json.dumps(result), encoding="utf-8")
    temporary.replace(report)
