# SPDX-License-Identifier: GPL-3.0-or-later
"""Procedural humanoid Rigify workflow, slotted test Action, and verification.

Operates Blender 5.2 LTS / 5.3's existing Rigify and weighting tools on a duplicated
working copy inside an owned collection, then inspects the result with
mesh_audit, anim_audit, motion_check, and camera_contact_sheet.

Run from repo root in a Blender 5.2 LTS or 5.3 / Python 3.13 environment:
    python -B -m examples.rig_test_character
"""
from contextlib import contextmanager
import json
import math
from pathlib import Path
import sys
import tempfile

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

OWNER_KEY = "aiball3d_rig_test_owner"
OWNER = "rig_test_character_v1"
COLLECTION = "AIBall3D_RigTest"
SOURCE = "examples/rig_test_character.py"
ACTION_NAME = "RigTest_VerifyAction"
NAMES = {
    "source": "RigTest_SourceCharacter",
    "character": "RigTest_Character",
    "metarig": "RigTest_Metarig",
    "rig": "RigTest_Rig",
    "aim": "RigTest_Aim",
    "camera": "RigTest_Camera",
}
TEST_FRAMES = (1, 10, 15, 20, 25, 30, 35)
BEAT_FRAMES = (1, 10, 20, 30)


def tag(obj):
    """Record T5 source location at the actual creation call site."""
    caller = sys._getframe(1)
    try:
        obj[OWNER_KEY] = OWNER
        obj["aiball3d_source_script"] = SOURCE
        obj["aiball3d_source_function"] = caller.f_code.co_qualname
        obj["aiball3d_source_line"] = caller.f_lineno
    finally:
        del caller
    return obj


def _require_context():
    import threading
    import bpy
    from aiball3d._compat import is_supported_blender

    if not is_supported_blender(bpy.app.version) or threading.current_thread() is not threading.main_thread():
        raise RuntimeError("Blender 5.2 LTS or 5.3 main thread required")
    if bpy.context.mode != "OBJECT":
        raise RuntimeError("Object Mode required")
    return bpy


@contextmanager
def _preserve_selection(bpy):
    vl = bpy.context.view_layer
    prev_active = vl.objects.active
    prev_selected = list(bpy.context.selected_objects)
    try:
        yield
    finally:
        if bpy.context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.select_all(action="DESELECT")
        for obj in prev_selected:
            try:
                if vl.objects.get(obj.name) == obj:
                    obj.select_set(True)
            except ReferenceError:
                pass
        try:
            vl.objects.active = prev_active if (prev_active and vl.objects.get(prev_active.name) == prev_active) else None
        except ReferenceError:
            vl.objects.active = None


def _editable(id_block):
    if id_block.library or id_block.override_library or not id_block.is_editable:
        raise ValueError("linked/override/noneditable ID")


def detect_rigging_environment():
    """Inspect installed rigging add-ons and existing scene armatures."""
    import addon_utils
    bpy = _require_context()

    installed = {mod.__name__ for mod in addon_utils.modules()}
    rigify_default, rigify_loaded = addon_utils.check("rigify")
    mpfb_default, mpfb_loaded = addon_utils.check("mpfb")
    armatures = [
        {"name": obj.name, "uid": str(obj.session_uid), "bones": len(obj.data.bones) if obj.data else 0}
        for obj in bpy.context.scene.objects
        if obj.type == "ARMATURE"
    ]
    return {
        "rigify_present": "rigify" in installed,
        "rigify_enabled": bool(rigify_loaded),
        "rigify_default": bool(rigify_default),
        "mpfb_present": "mpfb" in installed,
        "mpfb_enabled": bool(mpfb_loaded),
        "mpfb_default": bool(mpfb_default),
        "existing_armatures": armatures,
    }


