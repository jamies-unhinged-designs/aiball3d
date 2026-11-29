# SPDX-License-Identifier: GPL-3.0-or-later
"""AIBALL 3D Blender add-on and live MCP bridge (Astra engine)."""
import errno

import bpy
from bpy.props import IntProperty, BoolProperty, EnumProperty
from bpy.app.handlers import persistent
from .transport import Bridge
from . import api

bl_info = {
    "name": "AIBALL 3D",
    "author": "AIBALL 3D contributors",
    "version": (0, 1, 0),
    "blender": (5, 2, 0),
    "location": "View3D > Sidebar > AIBALL 3D",
    "category": "System",
    "description": "AIBALL 3D verification toolkit, workflow skills, and live MCP bridge (Astra engine)",
}

bridge = Bridge()
_auto_start_error = ""


def _tag_redraw():
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    for window in wm.windows:
        screen = getattr(window, "screen", None)
        if screen is None:
            continue
        for area in screen.areas:
            area.tag_redraw()


def _on_mode_property_update(self, _context):
    api.on_mode_change(self.mode)
    bridge.record(f"mode: {self.mode}", True)
    _tag_redraw()


def _on_port_property_update(self, context):
    wm = getattr(context, "window_manager", None) if context else getattr(bpy.context, "window_manager", None)
    if wm is not None and hasattr(wm, "astra_bridge_port"):
        if wm.astra_bridge_port != self.port:
            wm.astra_bridge_port = self.port
    bridge.record(f"port: {self.port}", True)
    _tag_redraw()


def _detected_mcp_server():
    bundled = api.ADDON_DIR / "mcp_server.py"
    if bundled.is_file():
        return bundled
    if len(api.ADDON_DIR.parents) >= 2:
        repo_mcp = api.ADDON_DIR.parents[1] / "mcp_server.py"
        if repo_mcp.is_file():
            return repo_mcp
    return None


def status():
    perms = api.permissions()
    current_mode = api.mode()
    explicit_lock = api.is_explicitly_locked()
    dev_enabled = all(perms.get(key, False) for key in api.PERMISSIONS)
    any_dev = any(perms.get(key, False) for key in api.PERMISSIONS)
    tk = api.toolkit_status()
    mcp_path = _detected_mcp_server()
    return {
        "bridge": "AIBALL 3D",
        "version": "0.1.0",
        "engine": "Astra Blender Bridge",
        "engine_version": "0.2.0",
        "connected": True,
        "blender_version": bpy.app.version_string,
        "port": bridge.port if bridge.listener else api.configured_port(),
        "mode": current_mode,
        "explicit_lock": explicit_lock,
        "locked": not any_dev,
        "development_enabled": dev_enabled,
        "permissions": perms,
        "effective_permissions": dict(perms),
        "stage": "inspection_and_development",
        "mcp_server": str(mcp_path) if mcp_path is not None else None,
        "toolkit": tk,
    }


def dispatch(method, params):
    if method in {"status", "diagnostics"} and params:
        raise ValueError("Status and diagnostics accept no arguments")
    if method == "status":
        return status()
    if method == "diagnostics":
        perms = api.permissions()
        return {
            "events": list(bridge.events),
            "last_error": bridge.last_error,
            "mode": api.mode(),
            "explicit_lock": api.is_explicitly_locked(),
            "locked": not any(perms.get(key, False) for key in api.PERMISSIONS),
            "permissions": perms,
            "port": bridge.port if bridge.listener else api.configured_port(),
            "toolkit": api.toolkit_status(),
        }
    if method == "inspect":
        return api.inspect(params)
    if method == "edit":
        return api.edit(params)
    if method == "develop":
        return api.develop(params)
    raise PermissionError("Unknown AIBALL 3D bridge operation")


def tick():
    if bridge.listener is None:
        return None
    bridge.poll(dispatch)
    return 0.1


def start(port):
    global _auto_start_error
    bridge.start(port)
    try:
        if not bpy.app.timers.is_registered(tick):
            bpy.app.timers.register(tick, first_interval=0.1, persistent=True)
    except Exception:
        bridge.stop()
        raise
    api.on_start()
    _auto_start_error = ""
    _tag_redraw()


