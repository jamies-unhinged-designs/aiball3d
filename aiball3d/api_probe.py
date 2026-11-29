# SPDX-License-Identifier: GPL-3.0-or-later
"""T1: bounded metadata discovery, Blender 5.2 LTS / 5.3 main thread, SE0/FE0.

Strict paths select RNA metadata, never Python expressions or live property
values. Operator discovery calls get_rna_type only (never poll/execute/invoke).
GN discovery describes node-group interface inputs, not evaluated values.
No dependency graph access, user property getters, files or network calls.
"""

from itertools import islice
from inspect import getattr_static
import json
import math
import re
import threading
import time

from ._compat import API_CHANGES, is_supported_blender

MAX_BYTES = 2048
MAX_SCAN = 256
MAX_ITEMS = 64
MAX_ENUM = 8
MAX_ARRAY = 16
_IDENT = r'[A-Za-z][A-Za-z0-9_]{0,127}'
_TYPE = re.compile(r'bpy\.types\.(' + _IDENT + r')(?:\.(' + _IDENT + r'))?\Z')
_OP = re.compile(r'bpy\.ops\.(' + _IDENT + r')\.(' + _IDENT +
                 r')(?:\.(' + _IDENT + r'))?\Z')


class _Stop(Exception):
    pass


def _json(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(',', ':'))


def _request(query, registered_by, max_items, enum_limit, budget_s):
    if (type(query) is not str or not 0 < len(query) <= 512
            or type(max_items) is not int or not 0 <= max_items <= MAX_ITEMS
            or type(enum_limit) is not int or not 0 <= enum_limit <= MAX_ENUM
            or type(budget_s) not in (int, float) or not 0 <= budget_s <= 2):
        raise _Stop('invalid_input')
    if registered_by is not None or query.startswith('list:'):
        raise _Stop('unsupported_query')
    mode, path = 'inspect', query.strip()
    for prefix, kind in (('exists:', 'exists'), ('mod-inputs:', 'mod_inputs')):
        if path.startswith(prefix):
            mode, path = kind, path[len(prefix):].strip()
            break
    if mode == 'mod_inputs':
        # Literal names, no expression evaluation, escaping or partial matching.
        parts = path.split('/')
        if (len(parts) != 2 or any(not p or len(p) > 128 or p != p.strip()
                                 or any(ord(c) < 32 or ord(c) == 127 for c in p)
                                 for p in parts)):
            raise _Stop('ambiguous_modifier_path')
        return mode, path, parts
    if len(path) > 256:
        raise _Stop('invalid_path')
    match = _TYPE.fullmatch(path)
    if match:
        return mode, path, ('rna', *match.groups())
    match = _OP.fullmatch(path)
    if match:
        return mode, path, ('operator', *match.groups())
    raise _Stop('unsupported_path')


def _text(value, reasons, limit=120):
    # Never stringify arbitrary objects, including Blender ID defaults.
    if type(value) is not str:
        raise _Stop('unsupported_metadata')
    if len(value) > limit:
        reasons.add('text_limit')
    return value[:limit]


def _scalar(value, reasons):
    if value is None or type(value) in (bool, int):
        return value
    if type(value) is float:
        if math.isfinite(value):
            return value
        reasons.add('nonfinite_default')
        return None
    if type(value) is str:
        return _text(value, reasons)
    reasons.add('default_unavailable')
    return None