def _ensure_owned_collection(bpy):
    scene = bpy.context.scene
    if bpy.data.collections.get(COLLECTION) is not None or bpy.data.collections.get("WGTS_" + NAMES["metarig"]) is not None:
        raise ValueError("collection_collision")
    if any(bpy.data.objects.get(name) is not None for name in NAMES.values()) or bpy.data.objects.get("RIG-" + NAMES["metarig"]) is not None:
        raise ValueError("object_name_collision")
    if bpy.data.actions.get(ACTION_NAME) is not None:
        raise ValueError("action_name_collision")
    collection = bpy.data.collections.new(COLLECTION)
    collection[OWNER_KEY] = OWNER
    scene.collection.children.link(collection)
    return collection


def _add_box(bm, p0, p1, half_width, half_depth=None):
    from mathutils import Matrix, Vector

    half_depth = half_width if half_depth is None else half_depth
    v0, v1 = Vector(p0), Vector(p1)
    delta = v1 - v0
    length = delta.length
    z_axis = delta.normalized()
    up = Vector((0.0, 1.0, 0.0)) if abs(z_axis.y) < 0.9 else Vector((1.0, 0.0, 0.0))
    x_axis = up.cross(z_axis).normalized()
    y_axis = z_axis.cross(x_axis).normalized()
    rot = Matrix((x_axis, y_axis, z_axis)).transposed().to_4x4()
    mat = Matrix.Translation((v0 + v1) * 0.5) @ rot @ Matrix.Diagonal(
        (half_width * 2.0, half_depth * 2.0, length, 1.0)
    )
    import bmesh
    bmesh.ops.create_cube(bm, size=1.0, matrix=mat)


def build_procedural_humanoid(collection=None, *, remesh=True):
    """Build a Z-up, -Y-facing humanoid with feet at Z=0 and slight joint bends."""
    import bmesh
    bpy = _require_context()
    if collection is None:
        collection = _ensure_owned_collection(bpy)

    bm = bmesh.new()
    try:
        # Pelvis, torso, neck, head, and forward nose landmark (-Y).
        _add_box(bm, (0.0, 0.0, 0.92), (0.0, 0.0, 1.48), 0.14, 0.10)
        _add_box(bm, (0.0, 0.0, 1.48), (0.0, 0.0, 1.56), 0.055, 0.055)
        _add_box(bm, (0.0, 0.0, 1.56), (0.0, 0.0, 1.78), 0.10, 0.11)
        _add_box(bm, (0.0, -0.09, 1.66), (0.0, -0.15, 1.66), 0.025, 0.025)
        for sign in (1.0, -1.0):
            # Slight elbow (+Y) and knee (-Y) bends match Rigify pole-angle expectations.
            _add_box(bm, (sign * 0.14, 0.0, 1.42), (sign * 0.42, 0.02, 1.38), 0.05)
            _add_box(bm, (sign * 0.42, 0.02, 1.38), (sign * 0.66, 0.0, 1.34), 0.042)
            _add_box(bm, (sign * 0.66, 0.0, 1.34), (sign * 0.74, 0.0, 1.32), 0.038)
            _add_box(bm, (sign * 0.10, 0.0, 0.92), (sign * 0.10, -0.02, 0.50), 0.068)
            _add_box(bm, (sign * 0.10, -0.02, 0.50), (sign * 0.10, 0.0, 0.08), 0.052)
            _add_box(bm, (sign * 0.10, 0.02, 0.04), (sign * 0.10, -0.16, 0.04), 0.045, 0.04)
        mesh = bpy.data.meshes.new(NAMES["source"] + "_Mesh")
        mesh[OWNER_KEY] = OWNER
        bm.to_mesh(mesh)
        mesh.update()
    finally:
        bm.free()

    source = tag(bpy.data.objects.new(NAMES["source"], mesh))
    collection.objects.link(source)

    if remesh:
        with _preserve_selection(bpy):
            mod = source.modifiers.new("VoxelManifold", "REMESH")
            mod.mode = "VOXEL"
            mod.voxel_size = 0.032
            bpy.ops.object.select_all(action="DESELECT")
            source.select_set(True)
            bpy.context.view_layer.objects.active = source
            bpy.ops.object.modifier_apply(modifier=mod.name)
        # Keep feet seated cleanly at Z=0 after voxelization.
        min_z = min(v.co.z for v in source.data.vertices)
        for v in source.data.vertices:
            v.co.z -= min_z
        source.data.update()

    return source