def stop():
    global _auto_start_error
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    bridge.stop()
    api.on_stop()
    _auto_start_error = ""
    _tag_redraw()


def _auto_start():
    global _auto_start_error
    if bpy.app.background or not api.hands_free() or bridge.listener is not None:
        return
    port = api.configured_port()
    try:
        start(port)
    except OSError as exc:
        _auto_start_error = (f"AIBALL 3D: Port {port} is already in use"
                             if exc.errno in (errno.EADDRINUSE, 10048)
                             else f"AIBALL 3D: Could not start bridge on port {port}")
        bridge.record("automatic start", False, str(exc))
        _tag_redraw()


@persistent
def on_load(_):
    api.on_load()
    _auto_start()
    _tag_redraw()


def draw_yolo_statusbar(self, _context):
    hands_free = api.hands_free()
    if hands_free and _auto_start_error:
        row = self.layout.row(align=True)
        row.alert = True
        row.label(text=_auto_start_error, icon='ERROR')
    if api.is_yolo_active():
        row = self.layout.row(align=True)
        row.alert = True
        text = "AIBALL 3D: YOLO (hands-free)" if hands_free else "AIBALL 3D: YOLO"
        row.label(text=text, icon='ERROR')


class ASTRA_AP_preferences(bpy.types.AddonPreferences):
    bl_idname = __package__ or "astra_blender_bridge"

    port: IntProperty(
        name="Bridge Port",
        default=api.DEFAULT_PORT,
        min=1024,
        max=65535,
        description="Loopback TCP port (127.0.0.1) for the AIBALL 3D MCP bridge",
        update=_on_port_property_update,
    )

    mode: EnumProperty(
        name="Permission Mode",
        items=[
            ("ask", "Ask", "Require manual permission switches; auto-lock on registration, file load, and stop"),
            ("yolo", "YOLO", "Keep development permissions unlocked until explicitly locked by the user"),
        ],
        default="ask",
        description="Controls whether development permissions auto-lock (Ask) or remain unlocked (YOLO)",
        update=_on_mode_property_update,
    )

    hands_free: BoolProperty(
        name="Hands-free (trusted machine)",
        default=False,
        description="Start the bridge automatically. With YOLO, local agents can edit Blender without a click",
        update=lambda self, context: _tag_redraw(),
    )

    def draw(self, context):
        layout = self.layout
        layout.label(text="Bridge Connection")
        port_row = layout.row(align=True)
        port_row.enabled = (bridge.listener is None)
        port_row.prop(self, "port")
        if bridge.listener is not None:
            layout.label(text=f"Listening on 127.0.0.1:{bridge.port} (Stop Bridge to change port)")
        layout.prop(self, "hands_free")

        layout.separator()
        layout.label(text="Permission Mode")
        row = layout.row(align=True)
        row.prop(self, "mode", expand=True)
        if self.mode == "yolo":
            box = layout.box()
            box.alert = True
            box.label(text="AIBALL 3D: YOLO", icon='ERROR')
            box.label(text=api.YOLO_WARNING)

        mcp_path = _detected_mcp_server()
        tk = api.toolkit_status()
        layout.separator()
        layout.label(text=f"Toolkit: aiball3d {tk.get('version') or 'unavailable'} ({tk.get('status')})")
        if mcp_path is not None:
            layout.label(text=f"MCP Adapter: {mcp_path}")


