# SPDX-License-Identifier: GPL-3.0-or-later
"""T4: bounded observation of caller-owned operations, Blender 5.2 LTS / 5.3 main thread.

No operators, dependency-graph updates, file I/O, execution strings or recovery.
Exceptions propagate; catch outside the with statement, then call report().
Snapshots hold scalar copies, never RNA references. A guard is single-use.

All bpy.data ID collections are counted. Fingerprints cover common ID metadata
and FIELDS/LENGTHS below, plus bounded stored mesh positions/topology, not
arbitrary RNA, custom properties, node graphs, modifier internals or
evaluated/Edit Mode geometry. Unreported
changes outside that coverage remain unknown, even with complete snapshots.
Image buffers/dimensions are never read; unloaded file-image buffers are flagged
unknown. Exception messages use only a stored exact string argument, never
exception formatting callbacks; other messages use a fixed placeholder.
Limits are cooperative: a single Blender property read cannot be preempted.
Names, labels, paths and exception strings are untrusted JSON data.
"""

from itertools import islice
import hashlib
import json
import math
import struct
import threading
import time

from ._compat import is_supported_blender

MAX_BYTES = 3072
MAX_ITEMS = 20
MAX_DATABLOCKS = 20000
MAX_OBJECTS = 10000
MAX_TYPES = 64
MAX_GEOMETRY_ITEMS = 65536  # Global vertices + edges + polygons + loops per snapshot.
FIELDS = {
    'objects': ('type', 'location', 'rotation_mode', 'rotation_euler',
                'rotation_quaternion', 'rotation_axis_angle', 'scale',
                'delta_location', 'delta_rotation_euler', 'delta_rotation_quaternion',
                'delta_scale', 'hide_viewport', 'hide_render', 'display_type',
                'show_in_front', 'color', 'data', 'parent'),
    'materials': ('diffuse_color', 'metallic', 'roughness', 'use_nodes'),
    'lights': ('type', 'color', 'energy', 'shadow_soft_size'),
    'cameras': ('type', 'lens', 'ortho_scale', 'clip_start', 'clip_end'),
    'scenes': ('frame_current', 'frame_subframe', 'camera', 'world'),
    'worlds': ('color', 'use_nodes'),
    'collections': ('hide_viewport', 'hide_render', 'hide_select'),
    # Image.size can implicitly load a file. These metadata getters do not.
    'images': ('source', 'has_data'),
    'curves': ('dimensions', 'resolution_u', 'bevel_depth'),
}
LENGTHS = {
    'objects': ('modifiers', 'material_slots', 'constraints'),
    'meshes': ('vertices', 'edges', 'polygons', 'materials'),
    'curves': ('splines', 'materials'), 'armatures': ('bones',),
    'collections': ('objects', 'children'), 'scenes': ('objects',),
    'node_groups': ('nodes', 'links'),
}
WARNINGS = ['observed_fields_only; node/custom-property interiors unknown',
            'stored mesh positions/topology only; evaluated/Edit Mode geometry unknown',
            'image buffers/dimensions unknown; only source/has_data metadata checked',
            'checkpoint=none; no rollback, undo or recovery']


def _json(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(',', ':'))


def _text(value, limit=256):
    return value[:limit]


def _key(block):
    uid = getattr(block, 'session_uid', 0)
    return ('uid', str(uid)) if uid else ('pointer', str(block.as_pointer()))


def _identity(block):
    if block is None:
        return None
    kind, value = _key(block)
    identity = {'name': _text(block.name), kind: value}
    if len(block.name) > 256:
        identity['name_truncated'] = True
    return identity


def _value(value):
    if value is None or type(value) in (bool, int, str):
        return value
    if isinstance(value, float):
        # Stable sentinels permit comparisons without emitting NaN/Infinity.
        return value if math.isfinite(value) else str(value)
    if hasattr(value, 'session_uid'):
        return _key(value)
    return tuple(_value(v) for v in islice(value, 16))


