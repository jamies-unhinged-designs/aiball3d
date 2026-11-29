# SPDX-License-Identifier: GPL-3.0-or-later
import importlib.util
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


transport = load("transport", ROOT / "addon/astra_blender_bridge/transport.py")
import mcp_server as mcp


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patch = patch.object(transport, "session_path", lambda port: Path(self.temp.name) / f"{port}.json")
        self.patch.start()
        self.bridge = transport.Bridge()
        self.bridge.start(0)
        self.port = self.bridge.listener.getsockname()[1]
        self.sock = socket.create_connection(("127.0.0.1", self.port))
        self.sock.settimeout(1)
        self.calls = []

    def tearDown(self):
        self.sock.close()
        self.bridge.stop()
        self.patch.stop()
        self.temp.cleanup()

    def dispatch(self, method, params):
        self.calls.append(method)
        if method != "status":
            raise PermissionError("Read-only preview")
        return {"connected": True}

    def send(self, payload):
        self.sock.sendall(json.dumps(payload).encode() + b"\n")
        for _ in range(4):
            self.bridge.poll(self.dispatch)
        return json.loads(self.sock.recv(65536))

    def test_authenticated_status(self):
        result = self.send({"token": self.bridge.token, "method": "status"})
        self.assertTrue(result["ok"])
        self.assertTrue(self.bridge.connected)
        self.assertEqual(self.calls, ["status"])

    def test_idle_lease_renews_after_a_reply_and_then_expires(self):
        clock = SimpleNamespace(now=100, monotonic=lambda: clock.now, time=time.time)
        request = {"token": self.bridge.token, "method": "status"}
        with patch.object(transport, "time", clock):
            self.assertTrue(self.send(request)["ok"])
            clock.now += transport.IDLE_LEASE_SECONDS - 1
            self.assertTrue(self.send(request)["ok"])
            clock.now += 1
            self.bridge.poll(self.dispatch)
            self.assertTrue(self.bridge.connected)
            clock.now += transport.IDLE_LEASE_SECONDS - 1
            self.bridge.poll(self.dispatch)
            self.assertFalse(self.bridge.connected)
            self.assertEqual(self.sock.recv(1), b"")

    def test_mcp_status_reports_full_slots_and_reconnects_after_expiry(self):
        self.sock.close()
        clock = SimpleNamespace(now=100, monotonic=lambda: clock.now, time=time.time)
        home = Path(self.temp.name)
        path = home / ".astra-blender-bridge" / f"session-{self.port}.json"
        path.parent.mkdir()
        path.write_text(json.dumps({"port": self.port, "token": self.bridge.token}), encoding="utf-8")
        status = {
            "bridge": "AIBALL 3D", "version": mcp.VERSION, "connected": True,
            "port": self.port, "blender_version": "5.2.5", "mode": "yolo", "explicit_lock": False,
            "effective_permissions": {"inspect": True, **dict.fromkeys(mcp.recovery.PERMISSIONS, True)},
            "toolkit": {"importable": True, "version": mcp.VERSION, "conflict": False},
        }
        stopped = threading.Event()
        expired = threading.Event()

        def pump():
            while not stopped.is_set():
                self.bridge.poll(lambda method, params: status)
                if clock.now > 100 and not self.bridge.connected:
                    expired.set()
                stopped.wait(0.005)

        adapters = [mcp.BlenderClient(self.port) for _ in range(transport.MAX_CLIENTS)]
        fresh = mcp.BlenderClient(self.port, Path("blender.exe"))
        worker = threading.Thread(target=pump, daemon=True)
        with patch.object(transport, "time", clock), patch.object(Path, "home", return_value=home):
            worker.start()
            try:
                for adapter in adapters:
                    self.assertEqual(adapter.call("status", {}), {"ok": True, "result": status})
                full = fresh.call("status", {})
                self.assertEqual(full["error"]["code"], "client_slots_full")
                self.assertIn("Close an unused MCP client", full["error"]["message"])
                self.assertEqual(fresh.recovery.recover(fresh, mcp.VERSION), full)

                clock.now += transport.IDLE_LEASE_SECONDS
                self.assertTrue(expired.wait(2))
                self.assertTrue(fresh.call("status", {})["ok"])
                self.assertTrue(adapters[0].call("develop", {})["ok"])
            finally:
                stopped.set()
                worker.join(timeout=2)
                for adapter in [*adapters, fresh]:
                    adapter.close()

    def test_adapter_discards_expired_socket_before_blender_polls(self):
        home = Path(self.temp.name)
        path = home / ".astra-blender-bridge" / f"session-{self.port}.json"
        path.parent.mkdir()
        lease = transport.IDLE_LEASE_SECONDS
        path.write_text(json.dumps({"port": self.port, "token": self.bridge.token, "idle_lease_seconds": lease}),
                        encoding="utf-8")
        adapter = mcp.BlenderClient(self.port)
        self.addCleanup(adapter.close)
        old_socket = Mock()
        new_socket = Mock()
        old_socket.recv.return_value = new_socket.recv.return_value = b'{"ok":true,"result":{}}\n'
        clock = SimpleNamespace(now=100, monotonic=lambda: clock.now, time=time.time)
        with (patch.object(Path, "home", return_value=home), patch.object(mcp, "time", clock),
              patch.object(mcp.socket, "create_connection", side_effect=[old_socket, new_socket]) as connect):
            self.assertTrue(adapter.call("diagnostics", {})["ok"])
            clock.now += lease
            self.assertTrue(adapter.call("develop", {})["ok"])
        self.assertEqual(connect.call_count, 2)
        old_socket.close.assert_called_once()
        old_socket.sendall.assert_called_once()
        new_socket.sendall.assert_called_once()

    def test_bad_token_never_dispatches(self):
        result = self.send({"token": "wrong", "method": "status"})
        self.assertFalse(result["ok"])
        self.assertEqual(self.calls, [])
        self.assertFalse(self.bridge.connected)

    def test_mutation_rejected(self):
        result = self.send({"token": self.bridge.token, "method": "execute_python"})
        self.assertEqual(result["error"]["type"], "PermissionError")

    def test_partial_request_is_not_executed(self):
        self.sock.sendall(b'{"token":')
        self.bridge.poll(self.dispatch)
        self.assertEqual(self.calls, [])

    def test_malformed_request(self):
        self.assertFalse(self.send([])["ok"])

    def test_expired_mutation_never_dispatches(self):
        result = self.send({"token": self.bridge.token, "method": "edit", "expires_at": time.time() - 1})
        self.assertEqual(result["error"]["type"], "TimeoutError")
        self.assertEqual(self.calls, [])

    def test_mutation_without_deadline_never_dispatches(self):
        self.assertFalse(self.send({"token": self.bridge.token, "method": "develop"})["ok"])
        self.assertEqual(self.calls, [])

    def test_development_failure_propagates(self):
        self.dispatch = lambda *args: {"ok": False, "error": {"message": "fixture failed"}}
        result = self.send({"token": self.bridge.token, "method": "develop", "expires_at": time.time() + 55})
        self.assertFalse(result["ok"])
        self.assertEqual(self.bridge.last_error, "fixture failed")

    def test_stop_removes_discovery(self):
        path = transport.session_path(0)
        self.assertTrue(path.exists())
        self.bridge.stop()
        self.assertFalse(path.exists())

    def test_port_conflict(self):
        other = transport.Bridge()
        with self.assertRaises(OSError):
            other.start(self.port)
        self.assertIsNone(other.listener)

    def test_restart_rotates_token(self):
        token = self.bridge.token
        self.bridge.stop()
        self.bridge.start(0)
        self.assertNotEqual(token, self.bridge.token)

    def test_listener_binds_loopback_only(self):
        self.assertEqual(self.bridge.listener.getsockname()[0], "127.0.0.1")

    def test_unsupported_remote_mode_methods_rejected(self):
        for method in ("set_mode", "mode", "yolo", "unlock", "lock", "preferences"):
            with self.subTest(method=method):
                result = self.send({"token": self.bridge.token, "method": method, "params": {"mode": "yolo"}})
                self.assertFalse(result["ok"])
                self.assertEqual(result["error"]["type"], "PermissionError")

    def test_status_reports_mode_and_lock_read_only(self):
        payload = {
            "connected": True,
            "mode": "yolo",
            "explicit_lock": True,
            "locked": True,
            "development_enabled": False,
            "permissions": {"inspect": True, "edit_scene": False, "python": False, "delete": False, "file_operations": False},
            "effective_permissions": {"inspect": True, "edit_scene": False, "python": False, "delete": False, "file_operations": False},
        }
        self.dispatch = lambda method, params: payload if method == "status" else {}
        result = self.send({"token": self.bridge.token, "method": "status"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["result"]["mode"], "yolo")
        self.assertTrue(result["result"]["explicit_lock"])
        self.assertTrue(result["result"]["locked"])
        self.assertFalse(result["result"]["development_enabled"])


class MCPTests(unittest.TestCase):
    def test_real_stdio_handshake(self):
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]
        process = subprocess.run([sys.executable, str(ROOT / "mcp_server.py")],
            input="".join(json.dumps(r) + "\n" for r in requests), text=True,
            capture_output=True, timeout=10)
        self.assertEqual(process.returncode, 0, process.stderr)
        output = [json.loads(line) for line in process.stdout.splitlines()]
        self.assertEqual(len(output), 2)
        self.assertEqual(output[0]["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(output[0]["result"]["serverInfo"], {"name": "AIBALL 3D", "version": "0.1.0"})
        tools = output[1]["result"]["tools"]
        tool_names = [tool["name"] for tool in tools]
        self.assertEqual(tool_names, ["astra_status", "astra_diagnostics", "astra_inspect", "astra_edit", "astra_develop"])
        inspect_tool = next(t for t in tools if t["name"] == "astra_inspect")
        self.assertIn("toolkit", inspect_tool["inputSchema"]["properties"]["kind"]["enum"])

    def test_mcp_stdio_roundtrip_status_and_toolkit_inspect(self):
        import os
        import threading
        repo_root = ROOT.parents[1]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
        from aiball3d.capability_index import query_capability_index

        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp)
            bridge = transport.Bridge()
            done = threading.Event()

            def custom_session_path(port):
                return fake_home / ".astra-blender-bridge" / f"session-{port}.json"

            with patch.object(transport, "session_path", custom_session_path):
                bridge.start(0)
                port = bridge.listener.getsockname()[1]
                # Rewrite discovery file under actual assigned ephemeral port.
                session_file = custom_session_path(port)
                session_file.parent.mkdir(parents=True, exist_ok=True)
                session_file.write_text(json.dumps({"port": port, "token": bridge.token}), encoding="utf-8")

                def dispatch(method, params):
                    if method == "status":
                        return {
                            "bridge": "AIBALL 3D",
                            "version": "0.1.0",
                            "connected": True,
                            "port": port,
                            "blender_version": "5.2.4",
                            "mode": "yolo",
                            "explicit_lock": True,
                            "effective_permissions": {"inspect": True, **dict.fromkeys(mcp.recovery.PERMISSIONS, False)},
                            "toolkit": {"status": "ok", "importable": True, "version": "0.1.0", "conflict": False},
                        }
                    if method == "inspect" and params.get("kind") == "toolkit":
                        return query_capability_index(
                            name=params.get("name"),
                            offset=params.get("offset", 0),
                            limit=params.get("limit", 20),
                        )
                    raise PermissionError("Unexpected call")

                def pump():
                    while not done.is_set():
                        bridge.poll(dispatch)
                        time.sleep(0.01)

                worker = threading.Thread(target=pump, daemon=True)
                worker.start()
                try:
                    env = os.environ.copy()
                    env["HOME"] = str(fake_home)
                    env["USERPROFILE"] = str(fake_home)
                    requests = [
                        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}},
                        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "astra_status", "arguments": {}}},
                        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "astra_inspect", "arguments": {"kind": "toolkit", "name": "mesh_audit"}}},
                    ]
                    requests.append({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "astra_recover"}})
                    proc = subprocess.run(
                        [sys.executable, "-S", "-B", str(ROOT / "mcp_server.py"), "--port", str(port),
                         "--enable-recovery", str(fake_home / "nonexistent-blender")],
                        input="".join(json.dumps(r) + "\n" for r in requests),
                        text=True,
                        capture_output=True,
                        env=env,
                        timeout=10,
                    )
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    responses = [json.loads(line) for line in proc.stdout.splitlines()]
                    self.assertEqual(len(responses), 4)
                    status_payload = json.loads(responses[1]["result"]["content"][0]["text"])
                    self.assertTrue(status_payload["ok"])
                    self.assertEqual(status_payload["result"]["bridge"], "AIBALL 3D")
                    self.assertEqual(status_payload["result"]["toolkit"]["version"], "0.1.0")
                    inspect_payload = json.loads(responses[2]["result"]["content"][0]["text"])
                    self.assertTrue(inspect_payload["ok"])
                    self.assertEqual(inspect_payload["result"]["item"]["module"], "aiball3d.mesh_audit")
                    recovered = json.loads(responses[3]["result"]["content"][0]["text"])
                    self.assertEqual(recovered, {**status_payload, "recovery": "reused"})
                finally:
                    done.set()
                    worker.join(timeout=2)
                    bridge.stop()

    def test_invalid_tool_does_not_contact_blender(self):
        class NoCalls:
            def call(self, *args):
                raise AssertionError("Must reject before transport")
        result = mcp.rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "params": {"name": "execute_python"}}, NoCalls())
        self.assertEqual(result["error"]["code"], -32602)

    def test_mode_changing_tools_not_exposed(self):
        class NoCalls:
            def call(self, *args):
                raise AssertionError("Must reject before transport")
        for tool_name in ("astra_set_mode", "astra_mode", "astra_yolo", "astra_unlock_yolo", "astra_lock"):
            with self.subTest(tool_name=tool_name):
                result = mcp.rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                  "params": {"name": tool_name, "arguments": {"mode": "yolo"}}}, NoCalls())
                self.assertEqual(result["error"]["code"], -32602)


if __name__ == "__main__":
    unittest.main()