def fit_human_metarig(metarig, target_height):
    """Scale Rigify human metarig and place landmarks with non-collinear limb bends."""
    bpy = _require_context()
    if metarig.type != "ARMATURE":
        raise ValueError("metarig must be an Armature")
    if target_height <= 0:
        raise ValueError("target_height must be positive")

    current_height = max(v.z for b in metarig.data.bones for v in (b.head_local, b.tail_local))
    scale = target_height / current_height
    k = target_height / 1.78

    def pt(x, y, z):
        return (x * k, y * k, z * k)

    with _preserve_selection(bpy):
        bpy.ops.object.select_all(action="DESELECT")
        metarig.select_set(True)
        bpy.context.view_layer.objects.active = metarig
        metarig.scale = (scale, scale, scale)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

        bpy.ops.object.mode_set(mode="EDIT")
        try:
            eb = metarig.data.edit_bones
            for side, sign in (("L", 1.0), ("R", -1.0)):
                eb[f"shoulder.{side}"].head = pt(sign * 0.02, -0.02, 1.44)
                eb[f"shoulder.{side}"].tail = pt(sign * 0.14, 0.0, 1.42)
                eb[f"upper_arm.{side}"].head = pt(sign * 0.14, 0.0, 1.42)
                eb[f"upper_arm.{side}"].tail = pt(sign * 0.42, 0.02, 1.38)
                eb[f"forearm.{side}"].head = pt(sign * 0.42, 0.02, 1.38)
                eb[f"forearm.{side}"].tail = pt(sign * 0.66, 0.0, 1.34)
                eb[f"hand.{side}"].head = pt(sign * 0.66, 0.0, 1.34)
                eb[f"hand.{side}"].tail = pt(sign * 0.72, 0.0, 1.32)
                eb[f"thigh.{side}"].head = pt(sign * 0.10, 0.0, 0.92)
                eb[f"thigh.{side}"].tail = pt(sign * 0.10, -0.02, 0.50)
                eb[f"shin.{side}"].head = pt(sign * 0.10, -0.02, 0.50)
                eb[f"shin.{side}"].tail = pt(sign * 0.10, 0.0, 0.08)
                eb[f"foot.{side}"].head = pt(sign * 0.10, 0.0, 0.08)
                eb[f"foot.{side}"].tail = pt(sign * 0.10, -0.10, 0.02)
                eb[f"toe.{side}"].head = pt(sign * 0.10, -0.10, 0.02)
                eb[f"toe.{side}"].tail = pt(sign * 0.10, -0.16, 0.02)
                eb[f"heel.02.{side}"].head = pt(sign * 0.06, 0.04, 0.0)
                eb[f"heel.02.{side}"].tail = pt(sign * 0.14, 0.04, 0.0)
        finally:
            bpy.ops.object.mode_set(mode="OBJECT")


