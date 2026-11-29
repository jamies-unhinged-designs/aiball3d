# SPDX-License-Identifier: GPL-3.0-or-later
"""Small persistent mechanical animation; build never steps frames.

Optional verify_motion is separate and requires explicit evaluation permission.

In Blender/Astra, first: result = demonstration()
Rerun explicitly: result = demonstration(result['manifest'])
Keep that manifest in the session. After reload, explicitly re-identify IDs before
constructing a new manifest; matching names/markers alone do not authorize edits.
"""
import math
import sys

OWNER = 'aiball3d.animate_workshop.v1'
MARKER = 'aiball3d_animation_owner'
SOURCE = 'examples/animate_workshop.py'
NAMES = {'hinge': 'Workshop_Hinge', 'aim': 'Workshop_Aim',
         'orbit': 'Workshop_Orbit', 'camera': 'Workshop_Camera'}
CHANNELS = {'hinge': [('rotation_euler', 1)], 'orbit': [('rotation_euler', 2)],
            'lens': [('lens', 0)]}


def tag(obj):
    caller = sys._getframe(1)
    try:
        obj[MARKER] = OWNER
        obj['aiball3d_source_script'] = SOURCE
        obj['aiball3d_source_function'] = caller.f_code.co_qualname
        obj['aiball3d_source_line'] = caller.f_lineno
    finally:
        del caller
    return obj


def _editable(value):
    if value.library or value.override_library or not value.is_editable:
        raise ValueError('linked/override/noneditable ID')


def _context():
    import bpy
    import threading
    from aiball3d._compat import is_supported_blender
    if not is_supported_blender(bpy.app.version) or threading.current_thread() is not threading.main_thread():
        raise ValueError('Blender 5.2 LTS or 5.3 main thread required')
    if bpy.context.mode != 'OBJECT':
        raise ValueError('Object Mode required')
    return bpy


def _animation_preflight(owner, entry, channels):
    """Validate all inputs before any writes; manifest is caller authorization."""
    _editable(owner)
    ad = owner.animation_data
    if ad and (len(ad.nla_tracks) or len(ad.drivers) or ad.use_tweak_mode):
        raise ValueError('NLA/drivers/tweak mode conflict')
    if entry is None:
        if ad and ad.action:
            raise ValueError('foreign Action; no implicit reassignment')
        return
    if set(entry) != {'owner', 'action', 'slot', 'channels'} or entry['owner'] != owner or entry['channels'] != channels:
        raise ValueError('manifest/channel mismatch')
    action, slot = entry['action'], entry['slot']
    _editable(action)
    if (not ad or ad.action != action or ad.action_slot != slot
            or action.users != 1 or action.use_fake_user or action.get(MARKER) != OWNER
            or len(action.slots) != 1 or action.slots[0] != slot
            or slot.target_id_type != owner.id_type
            or len(action.layers) != 1 or len(action.layers[0].strips) != 1):
        raise ValueError('foreign/shared Action or binding conflict')
    strip = action.layers[0].strips[0]
    if strip.type != 'KEYFRAME' or len(strip.channelbags) != 1 or strip.channelbags[0].slot_handle != slot.handle:
        raise ValueError('channelbag conflict')
    bag = strip.channelbags[0]
    for path, index in channels:
        curve = bag.fcurves.find(path, index=index)
        if curve and (len(curve.modifiers) or len(curve.sampled_points) or curve.lock or curve.mute):
            raise ValueError('owned curve was modified; inspect before rerun')


def _new_entry(owner, channels):
    import bpy
    action = bpy.data.actions.new('Workshop_' + owner.name + '_Action')
    action[MARKER] = OWNER
    slot = action.slots.new(id_type=owner.id_type, name=owner.name)
    strip = action.layers.new('Workshop').strips.new(type='KEYFRAME')
    strip.channelbags.new(slot)
    ad = owner.animation_data_create()
    ad.action = action
    ad.action_slot = slot  # Explicit compatible binding, never automatic selection.
    return {'owner': owner, 'action': action, 'slot': slot, 'channels': channels}


def _keys(entry, path, index, beats, interpolation):
    bag = entry['action'].layers[0].strips[0].channelbags[0]
    fc = bag.fcurves.find(path, index=index)
    if fc is None:
        fc = bag.fcurves.new(data_path=path, index=index)
    else:
        fc.keyframe_points.clear()  # Only this manifest-authorized channel; preserve order/settings.
    for frame, value in beats:
        point = fc.keyframe_points.insert(frame, value)
        point.interpolation = interpolation
        point.handle_left_type = point.handle_right_type = 'AUTO_CLAMPED'
    fc.update()


