# SPDX-License-Identifier: GPL-3.0-or-later
"""Live inspection and explicitly trusted development operations. Main thread only."""
import ast
import contextlib
import importlib
import importlib.util
import io
import json
import math
from pathlib import Path
import re
import sys
import traceback
from itertools import islice

import bpy

ADDON_ID = __package__ or "astra_blender_bridge"
ADDON_DIR = Path(__file__).resolve().parent
DEFAULT_PORT = 8766
PERMISSIONS = ("edit_scene", "python", "delete", "file_operations")
VALID_MODES = ("ask", "yolo")
YOLO_WARNING = "AIBALL 3D YOLO: any connected agent can run Python with your user privileges."

# Session-scoped explicit Lock flag for YOLO mode. Persists across file loads
# and bridge Stop/Start within a Blender session so neither silently defeats an
# explicit user Lock; cleared on UI unlock, mode switch, or add-on unregister.
_explicit_lock = False
_added_sys_path = None


def preferences(context=None):
    ctx = context or bpy.context
    prefs_container = getattr(ctx, "preferences", None)
    if prefs_container is None:
        return None
    addon = prefs_container.addons.get(ADDON_ID)
    if addon is None:
        return None
    return addon.preferences


def configured_port(context=None):
    prefs = preferences(context)
    if prefs is not None:
        value = getattr(prefs, "port", DEFAULT_PORT)
        if type(value) is int and 1024 <= value <= 65535:
            return value
    ctx = context or bpy.context
    wm = getattr(ctx, "window_manager", None)
    if wm is not None and hasattr(wm, "astra_bridge_port"):
        value = getattr(wm, "astra_bridge_port", DEFAULT_PORT)
        if type(value) is int and 1024 <= value <= 65535:
            return value
    return DEFAULT_PORT


def _read_version_ast(init_file):
    try:
        tree = ast.parse(init_file.read_text(encoding="utf-8"), filename=str(init_file))
    except (OSError, SyntaxError, UnicodeError):
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__version__":
                    if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                        return node.value.value
    return None


def _bundled_root():
    if (ADDON_DIR / "aiball3d" / "__init__.py").is_file():
        return ADDON_DIR
    return None


def _scan_sys_path_aiball3d(exclude_root=None):
    excluded = exclude_root.resolve() if exclude_root is not None else None
    found = []
    seen = set()
    for raw in sys.path:
        if not isinstance(raw, str) or not raw:
            continue
        try:
            entry = Path(raw).resolve()
        except OSError:
            continue
        if not entry.is_dir() or (excluded is not None and entry == excluded):
            continue
        for candidate in (entry / "aiball3d" / "__init__.py", entry / "aiball3d.py"):
            if candidate.is_file():
                resolved_file = candidate.resolve()
                if resolved_file not in seen:
                    seen.add(resolved_file)
                    found.append({
                        "root": str(entry),
                        "file": str(resolved_file),
                        "version": _read_version_ast(resolved_file),
                    })
                break
        if len(found) >= 8:
            break
    return found


def ensure_toolkit_registered():
    global _added_sys_path
    bundled_root = _bundled_root()
    if bundled_root is not None and "aiball3d" not in sys.modules:
        root_str = str(bundled_root)
        if root_str not in sys.path:
            sys.path.insert(0, root_str)
            _added_sys_path = root_str
        elif sys.path[0] != root_str:
            sys.path.insert(0, root_str)
            _added_sys_path = root_str
        try:
            importlib.import_module("aiball3d")
        except Exception:
            pass
    elif bundled_root is None and "aiball3d" not in sys.modules:
        try:
            if importlib.util.find_spec("aiball3d") is not None:
                importlib.import_module("aiball3d")
        except Exception:
            pass
    return toolkit_status()


def unregister_toolkit():
    global _added_sys_path
    bundled_root = _bundled_root()
    if _added_sys_path is not None:
        while _added_sys_path in sys.path:
            sys.path.remove(_added_sys_path)
        _added_sys_path = None
    if bundled_root is not None:
        bundled_pkg_dir = (bundled_root / "aiball3d").resolve()
        mod = sys.modules.get("aiball3d")
        mod_file = getattr(mod, "__file__", None) if mod is not None else None
        if mod_file:
            try:
                if Path(mod_file).resolve().is_relative_to(bundled_pkg_dir):
                    for key in [k for k in sys.modules if k == "aiball3d" or k.startswith("aiball3d.")]:
                        sys.modules.pop(key, None)
            except OSError:
                pass