def bind_via_remeshed_proxy(character, rig, collection, *, voxel_size=0.032):
    """Bind a voxel-remeshed proxy with automatic weights and transfer to character."""
    bpy = _require_context()
    from aiball3d.mesh_audit import mesh_audit

    proxy = character.copy()
    proxy.data = character.data.copy()
    proxy.name = character.name + "_WeightProxy"
    proxy.vertex_groups.clear()
    proxy.modifiers.clear()
    proxy.parent = None
    collection.objects.link(proxy)

    try:
        with _preserve_selection(bpy):
            remesh = proxy.modifiers.new("ProxyRemesh", "REMESH")
            remesh.mode = "VOXEL"
            remesh.voxel_size = voxel_size
            bpy.ops.object.select_all(action="DESELECT")
            proxy.select_set(True)
            bpy.context.view_layer.objects.active = proxy
            bpy.ops.object.modifier_apply(modifier=remesh.name)

            proxy_audit = json.loads(
                mesh_audit([proxy], evaluated=False, checks=("counts", "topology", "orientation"), allow_boundary=False)
            )
            if not proxy_audit.get("ok"):
                raise RuntimeError("proxy_mesh_audit_failed")

            bpy.ops.object.select_all(action="DESELECT")
            proxy.select_set(True)
            rig.select_set(True)
            bpy.context.view_layer.objects.active = rig
            bpy.ops.object.parent_set(type="ARMATURE_AUTO")

            character.vertex_groups.clear()
            dt = character.modifiers.new("TransferWeights", "DATA_TRANSFER")
            dt.object = proxy
            dt.use_vert_data = True
            dt.data_types_verts = {"VGROUP_WEIGHTS"}
            dt.vert_mapping = "POLYINTERP_NEAREST"
            bpy.ops.object.select_all(action="DESELECT")
            character.select_set(True)
            bpy.context.view_layer.objects.active = character
            bpy.ops.object.datalayout_transfer(modifier=dt.name)
            bpy.ops.object.modifier_apply(modifier=dt.name)

            arm_mod = next((m for m in character.modifiers if m.type == "ARMATURE"), None)
            if arm_mod is None:
                arm_mod = character.modifiers.new("Armature", "ARMATURE")
            arm_mod.object = rig
            character.parent = rig
        return proxy_audit
    finally:
        proxy_mesh = proxy.data if proxy.type == "MESH" else None
        bpy.data.objects.remove(proxy, do_unlink=True)
        if proxy_mesh is not None and proxy_mesh.users == 0:
            bpy.data.meshes.remove(proxy_mesh)


def rig_character(source_char, collection, *, metarig_kind="human", enable_rigify=False, use_proxy_fallback=False):
    """Prepare a working copy, generate Rigify rig, and bind with automatic weights."""
    bpy = _require_context()
    from aiball3d.mesh_audit import mesh_audit

    if source_char.type != "MESH":
        raise ValueError("source_char must be a MESH")
    if (source_char.parent and source_char.parent.type == "ARMATURE") or any(
        m.type == "ARMATURE" for m in source_char.modifiers
    ):
        raise ValueError("source_already_rigged")

    env = detect_rigging_environment()
    if not env["rigify_present"]:
        raise RuntimeError("rigify_not_installed")
    if not env["rigify_enabled"]:
        if not enable_rigify:
            raise RuntimeError("rigify_not_enabled")
        bpy.ops.preferences.addon_enable(module="rigify")

    pre_audit = json.loads(mesh_audit([source_char], evaluated=False, allow_boundary=False))

    with _preserve_selection(bpy):
        # Work on an owned copy; keep source unrigged mesh intact (hidden from Workbench view).
        char_mesh = source_char.data.copy()
        char_mesh.name = NAMES["character"] + "_Mesh"
        char_mesh[OWNER_KEY] = OWNER
        character = tag(bpy.data.objects.new(NAMES["character"], char_mesh))
        character.location = source_char.location.copy()
        character.rotation_euler = source_char.rotation_euler.copy()
        character.scale = source_char.scale.copy()
        collection.objects.link(character)
        source_char.hide_viewport = True
        source_char.hide_render = True

        bpy.ops.object.select_all(action="DESELECT")
        if metarig_kind == "basic":
            bpy.ops.object.armature_basic_human_metarig_add()
        elif metarig_kind == "human":
            bpy.ops.object.armature_human_metarig_add()
        else:
            raise ValueError("metarig_kind must be 'human' or 'basic'")

        metarig = tag(bpy.context.active_object)
        metarig.name = NAMES["metarig"]
        for coll in list(metarig.users_collection):
            coll.objects.unlink(metarig)
        collection.objects.link(metarig)

        target_height = max(v.co.z for v in character.data.vertices)
        fit_human_metarig(metarig, target_height)

        bpy.ops.object.select_all(action="DESELECT")
        metarig.select_set(True)
        bpy.context.view_layer.objects.active = metarig
        bpy.ops.pose.rigify_generate()
        rig = tag(bpy.context.active_object)
        rig.name = NAMES["rig"]
        for coll in list(rig.users_collection):
            coll.objects.unlink(rig)
        collection.objects.link(rig)

        # Hide metarig after generation so it does not clutter captures.
        metarig.hide_viewport = True
        metarig.hide_render = True

        weighted = 0
        if not use_proxy_fallback:
            bpy.ops.object.select_all(action="DESELECT")
            character.select_set(True)
            rig.select_set(True)
            bpy.context.view_layer.objects.active = rig
            try:
                bpy.ops.object.parent_set(type="ARMATURE_AUTO")
                weighted = sum(1 for v in character.data.vertices if v.groups)
            except RuntimeError:
                weighted = 0

        used_proxy = False
        proxy_audit = None
        if weighted == 0 or use_proxy_fallback:
            proxy_audit = bind_via_remeshed_proxy(character, rig, collection)
            weighted = sum(1 for v in character.data.vertices if v.groups)
            used_proxy = True

        if weighted == 0:
            raise RuntimeError("automatic_weighting_failed")

    return {
        "env": env,
        "pre_audit": pre_audit,
        "proxy_audit": proxy_audit,
        "source": source_char,
        "character": character,
        "metarig": metarig,
        "rig": rig,
        "weighted_vertices": weighted,
        "total_vertices": len(character.data.vertices),
        "used_proxy": used_proxy,
    }