def preflight(manifest=None):
    bpy = _context()
    scene = bpy.context.scene
    if not (scene.frame_start <= 1 and scene.frame_end >= 97):
        raise ValueError('requires existing scene range to include 1..97; change it explicitly first')
    if manifest is None:
        if (any(bpy.data.objects.get(name) for name in NAMES.values())
                or bpy.data.meshes.get('Workshop_HingeMesh')
                or bpy.data.cameras.get('Workshop_CameraData')):
            raise ValueError('name collision; supply verified explicit manifest for rerun')
        return
    if set(manifest) != {'objects', 'animations'} or set(manifest['objects']) != set(NAMES):
        raise ValueError('invalid manifest')
    obs = manifest['objects']
    for role, name in NAMES.items():
        obj = obs[role]
        _editable(obj)
        if (obj.name != name or scene.objects.get(name) != obj
                or bpy.context.view_layer.objects.get(name) != obj or obj.get(MARKER) != OWNER
                or obj.type != {'hinge': 'MESH', 'camera': 'CAMERA'}.get(role, 'EMPTY')
                or len(obj.users_scene) != 1 or len(obj.users_collection) != 1
                or len(obj.modifiers) or (role != 'camera' and len(obj.constraints))):
            raise ValueError('object identity/type/ownership conflict')
        if obj.data:
            _editable(obj.data)
            if obj.data.users != 1 or obj.data.get(MARKER) != OWNER:
                raise ValueError('foreign/shared object data')
    if (obs['hinge'].parent or obs['aim'].parent or obs['orbit'].parent
            or obs['camera'].parent != obs['orbit']):
        raise ValueError('parent conflict')
    cam = obs['camera']
    if len(cam.constraints) != 1:
        raise ValueError('foreign camera constraints')
    con = cam.constraints[0]
    if (con.name != 'Workshop_Track' or con.type != 'TRACK_TO' or con.target != obs['aim']
            or con.track_axis != 'TRACK_NEGATIVE_Z' or con.up_axis != 'UP_Y'
            or con.mute or con.influence != 1):
        raise ValueError('tracking constraint conflict')
    # Stored basis math only: account for the owned parent and parent inverse.
    camera_position = (obs['orbit'].matrix_basis @ cam.matrix_parent_inverse @ cam.matrix_basis).translation
    if (camera_position - obs['aim'].matrix_basis.translation).length < 1e-6:
        raise ValueError('coincident camera/aim')
    animations = manifest['animations']
    if set(animations) != set(CHANNELS):
        raise ValueError('animation manifest mismatch')
    for role, channels in CHANNELS.items():
        owner = cam.data if role == 'lens' else obs[role]
        _animation_preflight(owner, animations[role], channels)
    for role in ('camera', 'aim'):
        _animation_preflight(obs[role], None, [])


