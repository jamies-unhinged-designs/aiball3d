# SPDX-License-Identifier: GPL-3.0-or-later
"""Private bounded evaluated-point sampling. Time restoration is not rollback.

No eager Blender imports. Only plain numeric records leave a frame read; evaluated
Object/PoseBone RNA is reacquired after every frame_set and graph refresh.
"""
import math
import time

HANDLERS = ('frame_change_pre', 'frame_change_post',
            'depsgraph_update_pre', 'depsgraph_update_post')


class SamplingError(Exception):
    """Fixed public error code, never Blender exception text."""


def number(value, *, minimum=None, positive=False):
    try:
        return (type(value) in (int, float) and math.isfinite(value)
                and (minimum is None or value >= minimum) and (not positive or value > 0))
    except OverflowError:
        return False


def validate(probes, frames, contacts, floor_z, max_speed, max_angular_speed,
             tolerance, budget_s):
    if (type(probes) not in (list, tuple) or not 1 <= len(probes) <= 8
            or type(frames) not in (list, tuple) or not 1 <= len(frames) <= 32
            or any(not number(f) for f in frames)
            or len(set(frames)) != len(frames)
            or type(contacts) not in (list, tuple) or len(contacts) > 8
            or not number(tolerance, minimum=0) or not number(budget_s, minimum=0)
            or budget_s > 2 or (floor_z is not None and not number(floor_z))
            or any(v is not None and not number(v, positive=True)
                   for v in (max_speed, max_angular_speed))):
        raise SamplingError('invalid_input')
    for p in probes:
        if (type(p) is not dict or set(p) != {'object', 'bone', 'point', 'local'}
                or type(p['point']) is not str or p['point'] not in ('origin', 'local', 'head', 'tail')
                or (p['bone'] is not None and (type(p['bone']) is not str
                    or not p['bone'] or len(p['bone']) > 1024))):
            raise SamplingError('invalid_probe')
        if p['point'] in ('head', 'tail'):
            valid = p['bone'] is not None and p['local'] is None
        elif p['point'] == 'local':
            valid = (p['bone'] is None and type(p['local']) in (list, tuple)
                     and len(p['local']) == 3 and all(number(v) for v in p['local']))
        else:
            valid = p['bone'] is None and p['local'] is None
        if not valid:
            raise SamplingError('invalid_probe')
    ordered = sorted(frames)
    for c in contacts:
        if (type(c) is not dict or set(c) != {'probe', 'start', 'end', 'height_tolerance', 'slide_tolerance'}
                or type(c['probe']) is not int or not 0 <= c['probe'] < len(probes)
                or not number(c['start']) or not number(c['end']) or c['start'] >= c['end']
                or c['start'] not in ordered or c['end'] not in ordered
                or not number(c['height_tolerance'], minimum=0)
                or not number(c['slide_tolerance'], minimum=0)):
            raise SamplingError('invalid_contact')
    return ordered


def text(value):
    return value if len(value) <= 64 else {'text': value[:64], 'truncated': True}


def identity(obj):
    return {'uid': obj.session_uid, 'name': text(obj.name), 'id_type': obj.id_type}


def rotation(matrix):
    """Reject singular, reflected, sheared or nonuniform transforms as ambiguous."""
    columns = [tuple(float(v) for v in matrix.col[i][:3]) for i in range(3)]
    lengths = [math.hypot(*c) for c in columns]
    if (not all(number(x, positive=True) for x in lengths) or min(lengths) < 1e-12
            or max(lengths) - min(lengths) > 1e-5 * max(lengths)):
        return None
    axes = [tuple(v / n for v in c) for c, n in zip(columns, lengths)]
    if any(abs(sum(a*b for a, b in zip(axes[i], axes[j]))) > 1e-5
           for i, j in ((0, 1), (0, 2), (1, 2))):
        return None
    if matrix.to_3x3().determinant() <= 0:
        return None
    q = tuple(float(v) for v in matrix.to_quaternion())
    length = math.hypot(*q)
    return tuple(v / length for v in q) if number(length, positive=True) else None


def angle(a, b):
    """Sign-invariant shortest orientation difference; full turns can alias."""
    if a is None or b is None:
        return None
    na, nb = math.hypot(*a), math.hypot(*b)
    if not number(na, positive=True) or not number(nb, positive=True):
        return None
    dot = abs(sum((x / na) * (y / nb) for x, y in zip(a, b)))
    return 2 * math.acos(min(1.0, max(0.0, dot)))


