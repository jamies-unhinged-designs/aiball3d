# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender 5.2 LTS / 5.3 integration tests for Astra Ask/YOLO mode and permission lifecycle."""
import errno
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import bpy
import addon_utils

ADDON_ROOT = Path(__file__).resolve().parents[1] / "addon"
if str(ADDON_ROOT) not in sys.path:
    sys.path.insert(0, str(ADDON_ROOT))


class _FakeOperatorProps:
    pass


class _FakeLayout:
    def __init__(self, parent=None):
        self.labels = []
        self.operators = []
        self.props = []
        self.children = []
        self.alert = False
        self.enabled = True
        self.parent = parent

    def _effective_alert(self):
        return self.alert or (self.parent._effective_alert() if self.parent else False)

    def _effective_enabled(self):
        return self.enabled and (self.parent._effective_enabled() if self.parent else True)

    def row(self, align=False):
        child = _FakeLayout(self)
        self.children.append(child)
        return child

    def column(self, align=False):
        child = _FakeLayout(self)
        self.children.append(child)
        return child

    def box(self):
        child = _FakeLayout(self)
        self.children.append(child)
        return child

    def separator(self):
        pass

    def label(self, text="", icon='NONE'):
        self.labels.append((text, icon, self._effective_alert()))

    def operator(self, bl_idname, text="", icon='NONE', depress=False):
        props = _FakeOperatorProps()
        self.operators.append((bl_idname, text, icon, depress, self._effective_enabled()))
        return props

    def prop(self, data, property_name, text="", expand=False):
        self.props.append((property_name, text, expand, self._effective_enabled()))

    def all_labels(self):
        out = list(self.labels)
        for child in self.children:
            out.extend(child.all_labels())
        return out

    def all_operators(self):
        out = list(self.operators)
        for child in self.children:
            out.extend(child.all_operators())
        return out

    def all_props(self):
        out = list(self.props)
        for child in self.children:
            out.extend(child.all_props())
        return out


class AstraAskYoloTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        addon_utils.disable("astra_blender_bridge", default_set=True)
        addon_utils.enable("astra_blender_bridge", default_set=True)
        import astra_blender_bridge as astra
        from astra_blender_bridge import api
        self.astra = astra
        self.api = api
        prefs = self.api.preferences()
        if prefs is not None:
            if prefs.mode != "ask":
                prefs.mode = "ask"
            if getattr(prefs, "port", self.api.DEFAULT_PORT) != self.api.DEFAULT_PORT:
                prefs.port = self.api.DEFAULT_PORT
        self.api.on_register()

    def tearDown(self):
        prefs = self.api.preferences()
        if prefs is not None:
            if prefs.mode != "ask":
                prefs.mode = "ask"
            if getattr(prefs, "port", self.api.DEFAULT_PORT) != self.api.DEFAULT_PORT:
                prefs.port = self.api.DEFAULT_PORT
        self.api.reset_session_lock()
        addon_utils.disable("astra_blender_bridge", default_set=True)

    def _assert_all_dev_perms(self, expected):
        perms = self.api.permissions()
        self.assertTrue(perms["inspect"])
        for key in self.api.PERMISSIONS:
            self.assertIs(perms[key], expected, f"{key} should be {expected}")

    def test_hands_free_new_file_and_permission_lifecycle(self):
        self.assertFalse(self.api.preferences().hands_free)
        astra = self.astra
        gui = SimpleNamespace(app=SimpleNamespace(background=False, timers=bpy.app.timers), context=bpy.context)
        port = 8771
        listener = object()

        def bind(_port):
            astra.bridge.listener = listener

        for hands_free in (False, True):
            for mode in ("ask", "yolo"):
                with (self.subTest(hands_free=hands_free, mode=mode), patch.object(astra, "bpy", gui),
                      patch.object(astra.bridge, "listener", None),
                      patch.object(astra.bridge, "start", side_effect=bind) as start):
                    prefs = self.api.preferences()
                    prefs.port = port
                    prefs.mode = mode
                    prefs.hands_free = hands_free
                    self.assertEqual(bpy.ops.wm.read_homefile(use_factory_startup=True, use_empty=True), {'FINISHED'})
                    if not hands_free:
                        start.assert_not_called()
                        self.assertEqual(bpy.ops.astra_bridge.start(), {'FINISHED'})
                    start.assert_called_once_with(port)
                    self.assertIs(astra.bridge.listener, listener)
                    self._assert_all_dev_perms(mode == "yolo")

                    if mode == "ask":
                        for key in self.api.PERMISSIONS:
                            setattr(bpy.context.window_manager, "astra_" + key, True)
                        self.assertFalse(bpy.ops.astra_bridge.unlock_yolo.poll())
                    self.assertEqual(bpy.ops.wm.read_homefile(use_factory_startup=True, use_empty=True), {'FINISHED'})
                    self.assertEqual(self.api.mode(), mode)
                    self._assert_all_dev_perms(mode == "yolo")
                    if mode == "ask":
                        bpy.context.window_manager.astra_edit_scene = True
                        self.assertTrue(self.api.permissions()["edit_scene"])
                    self.assertEqual(bpy.ops.astra_bridge.lock(), {'FINISHED'})
                    self._assert_all_dev_perms(False)
                    self.assertEqual(bpy.ops.wm.read_homefile(use_factory_startup=True, use_empty=True), {'FINISHED'})
                    self._assert_all_dev_perms(False)
                    self.assertIs(self.api.is_explicitly_locked(), mode == "yolo")
                    if mode == "yolo":
                        self.assertEqual(bpy.ops.astra_bridge.unlock_yolo(), {'FINISHED'})
                        self._assert_all_dev_perms(True)
                        self.assertFalse(self.api.is_explicitly_locked())
                    start.assert_called_once_with(port)
                    self.assertIs(astra.bridge.listener, listener)

    def test_hands_free_port_conflict_is_reported_in_statusbar(self):
        astra = self.astra
        prefs = self.api.preferences()
        prefs.hands_free = True
        prefs.mode = "yolo"
        gui = SimpleNamespace(app=SimpleNamespace(background=False), context=bpy.context)
        with (patch.object(astra, "bpy", gui),
              patch.object(astra.bridge, "start", side_effect=OSError(errno.EADDRINUSE, "in use"))):
            astra.on_load(None)
        layout = _FakeLayout()
        astra.draw_yolo_statusbar(SimpleNamespace(layout=layout), bpy.context)
        self.assertIn(("AIBALL 3D: Port 8766 is already in use", "ERROR", True), layout.all_labels())
        self.assertIn(("AIBALL 3D: YOLO (hands-free)", "ERROR", True), layout.all_labels())
        self.assertIsNone(astra.bridge.listener)

    def test_default_ask_mode_on_fresh_enable(self):
        prefs = self.api.preferences()
        self.assertIsNotNone(prefs)
        self.assertEqual(prefs.mode, "ask")
        self.assertEqual(self.api.mode(), "ask")
        self.assertFalse(self.api.is_explicitly_locked())
        self.assertFalse(self.api.is_yolo_active())
        self._assert_all_dev_perms(False)

        st = self.astra.status()
        self.assertEqual(st["mode"], "ask")
        self.assertFalse(st["explicit_lock"])
        self.assertTrue(st["locked"])
        self.assertFalse(st["development_enabled"])
        self.assertEqual(st["permissions"], st["effective_permissions"])
        with self.assertRaises(PermissionError):
            self.api.edit({"action": "create_cube"})
        with self.assertRaises(PermissionError):
            self.api.develop({"action": "python", "code": "result = 1"})

    def test_ask_mode_lifecycle_auto_locks_on_load_stop_register_and_lock(self):
        wm = bpy.context.window_manager
        wm.astra_edit_scene = True
        with patch.object(self.astra.bridge, "start"), patch.object(self.astra.bridge, "stop"):
            self.astra.start(8766)
            self.assertTrue(self.api.permissions()["edit_scene"])
            created = self.api.edit({"action": "create_cube", "name": "AskCube", "collection": "AskCol"})
            self.assertTrue(created["verified"])
            self.astra.stop()
        self._assert_all_dev_perms(False)

        for key in self.api.PERMISSIONS:
            setattr(wm, "astra_" + key, True)
        with tempfile.TemporaryDirectory() as td:
            blend_path = str(Path(td) / "ask_test.blend")
            bpy.ops.wm.save_as_mainfile(filepath=blend_path)
            for key in self.api.PERMISSIONS:
                setattr(wm, "astra_" + key, True)
            bpy.ops.wm.open_mainfile(filepath=blend_path)
        self._assert_all_dev_perms(False)

        wm = bpy.context.window_manager
        for key in self.api.PERMISSIONS:
            setattr(wm, "astra_" + key, True)
        bpy.ops.astra_bridge.lock()
        self._assert_all_dev_perms(False)

        for key in self.api.PERMISSIONS:
            setattr(wm, "astra_" + key, True)
        addon_utils.disable("astra_blender_bridge", default_set=True)
        addon_utils.enable("astra_blender_bridge", default_set=True)
        self._assert_all_dev_perms(False)

    def test_enable_yolo_unlocks_and_reports_warning(self):
        reports = []
        class _OpStub:
            mode = "yolo"
            def report(self, level, message):
                reports.append((set(level), message))

        res_direct = self.astra.ASTRA_OT_set_mode.execute(_OpStub(), bpy.context)
        self.assertEqual(res_direct, {'FINISHED'})
        self.assertIn(({'WARNING'}, self.api.YOLO_WARNING), reports)

        self.assertEqual(bpy.ops.astra_bridge.set_mode(mode='ask'), {'FINISHED'})
        res = bpy.ops.astra_bridge.set_mode(mode='yolo')
        self.assertEqual(res, {'FINISHED'})
        self.assertEqual(self.api.mode(), "yolo")
        self.assertTrue(self.api.is_yolo_active())
        self.assertFalse(self.api.is_explicitly_locked())
        self._assert_all_dev_perms(True)

        st = self.astra.status()
        self.assertEqual(st["mode"], "yolo")
        self.assertFalse(st["explicit_lock"])
        self.assertFalse(st["locked"])
        self.assertTrue(st["development_enabled"])
        self.assertEqual(st["effective_permissions"], st["permissions"])
        self.assertTrue(all(st["effective_permissions"].values()))

    def test_yolo_persists_across_file_load_stop_start_and_task_end(self):
        bpy.ops.astra_bridge.set_mode(mode='yolo')
        with tempfile.TemporaryDirectory() as td:
            blend_path = str(Path(td) / "yolo_test.blend")
            bpy.ops.wm.save_as_mainfile(filepath=blend_path)

            # Task execution does not lock in YOLO mode.
            res = self.api.develop({"action": "python", "code": "result = 42"})
            self.assertTrue(res["ok"])
            self.assertEqual(res["result"], 42)
            self._assert_all_dev_perms(True)

            # Idle tick and bridge stop/start do not lock in YOLO mode.
            with patch.object(self.astra.bridge, "start"), patch.object(self.astra.bridge, "stop"):
                self.astra.start(8766)
                self.astra.tick()
                self._assert_all_dev_perms(True)
                self.astra.stop()
                self._assert_all_dev_perms(True)
                self.astra.start(8766)
                self._assert_all_dev_perms(True)
                self.astra.stop()

            # File load does not lock in YOLO mode.
            bpy.ops.wm.open_mainfile(filepath=blend_path)
            self.assertEqual(self.api.mode(), "yolo")
            self.assertFalse(self.api.is_explicitly_locked())
            self._assert_all_dev_perms(True)

    def test_yolo_persists_across_blender_restart(self):
        with tempfile.TemporaryDirectory() as user_cfg:
            env = os.environ.copy()
            env["BLENDER_USER_CONFIG"] = user_cfg

            save_script = (
                "import sys, bpy, addon_utils\n"
                f"sys.path.insert(0, {str(ADDON_ROOT)!r})\n"
                "addon_utils.enable('astra_blender_bridge', default_set=True)\n"
                "bpy.ops.astra_bridge.set_mode(mode='yolo')\n"
                "bpy.ops.wm.save_userpref()\n"
            )
            r1 = subprocess.run([sys.executable, "-B", "-c", save_script], env=env,
                                capture_output=True, text=True, timeout=60)
            self.assertEqual(r1.returncode, 0, r1.stderr + "\n" + r1.stdout)

            load_script = (
                "import json, sys, bpy, addon_utils\n"
                f"sys.path.insert(0, {str(ADDON_ROOT)!r})\n"
                "bpy.ops.wm.read_userpref()\n"
                "addon_utils.enable('astra_blender_bridge', default_set=True)\n"
                "import astra_blender_bridge as astra\n"
                "print('ASTRA_RESTART_STATUS=' + json.dumps(astra.status()))\n"
            )
            r2 = subprocess.run([sys.executable, "-B", "-c", load_script], env=env,
                                capture_output=True, text=True, timeout=60)
            self.assertEqual(r2.returncode, 0, r2.stderr + "\n" + r2.stdout)
            lines = [ln for ln in r2.stdout.splitlines() if ln.startswith("ASTRA_RESTART_STATUS=")]
            self.assertEqual(len(lines), 1, r2.stdout)
            st = json.loads(lines[0].split("=", 1)[1])
            self.assertEqual(st["mode"], "yolo")
            self.assertFalse(st["explicit_lock"])
            self.assertFalse(st["locked"])
            self.assertTrue(st["development_enabled"])
            self.assertTrue(all(st["effective_permissions"].values()))

    def test_explicit_lock_in_yolo_survives_restart_and_file_change(self):
        bpy.ops.astra_bridge.set_mode(mode='yolo')
        self._assert_all_dev_perms(True)

        # User clicks Lock Bridge while in YOLO mode.
        bpy.ops.astra_bridge.lock()
        self.assertEqual(self.api.mode(), "yolo")
        self.assertTrue(self.api.is_explicitly_locked())
        self.assertFalse(self.api.is_yolo_active())
        self._assert_all_dev_perms(False)

        st = self.astra.status()
        self.assertEqual(st["mode"], "yolo")
        self.assertTrue(st["explicit_lock"])
        self.assertTrue(st["locked"])
        self.assertFalse(st["development_enabled"])
        for key in self.api.PERMISSIONS:
            self.assertFalse(st["effective_permissions"][key])
        diag = self.astra.dispatch("diagnostics", {})
        self.assertEqual(diag["mode"], "yolo")
        self.assertTrue(diag["explicit_lock"])
        self.assertTrue(diag["locked"])

        with self.assertRaises(PermissionError):
            self.api.edit({"action": "create_cube"})
        with self.assertRaises(PermissionError):
            self.api.develop({"action": "python", "code": "result = 1"})

        # Bridge stop and restart must NOT silently defeat user's Lock choice.
        with patch.object(self.astra.bridge, "start"), patch.object(self.astra.bridge, "stop"):
            self.astra.start(8766)
            self.assertTrue(self.api.is_explicitly_locked())
            self._assert_all_dev_perms(False)
            self.astra.stop()
            self.assertTrue(self.api.is_explicitly_locked())
            self._assert_all_dev_perms(False)
            self.astra.start(8766)
            self.assertTrue(self.api.is_explicitly_locked())
            self._assert_all_dev_perms(False)
            self.astra.stop()

        # Changing the .blend file must NOT silently defeat user's Lock choice.
        with tempfile.TemporaryDirectory() as td:
            blend_path = str(Path(td) / "locked_yolo.blend")
            bpy.ops.wm.save_as_mainfile(filepath=blend_path)
            bpy.ops.wm.open_mainfile(filepath=blend_path)
        self.assertEqual(self.api.mode(), "yolo")
        self.assertTrue(self.api.is_explicitly_locked())
        self._assert_all_dev_perms(False)

        # Explicit UI unlock restores YOLO.
        self.assertTrue(bpy.ops.astra_bridge.unlock_yolo.poll())
        bpy.ops.astra_bridge.unlock_yolo()
        self.assertFalse(self.api.is_explicitly_locked())
        self.assertTrue(self.api.is_yolo_active())
        self._assert_all_dev_perms(True)

        # Re-lock, then unlock by selecting YOLO explicitly; then switch back to Ask.
        bpy.ops.astra_bridge.lock()
        self.assertTrue(self.api.is_explicitly_locked())
        bpy.ops.astra_bridge.set_mode(mode='yolo')
        self.assertFalse(self.api.is_explicitly_locked())
        self._assert_all_dev_perms(True)

        bpy.ops.astra_bridge.lock()
        bpy.ops.astra_bridge.set_mode(mode='ask')
        self.assertEqual(self.api.mode(), "ask")
        self.assertFalse(self.api.is_explicitly_locked())
        self._assert_all_dev_perms(False)

    def test_remote_mode_change_requests_rejected(self):
        bpy.ops.astra_bridge.set_mode(mode='yolo')

        for bad_method in ("set_mode", "mode", "yolo", "unlock", "lock", "preferences"):
            with self.subTest(bad_method=bad_method):
                with self.assertRaises(PermissionError):
                    self.astra.dispatch(bad_method, {"mode": "ask"})

        for read_method in ("status", "diagnostics"):
            with self.subTest(read_method=read_method):
                with self.assertRaises(ValueError):
                    self.astra.dispatch(read_method, {"mode": "ask"})

        with self.assertRaises(ValueError):
            self.astra.dispatch("edit", {"action": "set_mode", "mode": "ask"})

        with self.assertRaises(ValueError):
            self.astra.dispatch("develop", {"action": "set_mode", "mode": "ask"})

        res = self.astra.dispatch("develop", {"action": "set_mode"})
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"]["type"], "ValueError")

        for op_name in ("astra_bridge.set_mode", "astra_bridge.unlock_yolo", "astra_bridge.lock"):
            with self.subTest(op_name=op_name):
                res_exec = self.astra.dispatch("develop", {
                    "action": "operator", "operator": op_name,
                    "kwargs": {"mode": "ask"} if op_name == "astra_bridge.set_mode" else {},
                })
                self.assertFalse(res_exec["ok"])
                self.assertEqual(res_exec["error"]["type"], "PermissionError")

                res_poll = self.astra.dispatch("develop", {
                    "action": "operator_poll", "operator": op_name,
                })
                self.assertFalse(res_poll["ok"])
                self.assertEqual(res_poll["error"]["type"], "PermissionError")

        reload_res = self.astra.dispatch("develop", {"action": "reload_addon", "module": "astra_blender_bridge"})
        self.assertFalse(reload_res["ok"])
        self.assertEqual(reload_res["error"]["type"], "PermissionError")
        self.assertEqual(self.api.mode(), "yolo")

    def test_ui_registration_statusbar_and_draw_warnings(self):
        for cls in self.astra.CLASSES:
            self.assertTrue(cls.is_registered, f"Class not registered: {cls.__name__}")
        draw_funcs = getattr(bpy.types.STATUSBAR_HT_header.draw, "_draw_funcs", [])
        self.assertIn(self.astra.draw_yolo_statusbar, draw_funcs)

        class _PanelStub:
            def __init__(self, mode="ask"):
                self.layout = _FakeLayout()
                self.mode = mode

        # 1. Ask mode draw
        panel = _PanelStub()
        self.assertEqual(self.astra.ASTRA_PT_connection.bl_label, "AIBALL 3D")
        self.assertEqual(self.astra.ASTRA_PT_connection.bl_category, "AIBALL 3D")
        self.astra.ASTRA_PT_connection.draw(panel, bpy.context)
        labels = [text for text, _icon, _alert in panel.layout.all_labels()]
        self.assertNotIn("AIBALL 3D: YOLO", labels)
        ops = [name for name, *_rest in panel.layout.all_operators()]
        self.assertIn("astra_bridge.set_mode", ops)
        self.assertIn("astra_bridge.lock", ops)
        sb = _PanelStub()
        self.astra.draw_yolo_statusbar(sb, bpy.context)
        self.assertEqual(sb.layout.all_labels(), [])

        # 2. Active YOLO mode draw (panel, preferences, statusbar callback)
        bpy.ops.astra_bridge.set_mode(mode='yolo')
        panel_yolo = _PanelStub()
        self.astra.ASTRA_PT_connection.draw(panel_yolo, bpy.context)
        yolo_labels = panel_yolo.layout.all_labels()
        self.assertIn(("AIBALL 3D: YOLO", 'ERROR', True), yolo_labels)
        self.assertTrue(any("Any connected agent can run Python" in text for text, _i, _a in yolo_labels))
        perm_props = [p for p in panel_yolo.layout.all_props() if p[0].startswith("astra_edit")]
        self.assertTrue(perm_props and not perm_props[0][3])

        prefs = self.api.preferences()
        prefs_stub = _PanelStub(mode=prefs.mode)
        prefs_stub.port = prefs.port
        self.astra.ASTRA_AP_preferences.draw(prefs_stub, bpy.context)
        self.assertIn(("AIBALL 3D: YOLO", 'ERROR', True), prefs_stub.layout.all_labels())
        self.assertIn((self.api.YOLO_WARNING, 'NONE', True), prefs_stub.layout.all_labels())

        sb_yolo = _PanelStub()
        self.astra.draw_yolo_statusbar(sb_yolo, bpy.context)
        self.assertIn(("AIBALL 3D: YOLO", 'ERROR', True), sb_yolo.layout.all_labels())

        # 3. Explicitly locked YOLO mode draw
        bpy.ops.astra_bridge.lock()
        panel_locked = _PanelStub()
        self.astra.ASTRA_PT_connection.draw(panel_locked, bpy.context)
        locked_labels = [text for text, _i, _a in panel_locked.layout.all_labels()]
        self.assertIn("YOLO mode is LOCKED by user", locked_labels)
        self.assertNotIn("AIBALL 3D: YOLO", locked_labels)
        locked_ops = [name for name, *_rest in panel_locked.layout.all_operators()]
        self.assertIn("astra_bridge.unlock_yolo", locked_ops)
        self.assertIn("astra_bridge.lock", locked_ops)
        sb_locked = _PanelStub()
        self.astra.draw_yolo_statusbar(sb_locked, bpy.context)
        self.assertEqual(sb_locked.layout.all_labels(), [])

        # Verify unregister cleans up classes and statusbar callback.
        classes = tuple(self.astra.CLASSES)
        statusbar_fn = self.astra.draw_yolo_statusbar
        prefs.mode = "ask"
        addon_utils.disable("astra_blender_bridge", default_set=True)
        for cls in classes:
            self.assertFalse(cls.is_registered, f"Stale class {cls.__name__}")
        draw_funcs_after = getattr(bpy.types.STATUSBAR_HT_header.draw, "_draw_funcs", [])
        self.assertNotIn(statusbar_fn, draw_funcs_after)
        addon_utils.enable("astra_blender_bridge", default_set=True)

    def test_port_persists_across_file_load_and_restart(self):
        prefs = self.api.preferences()
        self.assertIsNotNone(prefs)
        self.assertEqual(prefs.port, 8766)
        prefs.port = 8769
        self.assertEqual(self.api.configured_port(), 8769)
        self.assertEqual(self.astra.status()["port"], 8769)

        with tempfile.TemporaryDirectory() as td:
            blend_path = str(Path(td) / "port_test.blend")
            bpy.ops.wm.save_as_mainfile(filepath=blend_path)
            bpy.ops.wm.open_mainfile(filepath=blend_path)
        self.assertEqual(self.api.preferences().port, 8769)
        self.assertEqual(self.api.configured_port(), 8769)

        with patch.object(self.astra.bridge, "start") as mock_start, patch.object(self.astra.bridge, "stop"):
            bpy.ops.astra_bridge.start()
            mock_start.assert_called_once_with(8769)
            self.astra.stop()

        with tempfile.TemporaryDirectory() as user_cfg:
            env = os.environ.copy()
            env["BLENDER_USER_CONFIG"] = user_cfg

            save_script = (
                "import sys, bpy, addon_utils\n"
                f"sys.path.insert(0, {str(ADDON_ROOT)!r})\n"
                "addon_utils.enable('astra_blender_bridge', default_set=True)\n"
                "bpy.context.preferences.addons['astra_blender_bridge'].preferences.port = 8770\n"
                "bpy.ops.wm.save_userpref()\n"
            )
            r1 = subprocess.run([sys.executable, "-B", "-c", save_script], env=env,
                                capture_output=True, text=True, timeout=60)
            self.assertEqual(r1.returncode, 0, r1.stderr + "\n" + r1.stdout)

            load_script = (
                "import json, sys, bpy, addon_utils\n"
                f"sys.path.insert(0, {str(ADDON_ROOT)!r})\n"
                "bpy.ops.wm.read_userpref()\n"
                "addon_utils.enable('astra_blender_bridge', default_set=True)\n"
                "import astra_blender_bridge as astra\n"
                "print('ASTRA_PORT_STATUS=' + json.dumps(astra.status()))\n"
            )
            r2 = subprocess.run([sys.executable, "-B", "-c", load_script], env=env,
                                capture_output=True, text=True, timeout=60)
            self.assertEqual(r2.returncode, 0, r2.stderr + "\n" + r2.stdout)
            lines = [ln for ln in r2.stdout.splitlines() if ln.startswith("ASTRA_PORT_STATUS=")]
            self.assertEqual(len(lines), 1, r2.stdout)
            st = json.loads(lines[0].split("=", 1)[1])
            self.assertEqual(st["port"], 8770)

    def test_status_branding_and_toolkit_inspection(self):
        st = self.astra.status()
        self.assertEqual(st["bridge"], "AIBALL 3D")
        self.assertEqual(st["version"], "0.1.0")
        self.assertEqual(st["engine"], "Astra Blender Bridge")
        self.assertIn("toolkit", st)

        tk_res = self.astra.dispatch("inspect", {"kind": "toolkit"})
        self.assertEqual(tk_res["sections"], ["tools", "skills", "prompts"])
        self.assertTrue(tk_res["items"])

        s6_res = self.astra.dispatch("inspect", {"kind": "toolkit", "name": "S6"})
        self.assertEqual(s6_res["item"]["id"], "astra-operations")


if __name__ == "__main__":
    result = unittest.main(verbosity=2, exit=False)
    raise SystemExit(0 if result.result.wasSuccessful() else 1)