def _fingerprint(block, kind):
    result = {'name': block.name, 'users': block.users,
              'use_fake_user': block.use_fake_user,
              'library': _key(block.library) if block.library else None}
    for field in FIELDS.get(kind, ()):
        result[field] = _value(getattr(block, field))
    for field in LENGTHS.get(kind, ()):
        result[field + '_count'] = len(getattr(block, field))
    return result


def _mesh_geometry(mesh, remaining, stopped):
    """All-or-nothing streaming hash; never retain or compare partial digests.

    Indexed order is significant. Each read/pack has constant size, including
    n-gons (read loop records, never copy polygon.vertices). No RNA survives.
    """
    if mesh.is_editmode:
        return None, 0, 'mesh_edit_mode_unknown'
    if mesh.is_evaluated:
        return None, 0, 'mesh_evaluated_unknown'
    collections = (mesh.vertices, mesh.edges, mesh.polygons, mesh.loops)
    sizes = tuple(len(c) for c in collections)
    if sum(sizes) > remaining:
        return None, 0, 'mesh_geometry_limit'
    digest = hashlib.blake2b(digest_size=32)
    digest.update(struct.pack('<4Q', *sizes))
    used = 0
    for kind, collection in enumerate(collections):
        for item in collection:
            if stopped():
                return None, used, 'mesh_geometry_deadline'
            if kind == 0:
                # Normalize signed zero; retain all other stored precision.
                value = struct.pack('<3d', *(v if v else 0.0 for v in item.co))
            elif kind == 1:
                value = struct.pack('<2Q', *item.vertices)
            elif kind == 2:
                value = struct.pack('<2Q', item.loop_start, item.loop_total)
            else:
                value = struct.pack('<2Q', item.vertex_index, item.edge_index)
            digest.update(value)
            used += 1
    if stopped():
        return None, used, 'mesh_geometry_deadline'
    return digest.hexdigest(), used, None


def _empty_snapshot():
    return {'counts': {}, 'records': {}, 'complete_types': set(),
            'scanned': 0, 'reasons': [], 'context': None, 'selected': None,
            'selection_complete': False, 'counts_complete': False}