class ASTRA_OT_set_mode(bpy.types.Operator):
    bl_idname = "astra_bridge.set_mode"
    bl_label = "Set AIBALL 3D Permission Mode"
    bl_description = "Switch AIBALL 3D between Ask (auto-lock) and YOLO (unlocked until Lock Bridge)"
    bl_options = {'INTERNAL'}

    mode: EnumProperty(
        name="Mode",
        items=[
            ("ask", "Ask", "Auto-lock on registration, file load, and bridge stop"),
            ("yolo", "YOLO", "Keep development permissions unlocked unless explicitly locked"),
        ],
        default="ask",
    )

    def execute(self, context):
        prefs = api.preferences(context)
        if prefs is None:
            self.report({'ERROR'}, "Enable AIBALL 3D in Preferences > Add-ons to change mode.")
            return {'CANCELLED'}
        if prefs.mode != self.mode:
            prefs.mode = self.mode
        else:
            api.on_mode_change(self.mode)
            bridge.record(f"mode: {self.mode}", True)
            _tag_redraw()
        if self.mode == "yolo":
            self.report({'WARNING'}, api.YOLO_WARNING)
        else:
            self.report({'INFO'}, "AIBALL 3D set to Ask mode; development permissions locked.")
        return {'FINISHED'}


class ASTRA_OT_unlock_yolo(bpy.types.Operator):
    bl_idname = "astra_bridge.unlock_yolo"
    bl_label = "Unlock YOLO"
    bl_description = "Resume YOLO permissions after an explicit Lock Bridge"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return api.mode(context) == "yolo" and api.is_explicitly_locked()

    def execute(self, context):
        try:
            api.unlock_yolo()
        except PermissionError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        bridge.record("yolo unlocked", True)
        self.report({'WARNING'}, api.YOLO_WARNING)
        _tag_redraw()
        return {'FINISHED'}


class ASTRA_OT_lock(bpy.types.Operator):
    bl_idname = "astra_bridge.lock"
    bl_label = "Lock Bridge"
    bl_description = "Immediately disable editing, Python, deletion and file operations"

    def execute(self, context):
        api.lock()
        bridge.record("bridge locked", True)
        _tag_redraw()
        return {'FINISHED'}


class ASTRA_OT_start(bpy.types.Operator):
    bl_idname = "astra_bridge.start"
    bl_label = "Start Bridge"

    def execute(self, context):
        try:
            start(api.configured_port(context))
        except Exception as exc:
            bridge.record("start", False, str(exc))
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class ASTRA_OT_stop(bpy.types.Operator):
    bl_idname = "astra_bridge.stop"
    bl_label = "Stop Bridge"

    def execute(self, context):
        stop()
        return {'FINISHED'}


class ASTRA_OT_test(bpy.types.Operator):
    bl_idname = "astra_bridge.test"
    bl_label = "Test Connection"

    def execute(self, context):
        if bridge.listener is None:
            self.report({'WARNING'}, "AIBALL 3D bridge is stopped. Click Start Bridge.")
        elif bridge.connected:
            self.report({'INFO'}, "Authenticated AIBALL 3D MCP adapter connected")
        else:
            self.report({'INFO'}, "Listening. Ask your AI client: Is AIBALL 3D connected?")
        return {'FINISHED'}