def toolkit_status():
    bundled_root = _bundled_root()
    bundled_init = (bundled_root / "aiball3d" / "__init__.py").resolve() if bundled_root else None
    bundled_version = _read_version_ast(bundled_init) if bundled_init else None
    duplicates = _scan_sys_path_aiball3d(exclude_root=bundled_root)

    mod = sys.modules.get("aiball3d")
    if mod is None:
        try:
            if importlib.util.find_spec("aiball3d") is not None:
                mod = importlib.import_module("aiball3d")
        except Exception:
            mod = None

    loaded_file = getattr(mod, "__file__", None) if mod is not None else None
    loaded_version = getattr(mod, "__version__", None) if mod is not None else None
    loaded_resolved = None
    if loaded_file:
        try:
            loaded_resolved = Path(loaded_file).resolve()
        except OSError:
            loaded_resolved = None

    package_root = None
    if loaded_resolved is not None:
        package_root = str(loaded_resolved.parent.parent if loaded_resolved.name == "__init__.py" else loaded_resolved.parent)
    elif bundled_root is not None:
        package_root = str(bundled_root)

    conflict = False
    conflict_reason = None
    if bundled_init is not None:
        if mod is None:
            status_val = "unavailable"
            conflict_reason = "Bundled aiball3d package could not be imported"
        elif loaded_resolved != bundled_init:
            status_val = "conflict"
            conflict = True
            conflict_reason = (
                f"aiball3d already imported from {loaded_file or '<unknown>'} "
                f"(version {loaded_version}) instead of bundled {bundled_init} (version {bundled_version})"
            )
        elif duplicates:
            status_val = "shadowed_duplicate"
        else:
            status_val = "ok"
    else:
        if mod is None:
            status_val = "unavailable"
        else:
            other_dups = [d for d in duplicates if loaded_resolved is None or Path(d["file"]) != loaded_resolved]
            duplicates = other_dups
            status_val = "shadowed_duplicate" if duplicates else "ok"

    reference_version = bundled_version if bundled_version is not None else loaded_version
    conflicting_version_detected = bool(
        (conflict and loaded_version != bundled_version)
        or any(d.get("version") != reference_version for d in duplicates)
    )

    return {
        "status": status_val,
        "importable": mod is not None,
        "bundled": bundled_root is not None,
        "version": loaded_version,
        "bundled_version": bundled_version,
        "package_root": package_root,
        "module_file": str(loaded_resolved) if loaded_resolved is not None else loaded_file,
        "conflict": conflict,
        "conflict_reason": conflict_reason,
        "duplicate_detected": bool(duplicates),
        "conflicting_version_detected": conflicting_version_detected,
        "duplicates": duplicates,
        "docs_ref": "docs/TOOLS_REFERENCE.md",
    }


def mode(context=None):
    prefs = preferences(context)
    if prefs is None:
        return "ask"
    value = getattr(prefs, "mode", "ask")
    return value if value in VALID_MODES else "ask"


def hands_free():
    return bool(getattr(preferences(), "hands_free", False))


def is_explicitly_locked():
    return bool(_explicit_lock and mode() == "yolo")


def is_yolo_active():
    return mode() == "yolo" and not is_explicitly_locked()


def _set_permissions(value):
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    flag = bool(value)
    for key in PERMISSIONS:
        if hasattr(wm, "astra_" + key):
            setattr(wm, "astra_" + key, flag)


def permissions():
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return {"inspect": True, **{key: False for key in PERMISSIONS}}
    return {"inspect": True, **{key: bool(getattr(wm, "astra_" + key, False)) for key in PERMISSIONS}}


def is_locked():
    perms = permissions()
    return not any(perms.get(key, False) for key in PERMISSIONS)