def _property(prop, enum_limit, reasons, check):
    check()
    kind = prop.type
    row = dict(name=_text(prop.identifier, reasons, 128), type=kind,
               default=None, readonly=bool(prop.is_readonly),
               description=_text(prop.description, reasons))
    if kind in ('POINTER', 'COLLECTION'):
        row['default_kind'] = 'not_applicable'
        fixed = prop.fixed_type
        row['target'] = None if fixed is None else _text(fixed.identifier, reasons, 128)
    elif kind == 'ENUM':
        # Static metadata cannot resolve context-dependent enum callbacks.
        row['enum_scope'] = 'static'
        options = prop.enum_items_static
        raw_total = len(options)
        total = 0
        row['enum'] = []
        for item in islice(options, MAX_SCAN):
            check()
            # Empty identifiers are UI headings/separators, not enum choices.
            if not item.identifier:
                continue
            total += 1
            if len(row['enum']) < enum_limit:
                row['enum'].append(_text(item.identifier, reasons, 128))
        row['enum_total'] = total if raw_total <= MAX_SCAN else None
        if raw_total > MAX_SCAN:
            reasons.add('enum_scan_limit')
        if total > len(row['enum']):
            reasons.add('enum_limit')
        if not total:
            reasons.add('enum_options_unavailable')
            row['default_kind'] = 'unavailable'
        elif prop.is_enum_flag:
            # Default flags are a bounded subset of the static identifiers.
            values = prop.default_flag
            if len(values) > MAX_SCAN:
                row['default'] = None
                reasons.add('default_unavailable')
            else:
                row['default'] = [_text(v, reasons, 128) for v in sorted(values)[:MAX_ENUM]]
                if len(values) > MAX_ENUM:
                    reasons.add('enum_default_limit')
        else:
            row['default'] = _scalar(prop.default, reasons)
    elif kind in ('BOOLEAN', 'INT', 'FLOAT', 'STRING'):
        length = prop.array_length if kind != 'STRING' else 0
        if length:
            row['array_length'] = length
            row['default'] = [_scalar(v, reasons) for v in islice(prop.default_array, MAX_ARRAY)]
            if length > MAX_ARRAY:
                reasons.add('array_limit')
        else:
            row['default'] = _scalar(prop.default, reasons)
    else:
        reasons.add('default_unavailable')
    return row


def _resolve(bpy, parts):
    if parts[0] == 'rna':
        cls = getattr(bpy.types, parts[1], None)
        if cls is None:
            return None, 'type_not_found'
        # bpy.types also exposes non-RNA Python types; no general attributes.
        rna = getattr(cls, 'bl_rna', None)
        if rna is None:
            raise _Stop('unsupported_rna_type')
        selected = parts[-1]
        if (selected and rna.properties.get(selected) is None
                and rna.functions.get(selected) is None
                and getattr_static(cls, selected, None) is not None):
            # An existing Python attribute outside RNA is unsupported, not an
            # absent API. Static inspection never invokes its descriptor.
            raise _Stop('unsupported_member')
        return rna, 'property_not_found'
    try:
        return getattr(getattr(bpy.ops, parts[1]), parts[2]).get_rna_type(), 'argument_not_found'
    except (KeyError, AttributeError):
        return None, 'operator_not_found'


def _properties(rna, selected, result, enum_limit, max_items, reasons, check):
    props = rna.properties
    if selected:
        prop = props.get(selected)
        if prop is None:
            raise _Stop('property_not_found')
        result['truncated']['total'] = 1
        if max_items:
            result['data']['items'].append(_property(prop, enum_limit, reasons, check))
        else:
            reasons.add('item_limit')
        return
    # Do not traverse functions, pointer types, subclasses or inherited graphs.
    total = len(props)
    result['truncated']['total'] = total
    candidates = []
    for prop in islice(props, MAX_SCAN):
        check()
        candidates.append(prop)
    candidates.sort(key=lambda p: p.identifier)
    if total > MAX_SCAN:
        reasons.add('scan_limit')
    if total > max_items:
        reasons.add('item_limit')
    for prop in candidates[:max_items]:
        result['data']['items'].append(_property(prop, enum_limit, reasons, check))


def _mod_inputs(bpy, parts, result, max_items, reasons, check):
    obj = bpy.context.scene.objects.get(parts[0])
    if obj is None:
        raise _Stop('object_not_found')
    mod = obj.modifiers.get(parts[1])
    if mod is None:
        raise _Stop('modifier_not_found')
    if mod.type != 'NODES' or mod.node_group is None:
        raise _Stop('unsupported_modifier')
    group = mod.node_group
    data = result['data']
    data['scope'] = 'node_group_interface_inputs'
    data['object'] = {'name': _text(obj.name, reasons, 128), 'uid': str(obj.session_uid)}
    data['modifier'] = _text(mod.name, reasons, 128)
    data['node_group'] = {'name': _text(group.name, reasons, 128), 'uid': str(group.session_uid)}
    data['values'] = 'not_inspected'
    interface = group.interface.items_tree
    count = 0
    for item in islice(interface, MAX_SCAN):
        check()
        if item.item_type != 'SOCKET' or item.in_out != 'INPUT':
            continue
        count += 1
        if len(data['items']) < max_items:
            # Metadata only. Socket defaults and modifier input values may be
            # Python-defined getters; deliberately do not read them here.
            data['items'].append(dict(identifier=_text(item.identifier, reasons, 128),
                                      name=_text(item.name, reasons, 128),
                                      type=_text(item.socket_type, reasons, 128),
                                      description=_text(item.description, reasons)))
    result['truncated']['total'] = count if len(interface) <= MAX_SCAN else None
    data['inputs_observed'] = count
    if len(interface) > MAX_SCAN:
        reasons.add('scan_limit')
    if count > max_items:
        reasons.add('item_limit')