def _snapshot(bpy, budget_s, max_items):
    snap = _empty_snapshot()
    deadline = time.monotonic() + budget_s
    geometry_remaining = MAX_GEOMETRY_ITEMS

    def stopped():
        if time.monotonic() >= deadline:
            if 'deadline' not in snap['reasons']:
                snap['reasons'].append('deadline')
            return True
        return False

    # RNA exposes a finite catalogue of bpy.data ID collections; no names are
    # used as code, expressions, paths or instructions.
    kinds = [p.identifier for p in islice(bpy.data.bl_rna.properties, MAX_TYPES)
             if p.type == 'COLLECTION' and p.identifier != 'all_ids']
    snap['counts_complete'] = len(bpy.data.bl_rna.properties) <= MAX_TYPES
    if not snap['counts_complete']:
        snap['reasons'].append('type_limit')
    for kind in kinds:
        try:
            snap['counts'][kind] = len(getattr(bpy.data, kind))
        except Exception:
            snap['reasons'].append('count_error:' + kind)
            snap['counts_complete'] = False

    # Avoid context.selected_objects, which allocates the entire selection.
    try:
        context = bpy.context
        layer = context.view_layer
        snap['context'] = {'mode': context.mode, 'active': _identity(layer.objects.active),
                           'scene': _identity(context.scene), 'view_layer': layer.name}
        selected = {}
        snap['selected'] = selected
        for index, obj in enumerate(layer.objects):
            if index >= min(max_items, MAX_OBJECTS) or stopped():
                snap['reasons'].append('selection_incomplete')
                break
            if obj.select_get(view_layer=layer):
                selected[_key(obj)] = _identity(obj)
        else:
            snap['selection_complete'] = True
    except Exception:
        snap['reasons'].append('context_error')

    # Objects first so a large material/image catalogue cannot starve them.
    kinds.sort(key=lambda kind: kind != 'objects')
    for kind in kinds:
        records = snap['records'][kind] = {}
        try:
            for index, block in enumerate(getattr(bpy.data, kind)):
                if (snap['scanned'] >= max_items or
                        (kind == 'objects' and index >= MAX_OBJECTS)):
                    if 'scan_limit' not in snap['reasons']:
                        snap['reasons'].append('scan_limit')
                    break
                if stopped():
                    break
                snap['scanned'] += 1
                identity = _identity(block)
                if 'pointer' in identity and 'pointer_identity' not in snap['reasons']:
                    snap['reasons'].append('pointer_identity')
                fields = _fingerprint(block, kind)
                if kind == 'meshes':
                    try:
                        shape, used, reason = _mesh_geometry(block, geometry_remaining, stopped)
                        geometry_remaining -= used
                    except Exception:
                        shape, reason = None, 'mesh_geometry_read_error'
                        geometry_remaining = 0  # Failed reads cannot reset the work allowance.
                    fields['geometry'] = shape
                    if reason and reason not in snap['reasons']:
                        snap['reasons'].append(reason)
                records[_key(block)] = (identity, fields)
                if (kind == 'images' and not fields['has_data'] and
                        fields['source'] in ('FILE', 'SEQUENCE', 'MOVIE', 'TILED') and
                        'image_buffer_unknown' not in snap['reasons']):
                    snap['reasons'].append('image_buffer_unknown')
            else:
                snap['complete_types'].add(kind)
        except Exception:
            snap['reasons'].append('read_error:' + kind)
    return snap


def _safe_snapshot(bpy, budget_s, max_items):
    try:
        return _snapshot(bpy, budget_s, max_items)
    except Exception:
        snap = _empty_snapshot()
        snap['reasons'] = ['snapshot_error']
        return snap


def _snapshot_summary(snap):
    return {'complete': (snap['counts_complete'] and
                         len(snap['complete_types']) == len(snap['counts']) and
                         not snap['reasons']),
            'counts_complete': snap['counts_complete'],
            'scanned': snap['scanned'], 'reasons': snap['reasons']}


def _error(exc, tb):
    clipped = []
    def text(value, limit):
        # Code/type names can themselves be str subclasses. Copy through the
        # builtin method before len/slicing, bypassing their Python callbacks.
        value = str.__str__(value)
        if len(value) > limit:
            clipped.append('error_text')
        return _text(value, limit)
    # Bypass exception __getattribute__/args overrides and metaclass name
    # getters. Never call str/repr/format, including for nested args payloads.
    args = BaseException.args.__get__(exc)
    if type(args) is tuple and len(args) == 1 and type(args[0]) is str:
        message = text(args[0], 512)
    else:
        message = '<exception message unavailable>'
        clipped.append('error_message_unavailable')
    name = type.__dict__['__name__'].__get__(type(exc))
    location = None
    for _ in range(128):
        if tb is None:
            break
        code = tb.tb_frame.f_code
        location = {'file': text(code.co_filename, 256), 'line': tb.tb_lineno,
                    'function': text(code.co_name, 128)}
        tb = tb.tb_next
    if tb is not None:
        clipped.append('traceback_limit')
    # Do not read source files or populate linecache (unbounded file reads).
    return ({'type': text(name, 128), 'message': message,
             'location': location, 'snippet': None, 'hint': None,
             'state_may_have_changed': True}, sorted(set(clipped)))