class ASTRA_PT_connection(bpy.types.Panel):
    bl_label = "AIBALL 3D"
    bl_idname = "ASTRA_PT_connection"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "AIBALL 3D"

    def draw(self, context):
        layout = self.layout
        prefs = api.preferences(context)
        layout.label(text="Connection")
        layout.label(text="CONNECTED" if bridge.connected else "DISCONNECTED",
                     icon='CHECKMARK' if bridge.connected else 'CANCEL')
        if bridge.listener:
            layout.label(text=f"Listening: 127.0.0.1:{bridge.port}")
            layout.operator("astra_bridge.stop")
        else:
            if prefs is not None:
                layout.prop(prefs, "port", text="Port")
            else:
                layout.prop(context.window_manager, "astra_bridge_port", text="Port")
            layout.operator("astra_bridge.start")
        layout.operator("astra_bridge.test")
        if prefs is not None:
            layout.prop(prefs, "hands_free")
        layout.separator()

        current_mode = api.mode(context)
        explicit_lock = api.is_explicitly_locked()
        layout.label(text="Permission Mode")
        mode_row = layout.row(align=True)
        mode_row.enabled = (prefs is not None)
        op_ask = mode_row.operator("astra_bridge.set_mode", text="Ask", depress=(current_mode == "ask"))
        op_ask.mode = "ask"
        op_yolo = mode_row.operator("astra_bridge.set_mode", text="YOLO", depress=(current_mode == "yolo"))
        op_yolo.mode = "yolo"
        if prefs is None:
            layout.label(text="Enable add-on in Preferences to persist mode & port")
        elif current_mode == "yolo":
            if explicit_lock:
                box = layout.box()
                box.label(text="YOLO mode is LOCKED by user", icon='LOCKED')
                box.operator("astra_bridge.unlock_yolo", icon='UNLOCKED')
            else:
                box = layout.box()
                box.alert = True
                box.label(text="AIBALL 3D: YOLO", icon='ERROR')
                box.label(text="Any connected agent can run Python")
                box.label(text="with your user privileges.")

        layout.separator()
        layout.label(text="Permissions")
        layout.label(text="Live inspection available", icon='VIEWZOOM')
        wm = context.window_manager
        perms_col = layout.column()
        perms_col.enabled = (current_mode == "ask")
        for key, label in (("edit_scene", "Edit Scene"), ("python", "Python"),
                           ("delete", "Delete"), ("file_operations", "File Operations")):
            perms_col.prop(wm, "astra_" + key, text=label)
        layout.operator("astra_bridge.lock", icon='LOCKED')
        if current_mode == "ask":
            layout.label(text="Testing code requires all four locks open")
        elif explicit_lock:
            layout.label(text="Locked until you unlock YOLO or switch to Ask")
        else:
            layout.label(text="YOLO keeps all four locks open until Lock Bridge")
        layout.label(text="Trusted code has full Blender/Python access")
        layout.label(text="AIBALL 3D 0.1.0")
        tk = api.toolkit_status()
        if tk.get("conflict"):
            box = layout.box()
            box.alert = True
            box.label(text="Toolkit conflict detected; check status", icon='ERROR')
        if bridge.events:
            event = bridge.events[-1]
            layout.label(text="Last Action: " + event["action"])
            layout.label(text="Last Result: " + ("Success" if event["ok"] else "Failed"))
        if bridge.last_error:
            layout.label(text="Last Error: " + bridge.last_error[:70], icon='ERROR')


CLASSES = (
    ASTRA_AP_preferences,
    ASTRA_OT_set_mode,
    ASTRA_OT_unlock_yolo,
    ASTRA_OT_start,
    ASTRA_OT_stop,
    ASTRA_OT_test,
    ASTRA_OT_lock,
    ASTRA_PT_connection,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.astra_bridge_port = IntProperty(
        name="Port", default=api.DEFAULT_PORT, min=1024, max=65535)
    for key in api.PERMISSIONS:
        setattr(bpy.types.WindowManager, "astra_" + key, BoolProperty(
            name=key.replace('_', ' ').title(), default=False, options={'SKIP_SAVE'},
            description="Trusted development code requires all four permissions and has unrestricted access"))
    api.ensure_toolkit_registered()
    api.on_register()
    if on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(on_load)
    if hasattr(bpy.types, "STATUSBAR_HT_header"):
        bpy.types.STATUSBAR_HT_header.append(draw_yolo_statusbar)
    if not bpy.app.background and api.hands_free():
        # Add-on registration can run with a restricted Blender context.
        bpy.app.timers.register(_auto_start, first_interval=0, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_auto_start):
        bpy.app.timers.unregister(_auto_start)
    if hasattr(bpy.types, "STATUSBAR_HT_header"):
        try:
            bpy.types.STATUSBAR_HT_header.remove(draw_yolo_statusbar)
        except ValueError:
            pass
    stop()
    api.reset_session_lock()
    api.unregister_toolkit()
    if on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(on_load)
    for key in api.PERMISSIONS:
        if hasattr(bpy.types.WindowManager, "astra_" + key):
            delattr(bpy.types.WindowManager, "astra_" + key)
    if hasattr(bpy.types.WindowManager, "astra_bridge_port"):
        del bpy.types.WindowManager.astra_bridge_port
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