def _unsupported(obj):
    # Bounded stored dependency inspection, not a compositor or simulator. Treat
    # all Geometry Nodes conservatively: hidden/nested simulation is not certified.
    queue, seen, records = [obj], set(), 0
    while queue:
        current = queue.pop()
        if current.session_uid in seen:
            continue
        seen.add(current.session_uid)
        records += 1
        if records > 256 or len(seen) > 64:
            return 'dependency_limit'
        if current.rigid_body or len(current.particle_systems):
            return 'history_dependent_simulation'
        if current.parent:
            queue.append(current.parent)
        for mod in current.modifiers:
            records += 1
            if records > 256:
                return 'dependency_limit'
            if mod.show_viewport and mod.type in ('CLOTH', 'SOFT_BODY', 'FLUID', 'NODES', 'DYNAMIC_PAINT'):
                return 'history_dependent_simulation'
        groups = [current.constraints]
        if current.type == 'ARMATURE' and current.pose:
            # Cap before collecting bone constraint collections.
            if len(current.pose.bones) > 256 - records:
                return 'dependency_limit'
            for bone in current.pose.bones:
                records += 1
                groups.append(bone.constraints)
        for group in groups:
            for con in group:
                records += 1
                if records > 256:
                    return 'dependency_limit'
                # Known built-in RNA field only; no path resolution or getters.
                if con.type in ('COPY_LOCATION', 'COPY_ROTATION', 'COPY_SCALE', 'COPY_TRANSFORMS',
                                'TRACK_TO', 'DAMPED_TRACK', 'LOCKED_TRACK', 'STRETCH_TO', 'CHILD_OF', 'IK'):
                    if con.target is not None:
                        queue.append(con.target)
    return None


def prepare(bpy, probes, frames):
    scene, view = bpy.context.scene, bpy.context.view_layer
    if bpy.context.mode.startswith('EDIT_'):
        raise SamplingError('edit_mode')
    if any(f < scene.frame_start or f > scene.frame_end for f in frames):
        raise SamplingError('frame_out_of_range')
    if not number(scene.render.fps, positive=True) or not number(scene.render.fps_base, positive=True):
        raise SamplingError('invalid_time_settings')
    prepared, seen = [], set()
    for p in probes:
        obj = p['object']
        if not isinstance(obj, bpy.types.Object):
            raise SamplingError('invalid_object')
        try:
            name, uid = obj.name, obj.session_uid
            if scene.objects.get(name) != obj or view.objects.get(name) != obj:
                raise SamplingError('object_not_in_view_layer')
            key = (uid, p['bone'], p['point'], tuple(p['local']) if p['local'] else None)
            if key in seen:
                raise SamplingError('duplicate_probe')
            seen.add(key)
            bone = None
            if p['bone'] is not None:
                if obj.type != 'ARMATURE' or not obj.pose:
                    raise SamplingError('invalid_bone')
                bone = obj.pose.bones.get(p['bone'])
                if bone is None:
                    raise SamplingError('invalid_bone')
            prepared.append(dict(name=name, uid=uid, subject=dict(identity(obj),
                bone=text(p['bone']) if p['bone'] is not None else None, point=p['point'],
                local=tuple(p['local']) if p['local'] is not None else None, library=identity(obj.library) if obj.library else None,
                override=obj.override_library is not None, users=obj.users),
                bone=p['bone'], point=p['point'], local=tuple(p['local']) if p['local'] is not None else None,
                data_uid=obj.data.session_uid if bone else None,
                bone_pointer=bone.bone.as_pointer() if bone else None,
                unsupported=_unsupported(obj)))
        except ReferenceError:
            raise SamplingError('stale_object') from None
    return scene, view, prepared


def _live(scene, view, p):
    obj = scene.objects.get(p['name'])
    if obj is None or obj.session_uid != p['uid'] or view.objects.get(p['name']) != obj:
        raise SamplingError('identity_changed')
    if p['bone'] is not None:
        if obj.type != 'ARMATURE' or obj.data.session_uid != p['data_uid'] or not obj.pose:
            raise SamplingError('identity_changed')
        bone = obj.pose.bones.get(p['bone'])
        if bone is None or bone.bone.as_pointer() != p['bone_pointer']:
            raise SamplingError('identity_changed')
    return obj