def _diff(before, after, budget_s):
    changes = {key: {} for key in ('added', 'removed', 'modified')}
    deadline = time.monotonic() + budget_s
    complete = True
    for kind in sorted(before['records'].keys() | after['records'].keys()):
        old, new = before['records'].get(kind, {}), after['records'].get(kind, {})
        for category, source, other, opposite in (
                ('added', new, old, before), ('removed', old, new, after),
                ('modified', new, old, None)):
            group = {'total': 0, 'items': []}
            for key, (identity, fields) in source.items():
                if time.monotonic() >= deadline:
                    return changes, False
                item = None
                if category == 'modified':
                    if key in other and fields != other[key][1]:
                        changed = sorted(f for f in fields
                            if fields[f] != other[key][1].get(f) and
                            (f != 'geometry' or (fields[f] is not None and
                                                other[key][1].get(f) is not None)))
                        if changed:
                            item = dict(identity, fields=changed)
                elif key not in other:
                    if kind in opposite['complete_types']:
                        item = identity
                    else:
                        complete = False  # Missing from a partial scan proves nothing.
                if item is not None:
                    group['total'] += 1
                    # Retain only observed scalar rows, bounded by the two
                    # snapshots (at most 2 * MAX_DATABLOCKS). No RNA survives.
                    group['items'].append(item)
                if group['total']:
                    changes[category][kind] = group
    return changes, complete