def _local_quat_for_world_rot(rig, bone_name, axis_world, angle_rad):
    from mathutils import Matrix, Vector

    pb = rig.pose.bones[bone_name]
    m_world = rig.matrix_world.to_3x3() @ pb.bone.matrix_local.to_3x3()
    r_world = Matrix.Rotation(angle_rad, 3, Vector(axis_world).normalized())
    r_local = m_world.inverted() @ r_world @ m_world
    return r_local.to_quaternion().normalized()


def key_test_action(rig, *, action_name=ACTION_NAME):
    """Author a separate Blender 5.2 LTS / 5.3 slotted Action: arm raise, knee bend, head turn."""
    from mathutils import Quaternion
    bpy = _require_context()
    scene = bpy.context.scene
    if not (scene.frame_start <= 1 and scene.frame_end >= 35):
        raise ValueError("scene range must include 1..35")
    if rig.type != "ARMATURE" or scene.objects.get(rig.name) != rig:
        raise ValueError("explicit live rig required")
    _editable(rig)
    _editable(rig.data)
    ad = rig.animation_data
    if ad and (ad.action or len(ad.nla_tracks) or ad.use_tweak_mode):
        raise ValueError("existing animation conflict on rig")
    control_bones = (
        "upper_arm_parent.L",
        "thigh_parent.L",
        "upper_arm_fk.L",
        "thigh_fk.L",
        "shin_fk.L",
        "head",
    )
    if ad and len(ad.drivers):
        if not rig.data.get("rig_id") or any(
            any(f'"{bone}"' in d.data_path for bone in control_bones)
            for d in ad.drivers
        ):
            raise ValueError("existing animation conflict on rig")
    if bpy.data.actions.get(action_name) is not None:
        raise ValueError("action_name_collision")

    # Rigify limbs default to IK (0.0); enable FK (1.0) on our owned rig to drive FK controls.
    rig.pose.bones["upper_arm_parent.L"]["IK_FK"] = 1.0
    rig.pose.bones["thigh_parent.L"]["IK_FK"] = 1.0

    action = bpy.data.actions.new(action_name)
    action[OWNER_KEY] = OWNER
    slot = action.slots.new(id_type="OBJECT", name=rig.name)
    strip = action.layers.new("RigTest").strips.new(type="KEYFRAME")
    bag = strip.channelbags.new(slot)
    ad = rig.animation_data_create()
    ad.action = action
    ad.action_slot = slot

    def key_quat(bone_name, frame, q):
        pb = rig.pose.bones[bone_name]
        if pb.rotation_mode != "QUATERNION":
            raise ValueError(f"expected QUATERNION rotation_mode on {bone_name}")
        path = pb.path_from_id("rotation_quaternion")
        for idx in range(4):
            fc = bag.fcurves.find(path, index=idx) or bag.fcurves.new(data_path=path, index=idx)
            kp = fc.keyframe_points.insert(frame, float(q[idx]))
            kp.interpolation = "LINEAR"
            fc.update()

    rest = Quaternion((1.0, 0.0, 0.0, 0.0))
    arm_raise = _local_quat_for_world_rot(rig, "upper_arm_fk.L", (0.0, 1.0, 0.0), -1.2)
    thigh_lift = _local_quat_for_world_rot(rig, "thigh_fk.L", (1.0, 0.0, 0.0), -0.8)
    knee_bend = _local_quat_for_world_rot(rig, "shin_fk.L", (1.0, 0.0, 0.0), 1.4)
    head_turn = _local_quat_for_world_rot(rig, "head", (0.0, 0.0, 1.0), 0.8)

    for bone_name in ("upper_arm_fk.L", "thigh_fk.L", "shin_fk.L", "head"):
        key_quat(bone_name, 1, rest)

    key_quat("upper_arm_fk.L", 10, arm_raise)
    key_quat("upper_arm_fk.L", 15, rest)

    key_quat("thigh_fk.L", 15, rest)
    key_quat("thigh_fk.L", 20, thigh_lift)
    key_quat("thigh_fk.L", 25, rest)

    key_quat("shin_fk.L", 15, rest)
    key_quat("shin_fk.L", 20, knee_bend)
    key_quat("shin_fk.L", 25, rest)

    key_quat("head", 25, rest)
    key_quat("head", 30, head_turn)
    key_quat("head", 35, rest)

    return {"action": action, "slot": slot, "bag": bag}