def _read_frame(bpy, scene, view, probes, scene_uid, view_pointer, frame, time_settings, extra_reader=None):
    graph = bpy.context.evaluated_depsgraph_get()  # Refresh may invoke handlers.
    if (bpy.context.scene.session_uid != scene_uid or bpy.context.view_layer.as_pointer() != view_pointer):
        raise SamplingError('context_changed')
    if (scene.render.fps, scene.render.fps_base, scene.frame_start, scene.frame_end) != time_settings:
        raise SamplingError('time_settings_changed')
    if not math.isclose(scene.frame_current + scene.frame_subframe, frame, abs_tol=1e-6, rel_tol=0):
        raise SamplingError('sample_time_changed')
    if bpy.context.mode.startswith('EDIT_'):
        raise SamplingError('context_changed')
    values = []
    from mathutils import Vector
    for p in probes:
        obj = _live(scene, view, p)
        unsupported = p['unsupported'] or _unsupported(obj)
        if unsupported:
            values.append((None, None, unsupported))
            continue
        ev = obj.evaluated_get(graph)
        matrix = ev.matrix_world
        if p['bone'] is not None:
            pb = ev.pose.bones.get(p['bone'])
            if pb is None:
                raise SamplingError('identity_changed')
            position = matrix @ (pb.head if p['point'] == 'head' else pb.tail)
            matrix = matrix @ pb.matrix
        else:
            position = matrix.translation if p['point'] == 'origin' else matrix @ Vector(p['local'])
        position = tuple(float(v) for v in position)
        if not all(number(v) for v in position):
            raise SamplingError('nonfinite_evaluation')
        q = rotation(matrix)
        values.append((position, q, None if q else 'rotation_ambiguous'))
    if extra_reader is not None:
        values.append(extra_reader(bpy, scene, view, graph, values))
    return values


def sample(bpy, scene, view, probes, frames, budget_s, extra_reader=None):
    """Return plain samples and explicit restoration evidence, including errors."""
    before = [scene.frame_current, scene.frame_subframe]
    scene_uid, view_pointer = scene.session_uid, view.as_pointer()
    # Freeze timing before any callback can change the meaning of velocities.
    time_settings = (scene.render.fps, scene.render.fps_base, scene.frame_start, scene.frame_end)
    state = dict(before=before, after=before[:], restoration_attempted=False,
                 restoration_succeeded=False, restoration_error=None, evaluation_occurred=False,
                 scene_side_effects='possible_not_rolled_back',
                 handlers={name: len(getattr(bpy.app.handlers, name)) for name in HANDLERS})
    samples, reasons, error = [], set(), None
    deadline = time.monotonic() + budget_s
    try:
        for frame in frames:
            if time.monotonic() >= deadline:
                reasons.add('budget')
                break
            state['evaluation_occurred'] = True
            integer = math.floor(frame)
            scene.frame_set(integer, subframe=frame - integer)
            values = _read_frame(bpy, scene, view, probes, scene_uid, view_pointer, frame, time_settings, extra_reader)
            samples.append((frame, values))
            reasons.update(reason for _, _, reason in values[:len(probes)] if reason)
            if time.monotonic() >= deadline:
                reasons.add('budget')
                break
    except SamplingError as exc:
        error = exc.args[0]
        reasons.add(error)
    except Exception:
        error = 'evaluation_error'
        reasons.add(error)
    finally:
        # Deliberately outside the sampling deadline; never suppress handlers.
        state['restoration_attempted'] = True
        state['evaluation_occurred'] = True  # Restoration itself evaluates.
        try:
            # Blender reports negative fractional time as trunc(frame) plus a
            # negative subframe, but frame_set accepts a nonnegative subframe.
            original_time = before[0] + before[1]
            original_integer = math.floor(original_time)
            scene.frame_set(original_integer, subframe=original_time - original_integer)
            state['after'] = [scene.frame_current, scene.frame_subframe]
            state['restoration_succeeded'] = state['after'] == before
            if not state['restoration_succeeded']:
                state['restoration_error'] = 'restoration_mismatch'
        except Exception:
            state['restoration_error'] = 'restoration_failed'
            try:
                state['after'] = [scene.frame_current, scene.frame_subframe]
            except Exception:
                state['after'] = None
        if state['restoration_error']:
            reasons.add(state['restoration_error'])
            error = error or state['restoration_error']
    return samples, state, reasons, error
