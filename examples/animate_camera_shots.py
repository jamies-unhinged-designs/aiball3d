# SPDX-License-Identifier: GPL-3.0-or-later
"""Three owned camera movements. No frame stepping, rendering, or scene reset.

build() creates IDs only when names are free. Keep the returned live manifest;
build(manifest) validates and returns it unchanged, so reruns never overwrite edits.
Frames 1..97 must already be in the scene range. Each shot is checked separately.
"""
import math

NAMES = ('Shot_FollowTarget', 'Shot_FollowCamera', 'Shot_OrbitTarget',
         'Shot_OrbitPivot', 'Shot_OrbitCamera', 'Shot_DollyTarget', 'Shot_DollyCamera')
OWNER = 'aiball3d.camera_shots.v1'
# Scene-frame edit boundaries; ordinary timeline markers are not cuts.
CUTS = (33, 65)


def build(manifest=None):
    import bpy
    import threading
    from aiball3d._compat import is_supported_blender
    if not is_supported_blender(bpy.app.version) or threading.current_thread() is not threading.main_thread() or bpy.context.mode != 'OBJECT':
        raise ValueError('Blender 5.2 LTS or 5.3 main thread and Object Mode required')
    scene = bpy.context.scene
    if scene.frame_start > 1 or scene.frame_end < 97:
        raise ValueError('scene range must include 1..97')
    if manifest is not None:
        if type(manifest) is not dict or set(manifest) != set(NAMES):
            raise ValueError('explicit manifest required')
        for name in NAMES:
            obj = manifest[name]
            if (scene.objects.get(name) != obj or bpy.context.view_layer.objects.get(name) != obj
                or obj.get('aiball3d_animation_owner') != OWNER or obj.library or obj.override_library
                or len(obj.users_scene) != 1):
                raise ValueError('manifest identity or ownership conflict')
        return manifest  # No mutation, including no re-keying of subsequently edited data.
    if any(bpy.data.objects.get(name) for name in NAMES) or any(bpy.data.cameras.get(name + '_Data') for name in NAMES):
        raise ValueError('name collision')
    obs = {}
    for name in NAMES:
        data = bpy.data.cameras.new(name + '_Data') if name.endswith('Camera') else None
        obj = bpy.data.objects.new(name, data)
        obj['aiball3d_animation_owner'] = OWNER
        obj['aiball3d_source_script'] = 'examples/animate_camera_shots.py'
        scene.collection.objects.link(obj)
        obs[name] = obj
    follow, fc = obs['Shot_FollowTarget'], obs['Shot_FollowCamera']
    orbit, pivot, oc = obs['Shot_OrbitTarget'], obs['Shot_OrbitPivot'], obs['Shot_OrbitCamera']
    dolly, dc = obs['Shot_DollyTarget'], obs['Shot_DollyCamera']
    for camera, target in ((fc, follow), (oc, orbit), (dc, dolly)):
        camera.location = (0, -8, 3)
        con = camera.constraints.new('TRACK_TO')
        con.target, con.track_axis, con.up_axis = target, 'TRACK_NEGATIVE_Z', 'UP_Y'
        camera.data.lens = 45
    oc.parent = pivot
    # Parallel translations follow a moving target; pivot produces a true orbit.
    for obj, path, index, beats in (
        (follow, 'location', 0, [(1, 0), (32, 4)]),
        (fc, 'location', 0, [(1, 0), (32, 4)]),
        (pivot, 'rotation_euler', 2, [(33, 0), (64, math.tau)]),
        (dc, 'location', 1, [(65, -8), (81, -4), (97, -4)]),
        (dc.data, 'lens', 0, [(65, 45), (97, 45)]),
    ):
        action = bpy.data.actions.new('Shot_Action_' + obj.name)
        action['aiball3d_animation_owner'] = OWNER
        slot = action.slots.new(id_type=obj.id_type, name=obj.name)
        strip = action.layers.new('Shot').strips.new(type='KEYFRAME')
        curve = strip.channelbags.new(slot).fcurves.new(data_path=path, index=index)
        for frame, value in beats:
            key = curve.keyframe_points.insert(frame, value)
            key.interpolation = 'LINEAR'
        curve.update()
        animation = obj.animation_data_create()
        animation.action, animation.action_slot = action, slot
    return obs


def verify(manifest, *, allow_evaluation=False):
    from aiball3d.shot_check import shot_check
    if allow_evaluation is not True:
        return shot_check(None, [], frames=[], allow_evaluation=False)
    obs = build(manifest)
    return {name: shot_check(obs['Shot_' + name + 'Camera'],
            [dict(object=obs['Shot_' + name + 'Target'], bone=None, point='origin', local=None)],
            frames={'Follow': [1, 16, 32], 'Orbit': [33, 41, 49, 57, 64],
                    'Dolly': [65, 73, 81, 89, 97]}[name], allow_evaluation=True)
            for name in ('Follow', 'Orbit', 'Dolly')}