def create_review_camera(collection):
    """Create an owned front/three-quarter camera framing the character."""
    bpy = _require_context()
    aim = tag(bpy.data.objects.new(NAMES["aim"], None))
    collection.objects.link(aim)
    aim.location = (0.0, 0.0, 0.9)

    cam_data = bpy.data.cameras.new(NAMES["camera"] + "_Data")
    cam_data[OWNER_KEY] = OWNER
    cam_data.lens = 45.0
    camera = tag(bpy.data.objects.new(NAMES["camera"], cam_data))
    collection.objects.link(camera)
    camera.location = (0.7, -3.2, 1.1)
    con = camera.constraints.new("TRACK_TO")
    con.target = aim
    con.track_axis, con.up_axis = "TRACK_NEGATIVE_Z", "UP_Y"
    return {"camera": camera, "aim": aim}


def _sample_deformed_landmarks(bpy, rig, character):
    """Evaluate bone and mesh positions at beat frames, restoring scene time."""
    from mathutils import Vector

    before = (bpy.context.scene.frame_current, bpy.context.scene.frame_subframe)
    records = {}
    try:
        for frame in BEAT_FRAMES:
            bpy.context.scene.frame_set(frame)
            dg = bpy.context.evaluated_depsgraph_get()
            ev_rig = rig.evaluated_get(dg)
            ev_char = character.evaluated_get(dg)
            arm_tail = ev_rig.matrix_world @ ev_rig.pose.bones["forearm_fk.L"].tail
            shin_tail = ev_rig.matrix_world @ ev_rig.pose.bones["shin_fk.L"].tail
            head_x = (ev_rig.matrix_world.to_3x3() @ ev_rig.pose.bones["head"].matrix.to_3x3()) @ Vector((1.0, 0.0, 0.0))
            world_verts = [ev_char.matrix_world @ v.co for v in ev_char.data.vertices]
            head_verts = [v for v in world_verts if v.z >= 1.55]
            records[frame] = {
                "arm_tail_z": float(arm_tail.z),
                "shin_tail_z": float(shin_tail.z),
                "head_axis_x": [float(v) for v in head_x],
                "head_max_x": max((float(v.x) for v in head_verts), default=0.0),
                "mesh_max_z": max(float(v.z) for v in world_verts),
                "mesh_min_y": min(float(v.y) for v in world_verts),
            }
    finally:
        bpy.context.scene.frame_set(before[0], subframe=before[1])
    return records