def _pack(result, reasons):
    trunc = result['truncated']
    trunc['shown'] = len(result['data']['items'])
    trunc['reasons'] = sorted(reasons)
    trunc['complete'] = result['ok'] and not reasons
    if len(_json(result).encode('utf-8')) > MAX_BYTES:
        reasons.add('bytes')
        trunc['reasons'] = sorted(reasons)
        trunc['complete'] = False
        while result['data']['items'] and len(_json(result).encode('utf-8')) > MAX_BYTES:
            result['data']['items'].pop()
            trunc['shown'] -= 1
        if len(_json(result).encode('utf-8')) > MAX_BYTES:
            # Bounded but heavily escaped GN names can overflow even the header.
            result['data'] = {'items': []}
    return _json(result)


def api_probe(query, *, registered_by=None, max_items=8, enum_limit=8, budget_s=0.05):
    """Return deterministic compact JSON, at most 2,048 UTF-8 bytes.

    Supports bpy.types.Type[.property], bpy.ops.module.operator[.argument],
    exists: <same path>, mod-inputs: <exact scene object>/<exact modifier>.
    exists also recognizes RNA functions (signatures are unsupported).
    list:/registered_by, function inspection, instances, general traversal and
    ambiguous modifier names containing '/' are unsupported. RNA enums are
    static options only; GN output is interface metadata only, never values.

    Work: <=256 properties/interface items, <=64 rows, <=8 enum options,
    <=16 array defaults, <=120 description characters, no recursion. budget_s
    is cooperative (0..2 seconds), not preemptive. elapsed_s is null to preserve
    byte-for-byte determinism; benchmark elapsed time at the caller.
    """
    started = time.monotonic()
    result = dict(schema='blenderbot.result/0', tool='api_probe', ok=True,
                  blender_version=None, library_version='0.1.0', elapsed_s=None,
                  checks_run=[], data={'items': []},
                  truncated=dict(shown=0, total=None, complete=False, reasons=[],
                                 narrow_by='Use an exact property/argument or smaller max_items/enum_limit.'),
                  error=None)
    reasons = set()

    def check():
        if time.monotonic() - started >= budget_s:
            raise _Stop('budget')

    try:
        mode, path, parts = _request(query, registered_by, max_items, enum_limit, budget_s)
        if threading.current_thread() is not threading.main_thread():
            raise _Stop('main_thread_required')
        import bpy

        if not is_supported_blender(bpy.app.version):
            raise _Stop('unsupported_blender')
        result['blender_version'] = bpy.app.version_string
        check()
        result['data']['kind'] = mode if mode != 'inspect' else parts[0]
        if mode == 'mod_inputs':
            _mod_inputs(bpy, parts, result, max_items, reasons, check)
        else:
            result['data']['path'] = path
            rna, missing = _resolve(bpy, parts)
            selected = parts[-1]
            prop = rna.properties.get(selected) if rna is not None and selected else None
            function = (rna.functions.get(selected) if rna is not None and selected
                        and parts[0] == 'rna' and prop is None else None)
            exists = rna is not None and (not selected or prop is not None or function is not None)
            if mode == 'exists':
                result['truncated']['total'] = 0
                result['data']['scope'] = 'rna_types_properties_functions_and_operators'
                result['data'].update(exists=exists, hint=None, since=None, replacement=None)
                if not exists and path in API_CHANGES:
                    result['data'].update(API_CHANGES[path])
            else:
                if function is not None:
                    raise _Stop('unsupported_function')
                if not exists:
                    raise _Stop(missing)
                _properties(rna, selected, result, enum_limit, max_items, reasons, check)
        check()
        result['checks_run'] = [mode if mode != 'inspect' else 'rna_metadata']
    except _Stop as exc:
        code = exc.args[0]
        reasons.add(code)
        if code != 'budget':
            result['ok'] = False
            result['error'] = {'type': code}
    except ImportError:
        result['ok'] = False
        result['error'] = {'type': 'blender_unavailable'}
        reasons.add('blender_unavailable')
    except Exception:
        result['ok'] = False
        result['error'] = {'type': 'backend_error'}
        reasons.add('backend_error')
    return _pack(result, reasons)