def _pack(result):
    # Packing must not consume the retained observation or affect later calls.
    result = dict(result, counts=dict(result['counts']),
                  changes={category: {kind: dict(group, items=group['items'][:MAX_ITEMS])
                                      for kind, group in kinds.items()}
                           for category, kinds in result['changes'].items()},
                  truncated=dict(result['truncated'],
                                 reasons=list(result['truncated']['reasons'])),
                  error=dict(result['error']) if result['error'] else None)
    if 'detail_scope' in result:
        result['detail_scope'] = dict(result['detail_scope'])
    # Keep totals and remove whole details, never cut serialized JSON.
    groups = [group for category in result['changes'].values() for group in category.values()]
    pending = [g['items'] for g in groups]
    result['truncated']['total'] = sum(g['total'] for g in groups)
    result['truncated']['shown'] = 0
    reasons = result['truncated']['reasons']
    offset = result.get('detail_scope', {}).get('offset', 0)
    if sum(len(items) for items in pending) < max(0, result['truncated']['total'] - offset):
        reasons.append('item_limit')

    def encode():
        trunc = result['truncated']
        trunc['omitted'] = trunc['total'] - trunc['shown']
        trunc['output_complete'] = (result['observation_complete'] and not reasons
                                    and trunc['shown'] == trunc['total'])
        if 'detail_scope' in result:
            end = offset + trunc['shown']
            result['detail_scope']['next_offset'] = (
                end if trunc['shown'] and end < trunc['total'] else None)
        return _json(result)
    for group in groups:
        group['items'] = []
    # Reserve room for the byte-omission marker while building the output.
    reasons.append('bytes')
    byte_omission = False
    while len(encode().encode('utf-8')) > MAX_BYTES:
        byte_omission = True
        if result['context'] is not None:
            result['context'] = None
        elif result['counts']:
            result['counts'].pop(next(reversed(result['counts'])))
        elif any(result['changes'].values()):
            for category in result['changes'].values():
                if category:
                    category.pop(next(reversed(category)))
                    break
        elif result['error'] and result['error']['message']:
            result['error']['message'] = ''
        elif result['error'] and result['error']['location']:
            result['error']['location'] = None
        elif result['snapshots'] is not None:
            # Snapshot reason lists have a fixed type cap, but can dominate
            # the envelope after repeated backend errors. Flag their omission.
            result['snapshots'] = None
        elif result['label']:
            result['label'] = result['label'][:len(result['label']) // 2]
        else:
            result['error']['type'] = result['error']['type'][:64]
    # At most MAX_BYTES worth of records are ever serialized. Once full, stop
    # instead of repeatedly encoding a potentially scene-sized detail payload.
    retained = {id(g) for category in result['changes'].values() for g in category.values()}
    full = False
    for group, items in zip(groups, pending):
        if id(group) not in retained:
            byte_omission = True
            continue
        for item in items:
            if full:
                byte_omission = True
                break
            group['items'].append(item)
            result['truncated']['shown'] += 1
            if len(encode().encode('utf-8')) > MAX_BYTES:
                group['items'].pop()
                result['truncated']['shown'] -= 1
                byte_omission = full = True
                break
    if not byte_omission:
        reasons.remove('bytes')
    return encode()


class guard:
    """with guard(label, checkpoint='none', *, budget_s=2, max_items=20000).

    report() returns <=3072 UTF-8 bytes of blenderbot.result/0 JSON after exit.
    budget_s (0..2) applies separately to each snapshot and the diff; max_items
    (0..20000) limits captured datablocks and scanned selection per snapshot.
    Body execution is neither timed out nor suppressed. ok describes the body;
    observation_complete separately describes scan/diff coverage. Unsupported
    checkpoints/invalid input raise ValueError before entering the body. Blender
    5.2 LTS / 5.3 and the main thread are required. Monitoring failures are reported and
    do not replace caller exceptions. No traceback/RNA references survive exit.
    """

    def __init__(self, label, checkpoint='none', *, budget_s=2.0, max_items=MAX_DATABLOCKS):
        if type(label) is not str or len(label) > 256:
            raise ValueError('invalid_guard_input; label must be a str of at most 256 characters')
        if type(checkpoint) is not str or checkpoint != 'none':
            raise ValueError('invalid_guard_input; only checkpoint=none is supported')
        if (type(budget_s) not in (int, float) or not math.isfinite(budget_s)
                or not 0 <= budget_s <= 2):
            raise ValueError('invalid_guard_input; budget_s must be a finite number in 0..2 seconds')
        if type(max_items) is not int or not 0 <= max_items <= MAX_DATABLOCKS:
            raise ValueError(
                f'invalid_guard_input; max_items must be an int in 0..{MAX_DATABLOCKS}'
            )
        self.label, self.budget_s, self.max_items = label, budget_s, max_items
        self._state = 'new'
        self._result = None
        self._report = None

    def __enter__(self):
        if self._state != 'new':
            raise RuntimeError('guard_is_single_use')
        if threading.current_thread() is not threading.main_thread():
            raise RuntimeError('main_thread_required')
        import bpy
        if not is_supported_blender(bpy.app.version):
            raise RuntimeError('unsupported_blender')
        self._state = 'running'
        self._bpy = bpy
        self._version = bpy.app.version_string
        self._before = _safe_snapshot(bpy, self.budget_s, self.max_items)
        self._started = time.monotonic()
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._state != 'running':
            raise RuntimeError('exit_requires_running_guard')
        elapsed = time.monotonic() - self._started
        try:
            after = _safe_snapshot(self._bpy, self.budget_s, self.max_items)
            error, reasons = _error(exc, tb) if exc is not None else (None, [])
            changes, diff_complete = _diff(self._before, after, self.budget_s)
            if not diff_complete:
                reasons.append('diff_incomplete')
            before = self._before
            snapshots = [_snapshot_summary(before), _snapshot_summary(after)]
            complete = diff_complete and all(s['complete'] for s in snapshots)
            context = None
            if before['context'] is not None and after['context'] is not None:
                context = {'before': before['context'], 'after': after['context'],
                           'mode_changed': before['context']['mode'] != after['context']['mode'],
                           'selection_changed': (before['selected'].keys() != after['selected'].keys()
                               if before['selection_complete'] and after['selection_complete']
                               else None),
                           'selected_counts': [len(s['selected']) if s['selected'] is not None
                                               else None for s in (before, after)],
                           'selection_complete': [s['selection_complete'] for s in (before, after)]}
            counts = {kind: [before['counts'].get(kind), after['counts'].get(kind),
                            after['counts'][kind] - before['counts'][kind]
                            if kind in before['counts'] and kind in after['counts'] else None]
                      for kind in sorted(before['counts'].keys() | after['counts'].keys())
                      if before['counts'].get(kind) or after['counts'].get(kind)}
            totals = [sum(s['counts'].values()) if s['counts_complete'] else None
                      for s in (before, after)]
            self._report = {
                'schema': 'blenderbot.result/0', 'tool': 'run_guard',
                'library_version': '0.1.0', 'blender': self._version,
                'ok': exc is None, 'label': self.label, 'elapsed_s': round(elapsed, 6),
                'checks_run': ['id_sets', 'observed_fields', 'counts', 'selection', 'mode'],
                'checkpoint': {'kind': 'none', 'path': None},
                'summary': {'objects': [s['counts'].get('objects') for s in (before, after)],
                            'datablocks': totals},
                'counts': counts, 'changes': changes, 'context': context,
                'snapshots': snapshots, 'observation_complete': complete,
                'truncated': {'shown': 0, 'total': 0, 'reasons': reasons},
                'warnings': WARNINGS, 'error': error}
            self._result = _pack(self._report)
        except Exception:
            self._report = None
            # A failed observer must not mask an operation failure or make a
            # successful body appear to have failed. No raw backend strings.
            error, reasons = _error(exc, tb) if exc is not None else (None, [])
            # Independent small envelope also handles a broken detail packer.
            # These field bounds fit even when every character is escaped.
            if error:
                error['type'] = error['type'][:32]
                error['message'] = error['message'][:32]
                if error['location']:
                    error['location']['file'] = error['location']['file'][:64]
                    error['location']['function'] = error['location']['function'][:16]
            self._result = _json({
                'schema': 'blenderbot.result/0', 'tool': 'run_guard',
                'library_version': '0.1.0', 'blender': self._version,
                'ok': exc is None, 'label': self.label[:16], 'elapsed_s': round(elapsed, 6),
                'checks_run': [], 'checkpoint': {'kind': 'none', 'path': None},
                'summary': {}, 'counts': {}, 'changes': {}, 'context': None,
                'snapshots': None, 'observation_complete': False,
                'truncated': {'shown': 0, 'total': 0,
                              'omitted': None, 'output_complete': False,
                              'reasons': reasons + ['observer_error', 'detail_omission']},
                'warnings': WARNINGS, 'error': error})
        finally:
            self._before = None
            self._bpy = None
            self._state = 'finished'
        return False

    def report(self, *, category=None, datablock_type=None, offset=0):
        """Return the default report, or page one observed category/type group.

        Both selectors are required for targeted retrieval; offset skips rows
        in that group's frozen observation order. Counts/summary and observation
        coverage remain global; truncated totals apply to the declared group.
        No script rerun or Blender reads occur. Missing groups are empty only
        within observed coverage. A failed observer has no retrievable details.
        """
        if self._state != 'finished':
            raise RuntimeError('report_requires_exited_guard')
        if (type(offset) is not int or not 0 <= offset <= 2 * MAX_DATABLOCKS
                or (category is None and (datablock_type is not None or offset != 0))
                or (category is not None and
                    (type(category) is not str or category not in ('added', 'removed', 'modified')
                     or type(datablock_type) is not str or not datablock_type.isidentifier()
                     or len(datablock_type) > 64))):
            raise ValueError('invalid_report_input')
        if category is None or self._report is None:
            return self._result
        changes = {key: {} for key in ('added', 'removed', 'modified')}
        group = self._report['changes'][category].get(datablock_type)
        if group is not None:
            changes[category][datablock_type] = dict(group, items=group['items'][offset:offset + MAX_ITEMS])
        return _pack(dict(self._report, changes=changes,
                          detail_scope={'category': category, 'datablock_type': datablock_type,
                                        'offset': offset, 'next_offset': None},
                          truncated=dict(self._report['truncated'],
                                         reasons=self._report['truncated']['reasons'] +
                                         (['offset'] if offset else []))))