def verify_rig(manifest, *, allow_evaluation=False, out_dir=None):
    """Run static anim_audit/mesh_audit and opt-in motion_check/contact-sheet checks."""
    bpy = _require_context()
    from aiball3d.anim_audit import anim_audit
    from aiball3d.camera_contact_sheet import camera_contact_sheet
    from aiball3d.mesh_audit import mesh_audit
    from aiball3d.motion_check import motion_check

    rig = manifest["rig"]
    character = manifest["character"]
    camera = manifest["camera"]

    static_anim = json.loads(anim_audit([rig], checks=("bindings", "curves"), budget_s=2.0))
    base_mesh = json.loads(mesh_audit([manifest["source"]], evaluated=False, allow_boundary=False))

    probes = [
        {"object": rig, "bone": "forearm_fk.L", "point": "tail", "local": None},
        {"object": rig, "bone": "shin_fk.L", "point": "tail", "local": None},
        {"object": rig, "bone": "head", "point": "tail", "local": None},
    ]

    if allow_evaluation is not True:
        return {
            "anim_audit": static_anim,
            "mesh_audit": base_mesh,
            "eval_mesh_audit": None,
            "motion_check": json.loads(motion_check(probes, frames=list(TEST_FRAMES), allow_evaluation=False)),
            "contact_sheet": None,
            "deformed_landmarks": None,
        }

    eval_mesh = json.loads(mesh_audit([character], evaluated=True, refresh=True, allow_boundary=False))
    motion = json.loads(motion_check(probes, frames=list(TEST_FRAMES), allow_evaluation=True))
    sheet = None
    if out_dir is not None:
        sheet = json.loads(
            camera_contact_sheet(
                camera,
                list(BEAT_FRAMES),
                out_dir=out_dir,
                labels=["Rest", "ArmRaise", "KneeBend", "HeadTurn"],
                allow_evaluation=True,
            )
        )
    deformed = _sample_deformed_landmarks(bpy, rig, character)
    return {
        "anim_audit": static_anim,
        "mesh_audit": base_mesh,
        "eval_mesh_audit": eval_mesh,
        "motion_check": motion,
        "contact_sheet": sheet,
        "deformed_landmarks": deformed,
    }


def demonstration(*, enable_rigify=True, allow_evaluation=False, out_dir=None, metarig_kind="human"):
    """Build procedural humanoid, rig with Rigify, key test Action, and verify."""
    bpy = _require_context()
    from aiball3d.run_guard import guard
    from aiball3d.scene_digest import scene_digest

    with guard("rig test character", checkpoint="none") as g:
        collection = _ensure_owned_collection(bpy)
        source_char = build_procedural_humanoid(collection)
        rig_info = rig_character(
            source_char,
            collection,
            metarig_kind=metarig_kind,
            enable_rigify=enable_rigify,
        )
        anim_info = key_test_action(rig_info["rig"])
        cam_info = create_review_camera(collection)

    manifest = {
        **rig_info,
        **anim_info,
        **cam_info,
        "collection": collection,
    }
    verification = verify_rig(manifest, allow_evaluation=allow_evaluation, out_dir=out_dir)
    digest = json.loads(scene_digest(root=NAMES["rig"], depth=2, fields=("name", "type", "source")))
    return {
        "manifest": manifest,
        "guard": json.loads(g.report()),
        "digest": digest,
        "verification": verification,
    }


if __name__ == "__main__":
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    with tempfile.TemporaryDirectory(prefix="aiball-rig-") as temp_dir:
        res = demonstration(enable_rigify=True, allow_evaluation=True, out_dir=temp_dir)
        print("guard_ok:", res["guard"]["ok"])
        print("weighted_vertices:", res["manifest"]["weighted_vertices"], "/", res["manifest"]["total_vertices"])
        print("anim_audit_ok:", res["verification"]["anim_audit"]["ok"])
        print("motion_check_reasons:", res["verification"]["motion_check"]["truncated"]["reasons"])
        print("contact_sheet_saved:", res["verification"]["contact_sheet"]["data"]["saved"])
        print("deformed_landmarks:", json.dumps(res["verification"]["deformed_landmarks"], sort_keys=True))