def build(manifest=None):
    """Create once or rerun only the caller's explicit verified manifest.

    Does not set scene.camera, FPS/range, selection, mode or current frame.
    The mesh spans 2 BU from its hinge. Orbit is a full revolution over 96
    intervals: preview frames 1..96, duplicate boundary at 97. Seam unmeasured.
    """
    preflight(manifest)
    import bpy
    if manifest is None:
        mesh = bpy.data.meshes.new('Workshop_HingeMesh')
        mesh[MARKER] = OWNER
        mesh.from_pydata([(0, -.15, 0), (2, -.15, 0), (2, .15, 0), (0, .15, 0),
                          (0, -.15, .15), (2, -.15, .15), (2, .15, .15), (0, .15, .15)], [],
                         [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
                          (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])
        hinge = tag(bpy.data.objects.new(NAMES['hinge'], mesh))
        aim = tag(bpy.data.objects.new(NAMES['aim'], None))
        orbit = tag(bpy.data.objects.new(NAMES['orbit'], None))
        data = bpy.data.cameras.new('Workshop_CameraData')
        data[MARKER] = OWNER
        camera = tag(bpy.data.objects.new(NAMES['camera'], data))
        obs = dict(hinge=hinge, aim=aim, orbit=orbit, camera=camera)
        for obj in obs.values():
            bpy.context.scene.collection.objects.link(obj)
        aim.location = (0, 0, 0.5)
        camera.parent = orbit
        camera.location = (5, -7, 4)
        con = camera.constraints.new('TRACK_TO')
        con.name, con.target = 'Workshop_Track', aim
        con.track_axis, con.up_axis = 'TRACK_NEGATIVE_Z', 'UP_Y'
        manifest = {'objects': obs, 'animations': {}}
        for role, channels in CHANNELS.items():
            owner = data if role == 'lens' else obs[role]
            manifest['animations'][role] = _new_entry(owner, channels)
    animations = manifest['animations']
    # Blocking beats + breakdown/settle. Polish explicit curves, no preference edits.
    _keys(animations['hinge'], 'rotation_euler', 1,
          [(1, 0), (17, -.2), (33, -1), (49, -1.08), (65, -1), (81, -.2), (97, 0)], 'BEZIER')
    _keys(animations['orbit'], 'rotation_euler', 2, [(1, 0), (97, math.tau)], 'LINEAR')
    _keys(animations['lens'], 'lens', 0, [(1, 45), (97, 45)], 'CONSTANT')
    return manifest


def key_control_bone(rig, bone_name, *, manifest=None):
    """Explicitly authorize local X location keys on one existing rig control.

    Caller chooses a non-connected, unlocked control whose constraints make
    location meaningful. Does not change rotation mode, rig data or constraints.
    Existing animation requires this function's returned explicit manifest.
    """
    bpy = _context()
    if (not isinstance(rig, bpy.types.Object) or rig.type != 'ARMATURE'
            or bpy.context.scene.objects.get(rig.name) != rig
            or bpy.context.view_layer.objects.get(rig.name) != rig
            or type(bone_name) is not str):
        raise ValueError('explicit live rig and literal control bone required')
    _editable(rig)
    _editable(rig.data)
    if rig.data.users != 1 or len(rig.users_scene) != 1:
        raise ValueError('shared rig conflict')
    bone = rig.pose.bones.get(bone_name)
    if bone is None or bone.bone.use_connect or bone.lock_location[0]:
        raise ValueError('missing/connected/locked location control')
    if not (bpy.context.scene.frame_start <= 1 and bpy.context.scene.frame_end >= 49):
        raise ValueError('scene range must include 1..49')
    path = bone.path_from_id('location')
    channels = [(path, 0)]
    _animation_preflight(rig, manifest, channels)
    if manifest is None:
        manifest = _new_entry(rig, channels)
    _keys(manifest, path, 0, [(1, 0), (25, .2), (49, 0)], 'BEZIER')
    return manifest


def demonstration(manifest=None):
    from aiball3d.api_probe import api_probe
    from aiball3d.run_guard import guard
    from aiball3d.anim_audit import anim_audit
    import json
    for path in ('bpy.types.ActionChannelbag.fcurves', 'bpy.types.TrackToConstraint.up_axis'):
        probe = json.loads(api_probe('exists: ' + path, budget_s=2))
        if not probe['ok'] or not probe['truncated']['complete'] or not probe['data'].get('exists'):
            raise RuntimeError('required API unresolved: ' + path)
    preflight(manifest)
    with guard('animate workshop', checkpoint='none') as g:
        manifest = build(manifest)
    return {'manifest': manifest, 'guard': g.report(),
            'audit': anim_audit(list(manifest['objects'].values()))}


def verify_motion(manifest, *, allow_evaluation=False):
    """Optional Package 2 landmark verification; never called by the build.

    Explicit permission accepts frame/graph/restore handlers and persistent side
    effects. A hinge tip is a declared local point, not a mesh collision test.
    No floor or artistic speed threshold is inferred. Sample the orbit densely
    enough to avoid the duplicate-boundary full-turn alias; no seam verdict.
    """
    from aiball3d.motion_check import motion_check
    # Denial must precede even preflight and must not trigger pending evaluation.
    if allow_evaluation is not True:
        return motion_check([], frames=[], allow_evaluation=allow_evaluation)
    preflight(manifest)
    obs = manifest['objects']
    return motion_check([
        dict(object=obs['hinge'], bone=None, point='local', local=[2, 0, 0]),
        dict(object=obs['camera'], bone=None, point='origin', local=None),
    ], frames=[1, 17, 33, 49, 65, 81, 97], allow_evaluation=True)


if __name__ == '__main__':
    result = demonstration()
    print(result['guard'])
    print(result['audit'])
