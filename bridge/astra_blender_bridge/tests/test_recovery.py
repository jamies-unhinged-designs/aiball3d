# SPDX-License-Identifier: GPL-3.0-or-later
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import mcp_server as mcp
import recovery


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="aiball recovery ")))
        self.enterContext(patch.object(Path, "home", return_value=folder))
        self.executable = folder / ("blender.exe" if sys.platform == "win32" else "blender")
        self.executable.touch(mode=0o700)
        self.listener = self.enterContext(socket.socket())
        self.listener.bind(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.client = mcp.BlenderClient(self.port, self.executable)
        self.addCleanup(self.client.close)
        self.session = folder / ".astra-blender-bridge" / f"session-{self.port}.json"
        self.running = self.enterContext(patch.object(recovery, "blender_running", return_value=False))
        self.popen = self.enterContext(patch.object(recovery.subprocess, "Popen"))
        self.popen.return_value.poll.return_value = None

    def assert_code(self, response, code):
        self.assertFalse(response["ok"], response)
        self.assertEqual(response["error"]["code"], code, response)
        return response["error"]["message"]

    def recover(self):
        response = mcp.rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                            "params": {"name": "astra_recover"}}, self.client)
        return json.loads(response["result"]["content"][0]["text"])

    def make_stale_session(self):
        self.session.parent.mkdir()
        self.session.write_text(json.dumps({"port": self.port, "pid": 1340, "token": "old"}), encoding="utf-8")

    def test_closed_and_running_without_session_are_distinct_and_status_stays_passive(self):
        self.assert_code(self.client.call("status", {}), "blender_not_running")
        self.running.return_value = True
        self.assert_code(self.client.call("status", {}), "missing_session")
        self.assert_code(self.recover(), "bridge_unavailable")
        self.popen.assert_not_called()

    def test_reuses_hands_free_bridge_that_comes_up_during_process_check(self):
        self.running.return_value = True
        missing = recovery.failure("missing_session", "Bridge is still starting.")
        live = {"ok": True, "result": {"connected": True, "mode": "yolo", "explicit_lock": False}}
        with (patch.object(self.client, "call", side_effect=[missing, live]),
              patch.object(recovery, "port_listening", side_effect=[False, True])):
            self.assertEqual(self.recover(), {**live, "recovery": "reused"})
        self.popen.assert_not_called()

    def test_reuses_bridge_when_listener_becomes_visible_before_discovery_file(self):
        live = {"ok": True, "result": {"connected": True, "mode": "yolo", "explicit_lock": False}}
        with patch.object(self.client, "call", side_effect=[recovery.port_conflict(self.port), live]):
            self.assertEqual(self.recover(), {**live, "recovery": "reused"})
        self.popen.assert_not_called()

    def test_stale_session_recovers_with_one_gui_launch(self):
        self.make_stale_session()
        self.assert_code(self.client.call("status", {}), "stale_session")
        live = {"ok": True, "result": {"connected": True, "mode": "ask"}}

        def launch(argv, **options):
            self.assertEqual(argv[:5], [str(self.executable), "--python", str(ROOT / "recovery.py"), "--", str(self.port)])
            self.assertNotIn("--background", argv)
            self.assertIsNone(options.get("shell"))
            Path(argv[-1]).write_text('{"ok": true}', encoding="utf-8")
            return self.popen.return_value

        stale = self.client.call("status", {})
        waking = recovery.failure("bridge_unresponsive", "GUI timer has not answered yet.")
        self.popen.side_effect = launch
        with patch.object(self.client, "call", side_effect=[stale, waking, live, live]) as status:
            self.assertEqual(self.recover(), {**live, "recovery": "launched"})
            self.assertEqual(self.recover(), {**live, "recovery": "reused"})
            self.assertTrue(all(call.args == ("status", {}) for call in status.call_args_list))
        self.popen.assert_called_once()
        self.assertTrue(self.session.exists())

    def test_foreign_listener_blocks_recovery_with_or_without_stale_file(self):
        self.listener.listen(8)
        self.assert_code(self.client.call("status", {}), "port_conflict")
        self.assert_code(self.recover(), "port_conflict")
        self.make_stale_session()
        self.assert_code(self.client.call("status", {}, timeout=0.02), "port_conflict")
        self.popen.assert_not_called()

    def test_wrong_installation_when_configured_binary_has_disappeared(self):
        self.executable.unlink()
        self.assert_code(self.recover(), "wrong_installation")
        self.popen.assert_not_called()

    def test_invalid_discovery_is_stale(self):
        self.session.parent.mkdir()
        self.session.write_text('[]', encoding="utf-8")
        self.assert_code(self.client.call("status", {}), "stale_session")

    def test_outcome_unknown_only_after_attempt_to_send_mutation(self):
        reply = self.client.call("edit", {})
        self.assertNotIn("UNKNOWN", self.assert_code(reply, "blender_not_running"))
        self.make_stale_session()
        self.listener.listen(2)
        reply = self.client.call("edit", {}, timeout=0.02)
        self.assertIn("UNKNOWN", self.assert_code(reply, "mutation_outcome_unknown"))

    def test_timeout_is_bounded_and_retry_does_not_launch_a_second_process(self):
        with patch.object(recovery, "STARTUP_SECONDS", 0.03):
            self.assert_code(self.recover(), "startup_timeout")
        self.assert_code(self.recover(), "bridge_unavailable")
        self.popen.assert_called_once()
        self.popen.return_value.terminate.assert_not_called()
        self.popen.return_value.kill.assert_not_called()

    def test_recovery_stops_after_early_exit_or_explicit_bootstrap_failure(self):
        self.popen.return_value.poll.return_value = 10
        self.assert_code(self.recover(), "blender_exited")

        def unsupported(argv, **options):
            result = recovery.failure("unsupported_blender", "Wrong version.")
            Path(argv[-1]).write_text(json.dumps(result), encoding="utf-8")
            return self.popen.return_value

        self.popen.side_effect = unsupported
        self.assert_code(self.recover(), "unsupported_blender")
        self.assertEqual(self.popen.call_count, 2)

    def test_process_query_failure_refuses_launch(self):
        self.running.side_effect = subprocess.TimeoutExpired("ps", 3)
        self.assert_code(self.recover(), "process_check_failed")
        self.popen.assert_not_called()

    def test_recovery_tool_rejects_arguments_and_is_absent_without_opt_in(self):
        request = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        plain = mcp.BlenderClient(self.port)
        self.assertNotIn(mcp.RECOVER_TOOL, mcp.rpc(request, plain)["result"]["tools"])
        self.assertIn(mcp.RECOVER_TOOL, mcp.rpc(request, self.client)["result"]["tools"])
        request.update(method="tools/call", params={"name": "astra_recover"})
        self.assertIn("error", mcp.rpc(request, plain))
        request["params"]["arguments"] = {"executable": "other"}
        self.assertIn("error", mcp.rpc(request, self.client))
        self.popen.assert_not_called()