def require(*keys):
    missing = [key for key in keys if not permissions()[key]]
    if missing:
        raise PermissionError("Enable in Blender > AIBALL 3D: " + ", ".join(missing))


def lock():
    global _explicit_lock
    _explicit_lock = (mode() == "yolo")
    _set_permissions(False)


def unlock_yolo():
    global _explicit_lock
    if mode() != "yolo":
        raise PermissionError("Unlock YOLO requires YOLO mode to be enabled in Blender")
    _explicit_lock = False
    _set_permissions(True)


def reset_session_lock():
    global _explicit_lock
    _explicit_lock = False


def on_register():
    global _explicit_lock
    _explicit_lock = False
    _set_permissions(mode() == "yolo")


def on_load():
    global _explicit_lock
    if mode() == "yolo":
        _set_permissions(not _explicit_lock)
    else:
        _explicit_lock = False
        _set_permissions(False)


def on_start():
    if mode() == "yolo":
        _set_permissions(not _explicit_lock)


def on_stop():
    global _explicit_lock
    if mode() != "yolo":
        _explicit_lock = False
        _set_permissions(False)


def on_mode_change(new_mode):
    global _explicit_lock
    _explicit_lock = False
    _set_permissions(new_mode == "yolo")


def simple(value):
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, str):
        return value[:500]
    if isinstance(value, bpy.types.ID):
        return identity(value)
    try:
        return [simple(v) for v in islice(iter(value), 16)]
    except TypeError:
        return str(type(value).__name__)


def identity(item):
    return {"name": item.name, "uid": str(item.session_uid),
            "library": item.library.filepath if item.library else None}


def page(items, params, convert):
    offset, limit = params.get("offset", 0), params.get("limit", 20)
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("offset must be >= 0 and limit must be 1..50")
    total = len(items)
    return {"items": [convert(x) for x in islice(iter(items), offset, offset + limit)],
            "total": total, "offset": offset,
            "next_offset": offset + limit if offset + limit < total else None}


def named(items, name):
    if not isinstance(name, str) or not name:
        raise ValueError("An exact name from live inspection is required")
    matches = [x for x in items if x.name == name]
    if len(matches) != 1:
        raise ValueError(f"Expected one exact target named {name!r}; found {len(matches)}")
    return matches[0]


def target(params):
    if params.get("name"):
        return named(bpy.context.scene.objects, params["name"])
    obj = bpy.context.view_layer.objects.active
    if obj is None or not obj.select_get():
        raise ValueError("No active selected object; select a target in Blender or provide an exact name")
    return obj


def object_info(obj):
    result = {**identity(obj), "type": obj.type, "mode": obj.mode,
              "location": list(obj.location), "rotation_euler": list(obj.rotation_euler),
              "rotation_mode": obj.rotation_mode, "scale": list(obj.scale),
              "dimensions": list(obj.dimensions), "world_location": list(obj.matrix_world.translation),
              "parent": identity(obj.parent) if obj.parent else None,
              "collections": [c.name for c in islice(obj.users_collection, 20)],
              "materials": [identity(s.material) if s.material else None for s in islice(obj.material_slots, 20)],
              "material_slot_count": len(obj.material_slots), "modifier_count": len(obj.modifiers),
              "selected": obj.select_get(), "hidden_render": obj.hide_render,
              "data": identity(obj.data) if obj.data else None}
    if obj.type == 'MESH':
        result["mesh"] = {"vertices": len(obj.data.vertices), "edges": len(obj.data.edges),
                          "faces": len(obj.data.polygons), "edit_mode": obj.data.is_editmode,
                          "note": "Base mesh counts; edit-mode data may be pending; evaluated modifiers excluded"}
    return result


def rna_values(item):
    values = {}
    for prop in item.bl_rna.properties:
        if prop.identifier == "rna_type" or prop.type == 'COLLECTION':
            continue
        try:
            values[prop.identifier] = simple(getattr(item, prop.identifier))
        except (AttributeError, RuntimeError, TypeError):
            pass
        if len(values) >= 60:
            break
    return values


