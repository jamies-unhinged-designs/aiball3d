# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded, stored-data-only animation inspection for Blender 5.2 LTS / 5.3.

No dependency graph, path resolution, curve evaluation or animation writes.
Import the callable directly; bpy is deliberately imported only on invocation.
"""
import json
import math
import threading
import time

from ._compat import is_supported_blender

MAX_BYTES = 3072
MAX_RECORDS = 4096
CHECKS = ('bindings', 'curves', 'nla', 'drivers', 'constraints')
OWNER_KEY = 'aiball3d_animation_owner'


class _Stop(Exception):
    pass


def _json(value):
    return json.dumps(value, ensure_ascii=True, separators=(',', ':'), sort_keys=True,
                      allow_nan=False)


def _validate(objects, checks, max_items, budget_s):
    if (type(objects) not in (list, tuple) or not 1 <= len(objects) <= 8
            or type(checks) not in (list, tuple) or not checks
            or any(type(c) is not str or c not in CHECKS for c in checks)
            or len(set(checks)) != len(checks)
            or type(max_items) is not int or not 0 <= max_items <= 64
            or type(budget_s) not in (int, float) or not 0 <= budget_s <= 2
            or not math.isfinite(budget_s)):
        raise _Stop('invalid_input')


class _Reader:
    def __init__(self, budget_s, scene, max_items):
        self.deadline = time.monotonic() + budget_s
        self.scene = scene
        self.max_items = max_items
        self.records = 0
        self.rows = []
        self.total = 0
        self.counts = dict.fromkeys(('PASS', 'FAIL', 'WARN', 'UNKNOWN'), 0)
        self.scan_reasons = set()
        self.output_reasons = set()

    def tick(self):
        if self.records >= MAX_RECORDS:
            raise _Stop('scan_limit')
        if time.monotonic() >= self.deadline:
            raise _Stop('budget')
        self.records += 1

    def walk(self, values):
        for value in values:
            self.tick()
            yield value

    def text(self, value):
        # Bound before encoding; JSON escaping keeps controls literal and safe.
        if len(value) > 96:
            self.output_reasons.add('text_limit')
            return {'text': value[:96], 'truncated': True}
        return value

    def ident(self, value):
        if value is None:
            return None
        return {'uid': value.session_uid, 'name': self.text(value.name),
                'id_type': value.id_type}

    def row(self, code, verdict, subject, observed, expected=None, reason='stored_metadata_only'):
        self.total += 1
        self.counts[verdict] += 1
        if len(self.rows) < self.max_items:
            self.rows.append(dict(code=code, verdict=verdict, subject=subject,
                                  observed=observed, expected=expected, reason=reason))
        else:
            self.output_reasons.add('item_limit')

    def library(self, value):
        return {'users': value.users, 'library': self.ident(value.library),
                'override': value.override_library is not None,
                'ownership_marker': self.text(value.get(OWNER_KEY))
                if type(value.get(OWNER_KEY)) is str else None}

    def curve(self, fc, subject, binding):
        keys = samples = 0
        lo = hi = vlo = vhi = previous = None
        jump = False
        interpolation, handles, modifiers = set(), set(), []
        for key in self.walk(fc.keyframe_points):
            x, y = map(float, key.co)
            lo = x if lo is None else min(lo, x)
            hi = x if hi is None else max(hi, x)
            vlo = y if vlo is None else min(vlo, y)
            vhi = y if vhi is None else max(vhi, y)
            jump |= previous is not None and abs(y - previous) > math.pi
            previous = y
            interpolation.add(key.interpolation)
            handles.update((key.handle_left_type, key.handle_right_type))
            keys += 1
        for point in self.walk(fc.sampled_points):
            x = float(point.co[0])
            lo = x if lo is None else min(lo, x)
            hi = x if hi is None else max(hi, x)
            samples += 1
        for mod in self.walk(fc.modifiers):
            modifiers.append({'type': mod.type, 'mute': mod.mute})
        facts = dict(binding=binding, path=self.text(fc.data_path), index=fc.array_index,
                     mute=fc.mute, keys=keys, samples=samples, action_time_range=[lo, hi],
                     interpolation=sorted(interpolation), handles=sorted(handles), modifiers=modifiers)
        self.row('CURVE', 'UNKNOWN', subject, facts)
        if lo is not None and (lo < self.scene.frame_start or hi > self.scene.frame_end):
            self.row('KEYS_OUTSIDE_SCENE_RANGE', 'WARN', subject,
                     {'path': self.text(fc.data_path), 'action_time_range': [lo, hi]},
                     [self.scene.frame_start, self.scene.frame_end], 'Action time; NLA remapping not composed')
        if keys > 1 and vlo == vhi:
            self.row('FLAT_KEYS', 'WARN', subject, self.text(fc.data_path), reason='May be an intentional hold; other motion sources unmeasured')
        if jump and fc.data_path.endswith('rotation_euler'):
            self.row('LARGE_EULER_DELTA', 'WARN', subject, self.text(fc.data_path), reason='May be an intended spin; no evaluated continuity claim')

    def binding(self, owner, action, slot, source, checks):
        subject = self.ident(owner)
        self.tick()
        slots = {}
        for candidate in self.walk(action.slots):
            slots[candidate.handle] = candidate.target_id_type
        handle = slot.handle if slot else None
        code, verdict = 'BINDING', 'PASS'
        if handle not in slots:
            code, verdict = 'MISSING_SLOT', 'FAIL'
        elif slots[handle] != owner.id_type:
            code, verdict = 'SLOT_TYPE_MISMATCH', 'FAIL'
        binding = {'source': source, 'action': self.ident(action),
                   'slot': None if slot is None else {'handle': handle,
                   'identifier': self.text(slot.identifier), 'target_id_type': slot.target_id_type}}
        if 'bindings' in checks or verdict == 'FAIL':
            self.row(code, verdict, subject, dict(binding, **self.library(action),
                     use_frame_range=action.use_frame_range,
                     manual_action_range=[action.frame_start, action.frame_end]),
                     'slot belongs to Action and matches owner ID type', 'structural_binding_only')
        bags = 0
        if verdict == 'FAIL':
            return
        for li, layer in enumerate(self.walk(action.layers)):
            for si, strip in enumerate(self.walk(layer.strips)):
                if strip.type != 'KEYFRAME':
                    self.row('UNSUPPORTED_ACTION_STRIP', 'UNKNOWN', subject, strip.type)
                    continue
                for bag in self.walk(strip.channelbags):
                    if bag.slot_handle != handle:
                        continue
                    bags += 1
                    location = dict(binding, layer=li, strip=si, bag_slot_handle=bag.slot_handle)
                    if not len(bag.fcurves) and 'bindings' in checks:
                        self.row('EMPTY_CHANNELBAG', 'WARN', subject, location, reason='Empty bag need not be broken animation')
                    if 'curves' in checks:
                        for fc in self.walk(bag.fcurves):
                            self.curve(fc, subject, location)
        if not bags and 'bindings' in checks:
            self.row('EMPTY_CHANNELBAG', 'WARN', subject, binding, reason='No bound bag; not proof of missing effective motion')

    def drivers(self, owner, ad):
        subject = self.ident(owner)
        for fc in self.walk(ad.drivers):
            driver = fc.driver
            variables = []
            for var in self.walk(driver.variables):
                targets = []
                for target in self.walk(var.targets):
                    targets.append({'id': self.ident(target.id), 'path': self.text(target.data_path),
                                    'bone': self.text(target.bone_target)})
                variables.append({'name': self.text(var.name), 'type': var.type, 'targets': targets})
            self.row('DRIVER', 'WARN', subject,
                     {'path': self.text(fc.data_path), 'index': fc.array_index, 'type': driver.type,
                      'stored_is_valid': driver.is_valid, 'mute': fc.mute, 'variables': variables},
                     reason='Presence and cached validity establish no causal or solver claim; expression unread')

    def constraints(self, obj):
        def inspect(con, bone=None):
            subject = {'owner': self.ident(obj), 'bone': self.text(bone) if bone else None,
                       'constraint': self.text(con.name)}
            supported = con.type in ('COPY_LOCATION', 'COPY_ROTATION', 'COPY_SCALE',
                                    'COPY_TRANSFORMS', 'TRACK_TO', 'DAMPED_TRACK', 'LOCKED_TRACK',
                                    'STRETCH_TO', 'CHILD_OF', 'IK')
            enabled = not con.mute and con.influence > 0
            target = con.target if supported else None
            sub = con.subtarget if supported else None
            sub_missing = False
            if supported and target is not None and sub:
                if target.type == 'ARMATURE':
                    sub_missing = target.data.bones.get(sub) is None
                elif target.type in ('MESH', 'LATTICE'):
                    sub_missing = target.vertex_groups.get(sub) is None
                else:
                    sub_missing = True
            missing = supported and enabled and (target is None or sub_missing)
            code, verdict = ('MISSING_TARGET', 'FAIL') if missing else ('CONSTRAINT', 'UNKNOWN')
            # IK can intentionally use no target (auto IK); do not claim a required binding.
            if con.type == 'IK' and target is None:
                code, verdict = 'IK_TARGET_UNSPECIFIED', 'UNKNOWN'
            self.row(code, verdict, subject,
                     {'type': con.type, 'mute': con.mute, 'influence': con.influence,
                      'target': self.ident(target), 'subtarget': self.text(sub) if sub else None,
                      'owner_space': con.owner_space, 'target_space': con.target_space,
                      'stored_is_valid': con.is_valid}, reason='structural target check only' if supported else 'unsupported_constraint_targets')
            if enabled and not con.is_valid:
                self.row('CACHED_CONSTRAINT_INVALID', 'WARN', subject, False, reason='Stored runtime flag; freshness/solver success unknown')
        for con in self.walk(obj.constraints):
            inspect(con)
        if obj.type == 'ARMATURE' and obj.pose is not None:
            for bone in self.walk(obj.pose.bones):
                for con in self.walk(bone.constraints):
                    inspect(con, bone.name)
        for mod in self.walk(obj.modifiers):
            if mod.type == 'ARMATURE':
                valid = mod.object is not None and mod.object.type == 'ARMATURE'
                enabled = mod.show_viewport or mod.show_render
                self.row('ARMATURE_BINDING', 'FAIL' if enabled and not valid else 'PASS',
                         self.ident(obj), {'modifier': self.text(mod.name), 'target': self.ident(mod.object),
                         'viewport': mod.show_viewport, 'render': mod.show_render},
                         'enabled modifier has Armature Object target', 'structural_binding_only')

    def owner(self, owner, checks):
        self.tick()
        subject = self.ident(owner)
        ad = owner.animation_data
        self.row('OWNER', 'UNKNOWN', subject, dict(self.library(owner),
                 animdata=None if ad is None else {
                 'use_nla': ad.use_nla, 'tweak_mode': ad.use_tweak_mode,
                 'blend': ad.action_blend_type, 'extrapolation': ad.action_extrapolation,
                 'influence': ad.action_influence}))
        if ad is None:
            return
        if ad.action is not None and ('bindings' in checks or 'curves' in checks):
            self.binding(owner, ad.action, ad.action_slot, 'active', checks)
        if any(c in checks for c in ('nla', 'bindings', 'curves')):
            for ti, track in enumerate(self.walk(ad.nla_tracks)):
                for si, strip in enumerate(self.walk(track.strips)):
                    if strip.type != 'CLIP':
                        self.row('UNSUPPORTED_NLA_STRIP', 'UNKNOWN', subject,
                                 {'track': ti, 'strip': si, 'type': strip.type}, reason='Nested/transition strips not traversed')
                        self.scan_reasons.add('unsupported_nla_strip')
                        continue
                    if 'nla' in checks:
                        self.row('NLA', 'UNKNOWN', subject,
                                 {'track': [ti, self.text(track.name)], 'strip': [si, self.text(strip.name)],
                                  'track_mute': track.mute, 'solo': track.is_solo, 'mute': strip.mute,
                                  'action': self.ident(strip.action),
                                  'action_state': self.library(strip.action) if strip.action else None,
                                  'slot_handle': strip.action_slot_handle,
                                  'slot_identifier': self.text(strip.action_slot.identifier) if strip.action_slot else None,
                                  'slot_target_id_type': strip.action_slot.target_id_type if strip.action_slot else None,
                                  'scene_range': [strip.frame_start, strip.frame_end],
                                  'action_range': [strip.action_frame_start, strip.action_frame_end],
                                  'scale': strip.scale, 'repeat': strip.repeat, 'blend': strip.blend_type,
                                  'extrapolation': strip.extrapolation, 'influence': strip.influence,
                                  'animated_time': strip.use_animated_time,
                                  'animated_influence': strip.use_animated_influence})
                    if strip.action is not None:
                        self.binding(owner, strip.action, strip.action_slot, f'nla:{ti}:{si}', checks)
        if 'drivers' in checks:
            self.drivers(owner, ad)


def _finish(result, reader, reasons):
    if reader is not None:
        reasons.update(reader.scan_reasons)
        output_reasons = reader.output_reasons
        result['data']['items'] = reader.rows
        result['summary']['verdict_counts'] = reader.counts
        result['summary']['observed_rows'] = reader.total
        result['summary']['counts_are_lower_bounds'] = bool(reasons)
        result['truncated']['total'] = None if reasons else reader.total
    else:
        output_reasons = set()
    observation = result['ok'] and not reasons
    result['summary']['observation_complete'] = observation
    rows = result['data'].setdefault('items', [])
    def update():
        result['summary']['output_complete'] = not output_reasons
        result['truncated'].update(shown=len(rows), complete=observation and not output_reasons,
                                   reasons=sorted(reasons | output_reasons))
    update()
    while len(_json(result).encode('utf-8')) > MAX_BYTES and rows:
        output_reasons.add('bytes')
        rows.pop()
        update()
    return _json(result)


def anim_audit(objects, *, checks=CHECKS, max_items=64, budget_s=0.1):
    """Return <=3072 bytes of static animation metadata for 1–8 live Objects.

    Budget is cooperative; individual RNA reads cannot be preempted. Output
    omissions do not erase observed verdict totals. No overall artistic verdict.
    """
    result = {'schema': 'blenderbot.result/0', 'tool': 'anim_audit', 'ok': True,
              'blender_version': None, 'library_version': '0.1.0', 'elapsed_s': None,
              'checks_run': [], 'summary': {'observation_complete': False, 'output_complete': True,
              'verdict_counts': dict.fromkeys(('PASS', 'FAIL', 'WARN', 'UNKNOWN'), 0)},
              'data': {}, 'error': None, 'truncated': {'shown': 0, 'total': None, 'complete': False,
              'reasons': [], 'narrow_by': ['objects', 'checks']}}
    reader, reasons = None, set()
    try:
        _validate(objects, checks, max_items, budget_s)
        if threading.current_thread() is not threading.main_thread():
            raise _Stop('main_thread_required')
        import bpy
        if not is_supported_blender(bpy.app.version):
            raise _Stop('unsupported_blender')
        result['blender_version'] = bpy.app.version_string
        scene, view = bpy.context.scene, bpy.context.view_layer
        seen, owners = set(), []
        if bpy.context.mode == 'EDIT_MESH' or bpy.context.mode.startswith('EDIT_'):
            raise _Stop('edit_mode')
        for obj in objects:  # input has already been capped at eight
            if not isinstance(obj, bpy.types.Object):
                raise _Stop('invalid_object')
            try:
                uid, name = obj.session_uid, obj.name
                if scene.objects.get(name) != obj or view.objects.get(name) != obj:
                    raise _Stop('object_not_in_view_layer')
                if uid in seen:
                    raise _Stop('duplicate_object')
                seen.add(uid)
                owners.append(obj)
            except ReferenceError:
                raise _Stop('stale_object') from None
        reader = _Reader(budget_s, scene, max_items)
        # At most eight Camera IDs; no scene/dependency search.
        camera_ids = set()
        for obj in objects:
            if obj.type == 'CAMERA' and obj.data.session_uid not in camera_ids:
                camera_ids.add(obj.data.session_uid)
                owners.append(obj.data)
        result['data'].update(time={'range': [scene.frame_start, scene.frame_end],
             'frame': scene.frame_current, 'subframe': scene.frame_subframe,
             'fps': scene.render.fps, 'fps_base': scene.render.fps_base,
             'seconds_per_frame': scene.render.fps_base / scene.render.fps},
             units={'distance': 'world BU', 'angle': 'radians',
                    'system': scene.unit_settings.system, 'scale_length': scene.unit_settings.scale_length},
             outside_coverage=['shape_keys', 'materials/nodes', 'recursive_dependencies', 'evaluated_motion'])
        result['data']['registered_handlers'] = {name: len(getattr(bpy.app.handlers, name))
            for name in ('frame_change_pre', 'frame_change_post',
                         'depsgraph_update_pre', 'depsgraph_update_post')}
        result['checks_run'] = [c for c in CHECKS if c in checks]
        for owner in owners:
            reader.owner(owner, checks)
            if isinstance(owner, bpy.types.Object) and 'constraints' in checks:
                reader.constraints(owner)
    except _Stop as exc:
        code = exc.args[0]
        reasons.add(code)
        if code not in ('budget', 'scan_limit'):
            result.update(ok=False, error={'type': code})
    except ImportError:
        reasons.add('blender_unavailable')
        result.update(ok=False, error={'type': 'blender_unavailable'})
    except Exception:
        reasons.add('backend_error')
        result.update(ok=False, error={'type': 'backend_error'})
    return _finish(result, reader, reasons)