class ProcessSurveyTests(unittest.TestCase):
    def test_windows_filters_blender_and_retries_a_slow_tasklist(self):
        output = '"blender.exe","8934","Console","1","910,000 K"\n'
        with (patch.object(recovery.sys, "platform", "win32"), patch.dict(os.environ, {"SystemRoot": r"C:\Windows"}),
              patch.object(recovery.subprocess, "run", side_effect=[
                  subprocess.TimeoutExpired("tasklist", 15), SimpleNamespace(stdout=output),
              ]) as run):
            self.assertTrue(recovery.blender_running(8934))
        self.assertEqual(run.call_count, 2)
        for call in run.call_args_list:
            self.assertEqual(call.args[0][1:], ["/FI", "IMAGENAME eq blender*", "/FO", "CSV", "/NH"])
            self.assertEqual(call.kwargs["timeout"], 15)

    def test_windows_filtered_tasklist_can_report_no_matches(self):
        output = "INFO: No tasks are running which match the specified criteria.\n"
        with (patch.object(recovery.sys, "platform", "win32"), patch.dict(os.environ, {"SystemRoot": r"C:\Windows"}),
              patch.object(recovery.subprocess, "run", return_value=SimpleNamespace(stdout=output))):
            self.assertFalse(recovery.blender_running())

    def test_windows_no_csv_rows_means_no_blender(self):
        for output in ("INFO: Es werden keine Aufgaben ausgeführt.\n", "INFO: 无运行的任务。\n", "\n"):
            with (self.subTest(output=output), patch.object(recovery.sys, "platform", "win32"),
                  patch.dict(os.environ, {"SystemRoot": r"C:\Windows"}),
                  patch.object(recovery.subprocess, "run", return_value=SimpleNamespace(stdout=output))):
                self.assertFalse(recovery.blender_running())

    def test_windows_repeated_timeout_refuses_recovery_with_tasklist_detail(self):
        with (patch.object(recovery.sys, "platform", "win32"), patch.dict(os.environ, {"SystemRoot": r"C:\Windows"}),
              patch.object(recovery, "port_listening", return_value=False),
              patch.object(recovery.subprocess, "run", side_effect=subprocess.TimeoutExpired("tasklist", 15)) as run):
            client = mcp.BlenderClient(8766, Path("blender.exe"))
            with patch.object(Path, "open", side_effect=FileNotFoundError):
                response = client.recovery.recover(client, "0.1.0")
        self.assertEqual(run.call_count, 2)
        self.assertEqual(response["error"]["code"], "process_check_failed")
        self.assertIn("Windows tasklist", response["error"]["message"])
        self.assertIn("two attempts", response["error"]["message"])

    def test_windows_port_probe_waits_for_winsock_to_report_refusal(self):
        with (patch.object(recovery.sys, "platform", "win32"),
              patch.object(recovery.socket, "create_connection", side_effect=ConnectionRefusedError) as connect):
            self.assertFalse(recovery.port_listening(8766))
        connect.assert_called_once_with(("127.0.0.1", 8766), timeout=3)

    def test_windows_process_names_and_pids(self):
        output = '"Search App.exe","432","Console","1","3,432 K"\n"BLENDER.EXE","8934","Console","1","910,000 K"\n'
        with (patch.object(recovery.sys, "platform", "win32"), patch.dict(os.environ, {"SystemRoot": r"C:\Windows"}),
              patch.object(recovery.subprocess, "run", return_value=SimpleNamespace(stdout=output))):
            self.assertTrue(recovery.blender_running())
            self.assertTrue(recovery.blender_running(8934))
            self.assertFalse(recovery.blender_running(432))

    def test_posix_ignores_zombies_and_recognizes_macos_binary_path(self):
        output = " 312 Z blender\n 22 S /Applications/Blender 5.3.app/Contents/MacOS/Blender\n 74 S blender-render-wrapper\n"
        with (patch.object(recovery.sys, "platform", "darwin"),
              patch.object(recovery.subprocess, "run", return_value=SimpleNamespace(stdout=output))):
            self.assertTrue(recovery.blender_running())
            self.assertFalse(recovery.blender_running(312))
            self.assertTrue(recovery.blender_running(22))