def material_info(mat):
    return {**identity(mat), "users": mat.users, "use_nodes": mat.use_nodes,
            "diffuse_color": list(mat.diffuse_color), "roughness": mat.roughness,
            "metallic": mat.metallic,
            "node_count": len(mat.node_tree.nodes) if mat.node_tree else 0,
            "link_count": len(mat.node_tree.links) if mat.node_tree else 0}


def node_info(node):
    inputs = []
    for socket in islice(node.inputs, 32):
        inputs.append({"name": socket.name, "identifier": socket.identifier,
                       "linked": socket.is_linked,
                       "value": simple(socket.default_value) if hasattr(socket, "default_value") else None})
    result = {"name": node.name, "type": node.bl_idname, "label": node.label,
              "muted": node.mute, "inputs": inputs, "input_count": len(node.inputs)}
    if getattr(node, "image", None):
        result["image"] = {**identity(node.image), "filepath": node.image.filepath,
                           "colorspace": node.image.colorspace_settings.name}
    if getattr(node, "node_tree", None):
        result["group"] = identity(node.node_tree)
    return result


def operator_ref(name):
    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*", name):
        raise ValueError("Operator must be an exact category.name")
    namespace, operator = name.split(".")
    result = getattr(getattr(bpy.ops, namespace), operator)
    result.get_rna_type()  # Resolves existence without executing the operator.
    return result


def inspect(params):
    allowed = {"kind", "name", "offset", "limit"}
    if set(params) - allowed:
        raise ValueError("Unknown inspection arguments")
    kind = params.get("kind", "scene")
    # Validate pagination even for single-target requests.
    page([], params, str)
    context = bpy.context
    if kind == "scene":
        active = context.view_layer.objects.active
        return {"blender_version": bpy.app.version_string, "scene": context.scene.name,
                "view_layer": context.view_layer.name, "mode": context.mode,
                "frame": context.scene.frame_current, "render_engine": context.scene.render.engine,
                "units": context.scene.unit_settings.system,
                "unit_scale": context.scene.unit_settings.scale_length,
                "active_object": object_info(active) if active else None,
                "selection": page(context.selected_objects, params, identity),
                "objects": page(context.scene.objects, params, identity)}
    if kind == "selection":
        active = context.view_layer.objects.active
        return {"active_object": identity(active) if active else None,
                "selection": page(context.selected_objects, params, object_info)}
    if kind == "object":
        return object_info(target(params))
    if kind == "modifiers":
        obj = target(params)
        return {"object": identity(obj), **page(obj.modifiers, params,
                lambda m: {"name": m.name, "type": m.type, "properties": rna_values(m)})}
    if kind == "collections":
        items = bpy.data.collections
        if params.get("name"):
            col = named(items, params["name"])
            return {**identity(col), "children": page(col.children, params, identity),
                    "objects": page(col.objects, params, identity)}
        return page(items, params, lambda c: {**identity(c), "object_count": len(c.objects),
                                            "child_count": len(c.children)})
    if kind == "materials":
        if params.get("name"):
            return material_info(named(bpy.data.materials, params["name"]))
        return page(bpy.data.materials, params, material_info)
    if kind in {"nodes", "links"}:
        mat = named(bpy.data.materials, params.get("name"))
        tree = mat.node_tree
        if tree is None:
            return {"material": identity(mat), **page([], params, str)}
        converter = node_info if kind == "nodes" else lambda link: {
            "from_node": link.from_node.name, "from_socket": link.from_socket.identifier,
            "to_node": link.to_node.name, "to_socket": link.to_socket.identifier,
            "valid": link.is_valid}
        return {"material": identity(mat), **page(tree.nodes if kind == "nodes" else tree.links, params, converter)}
    if kind == "addons":
        # Do not import arbitrary disabled add-ons just to inspect them.
        modules = sorted(a.module for a in context.preferences.addons)
        def info(name):
            module = sys.modules.get(name)
            return {"module": name, "enabled": True, "loaded": module is not None,
                    "file": getattr(module, "__file__", None),
                    "version": simple(getattr(module, "bl_info", {}).get("version"))}
        if params.get("name"):
            name = params["name"]
            return info(name) if name in modules else {"module": name, "enabled": False,
                                                       "loaded": name in sys.modules}
        return page(modules, params, info)
    if kind == "operator":
        op = operator_ref(params.get("name"))
        rna = op.get_rna_type()
        # poll() itself may execute third-party Python, so don't call it in inspect mode.
        return {"operator": params["name"], "description": rna.description,
                "properties": page(rna.properties, params, lambda p: {
                    "name": p.identifier, "type": p.type, "description": p.description[:300]}),
                "note": "Registration metadata only. Use develop/operator_poll to test context."}
    if kind == "toolkit":
        tk = toolkit_status()
        cap_mod = None
        try:
            cap_mod = importlib.import_module("aiball3d.capability_index")
        except Exception:
            bundled_cap = ADDON_DIR / "aiball3d" / "capability_index.py"
            repo_cap = ADDON_DIR.parents[3] / "aiball3d" / "capability_index.py" if len(ADDON_DIR.parents) >= 4 else None
            cap_path = bundled_cap if bundled_cap.is_file() else (repo_cap if repo_cap and repo_cap.is_file() else None)
            if cap_path is not None:
                spec = importlib.util.spec_from_file_location("_aiball3d_capability_index", cap_path)
                if spec is not None and spec.loader is not None:
                    cap_mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(cap_mod)
        if cap_mod is None:
            raise RuntimeError("AIBALL 3D capability index is unavailable")
        result = cap_mod.query_capability_index(
            name=params.get("name"),
            offset=params.get("offset", 0),
            limit=params.get("limit", 20),
        )
        result["toolkit_status"] = tk["status"]
        result["importable"] = tk["importable"]
        if tk["conflict"]:
            result["conflict"] = True
            result["conflict_reason"] = tk["conflict_reason"]
        return result
    raise ValueError("Unknown inspection kind")


class BoundedOutput(io.TextIOBase):
    def __init__(self):
        self.parts, self.size, self.truncated = [], 0, False

    def write(self, value):
        room = max(0, 6000 - self.size)
        self.parts.append(value[:room]) if room else None
        self.size += min(room, len(value))
        self.truncated |= len(value) > room
        return len(value)

    def getvalue(self):
        return "".join(self.parts) + ("\n[output truncated]" if self.truncated else "")


def develop(params):
    # Arbitrary third-party Python, including register/unregister/poll, cannot be
    # sandboxed inside bpy. Fail closed unless every relevant permission is on.
    require(*PERMISSIONS)
    if set(params) - {"action", "module", "operator", "kwargs", "code"}:
        raise ValueError("Unknown development arguments")
    action = params.get("action")
    output = BoundedOutput()
    result = None
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
        try:
            if action == "python":
                code = params.get("code")
                if not isinstance(code, str) or not 1 <= len(code) <= 24000:
                    raise ValueError("Python code must contain 1..24000 characters")
                namespace = {"bpy": bpy, "__name__": "__astra_execution__"}
                exec(compile(code, "<Astra development>", "exec"), namespace)
                result = namespace.get("result")
                # Return only a bounded JSON value, never arbitrary object repr.
                encoded = json.dumps(result, allow_nan=False)
                if len(encoded.encode()) > 16000:
                    raise ValueError("Python result exceeds 16 KiB; return a smaller JSON value")
            elif action in {"operator", "operator_poll"}:
                op_name = params.get("operator")
                op = operator_ref(op_name)
                if op_name.startswith("astra_bridge."):
                    raise PermissionError("Astra bridge control operators must be used from the Blender UI")
                kwargs = params.get("kwargs", {})
                if not isinstance(kwargs, dict):
                    raise ValueError("kwargs must be an object")
                if action == "operator_poll":
                    result = {"can_run": bool(op.poll()), "mode": bpy.context.mode}
                else:
                    if not op.poll():
                        raise RuntimeError("Operator poll failed in current Blender context")
                    states = sorted(op('EXEC_DEFAULT', **kwargs))
                    if 'FINISHED' not in states:
                        raise RuntimeError("Operator did not finish: " + ", ".join(states))
                    result = {"operator": params["operator"], "states": states}
            elif action == "reload_addon":
                name = params.get("module")
                if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", name):
                    raise ValueError("Exact enabled add-on module name required")
                if "astra_blender_bridge" in name.split('.'):
                    raise PermissionError("The bridge cannot reload itself through a request")
                if name not in bpy.context.preferences.addons:
                    raise ValueError("Only an already enabled add-on can be reloaded")
                import addon_utils
                def registration_error():
                    raise RuntimeError(traceback.format_exc())
                addon_utils.disable(name, default_set=False, handle_error=registration_error)
                # Child modules first; importlib.reload preserves module dictionaries.
                # Add-ons with custom reload logic may still require Blender restart.
                for key in sorted([k for k in sys.modules if k.startswith(name + '.')],
                                  key=lambda k: k.count('.'), reverse=True):
                    if getattr(sys.modules[key], "__spec__", None):
                        importlib.reload(sys.modules[key])
                importlib.reload(sys.modules[name])
                addon_utils.enable(name, default_set=False, handle_error=registration_error)
                result = {"module": name, "enabled": addon_utils.check(name)[1]}
                if not result["enabled"]:
                    raise RuntimeError("Add-on did not enable after reload")
            else:
                raise ValueError("Unknown development action")
            return {"ok": True, "result": result, "output": output.getvalue()}
        except BaseException as exc:
            return {"ok": False, "error": {"type": type(exc).__name__, "message": str(exc)[:2000],
                    "traceback": traceback.format_exc()[-8000:]}, "output": output.getvalue(),
                    "warning": "Execution may have changed Blender or files before failing; inspect before retrying."}


def edit(params):
    require("edit_scene")
    if set(params) - {"action", "name", "uid", "location", "scale", "size", "collection"}:
        raise ValueError("Unknown edit arguments")
    action = params.get("action")
    if action not in {"create_cube", "transform", "delete_object"}:
        raise ValueError("Unknown edit action")
    if action == "delete_object":
        require("delete")
    def vector(key, default):
        value = params.get(key, default)
        if not isinstance(value, (list, tuple)) or len(value) != 3 or any(
                type(x) not in (float, int) or not math.isfinite(x) or abs(x) > 1e6 for x in value):
            raise ValueError(key + " must contain three finite numbers within ±1e6")
        return value
    location = vector("location", [0, 0, 0])
    scale = vector("scale", [1, 1, 1])
    if bpy.context.mode != 'OBJECT':
        raise ValueError("Structured editing requires Object Mode")
    if action == "create_cube":
        name, collection_name = params.get("name", "Astra Cube"), params.get("collection", "Astra Tests")
        if not isinstance(name, str) or not name or not isinstance(collection_name, str) or not collection_name:
            raise ValueError("name and collection must be nonempty strings")
        size = params.get("size", 2.0)
        if type(size) not in (float, int) or not math.isfinite(size) or not 0 < size <= 1e6:
            raise ValueError("size must be positive and <= 1e6")
        col = bpy.data.collections.get(collection_name)
        if col and (col.library or col not in tuple(bpy.context.scene.collection.children_recursive)):
            raise ValueError("Collection must be local and belong to the current scene")
        import bmesh
        mesh = bpy.data.meshes.new(name + " Mesh")
        bm = bmesh.new()
        try:
            bmesh.ops.create_cube(bm, size=size)
            bm.to_mesh(mesh)
        finally:
            bm.free()
        obj = bpy.data.objects.new(name, mesh)
        if col is None:
            col = bpy.data.collections.new(collection_name)
            bpy.context.scene.collection.children.link(col)
        col.objects.link(obj)
        obj.location, obj.scale = location, scale
    else:
        obj = target(params)
        if not params.get("uid") or str(obj.session_uid) != params["uid"]:
            raise ValueError("Target identity changed or uid missing; inspect again before editing")
        if obj.library or obj.override_library:
            raise PermissionError("Structured editing of linked/override objects is disabled")
        if action == "delete_object":
            before = identity(obj)
            bpy.data.objects.remove(obj, do_unlink=True)
            return {"deleted": before, "verified_absent": all(str(o.session_uid) != before['uid'] for o in bpy.data.objects)}
        if "location" in params:
            obj.location = location
        if "scale" in params:
            obj.scale = scale
    bpy.context.view_layer.update()
    return {"object": object_info(obj), "verified": True}
