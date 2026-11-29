# SPDX-License-Identifier: GPL-3.0-or-later
"""T9: bounded, read-only Blender 5.2 LTS / 5.3 modifier and node-tree inspection."""
import hashlib
import json
import math
import threading
import time
from itertools import islice

from ._compat import is_supported_blender

MAX_BYTES = 2048
_MAX_ROWS = 128
_MAX_TEXT = 128
_MAX_ARRAY = 16
_SKIP = {'rna_type', 'name', 'type', 'bl_idname', 'bl_label', 'label', 'location',
         'width', 'height', 'dimensions', 'select', 'show_options', 'show_preview',
         'show_texture', 'hide', 'color', 'use_custom_color', 'parent', 'node_tree',
         'inputs', 'outputs', 'internal_links', 'panel_states', 'interface', 'execution_time',
         'persistent_uid', 'show_expanded', 'is_active', 'is_override_data',
         'use_pin_to_last', 'node_group', 'properties'}


def _json(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _hash(data):
    return hashlib.sha256(_json(data).encode('utf-8')).hexdigest()


class _Stop(Exception):
    pass


class _Reader:
    def __init__(self, budget):
        self.end = time.monotonic() + budget
        self.reasons = set()
        self.rows = 0

    def check(self):
        if time.monotonic() >= self.end:
            raise _Stop('budget')

    def row(self):
        self.check()
        self.rows += 1
        if self.rows > _MAX_ROWS:
            raise _Stop('row_limit')

    def text(self, value):
        if type(value) is not str:
            self.reasons.add('unsupported_text')
            return None
        if len(value) > _MAX_TEXT:
            self.reasons.add('text_limit')
            return value[:_MAX_TEXT]
        return value

    def value(self, value, array=False):
        if value is None or type(value) in (bool, int):
            return value
        if type(value) is float:
            if math.isfinite(value):
                return value
            self.reasons.add('nonfinite_value')
            return None
        if type(value) is str:
            return self.text(value)
        if array:
            try:
                if len(value) <= _MAX_ARRAY:
                    return [self.value(v) for v in value]
                self.reasons.add('array_limit')
                return None
            except (TypeError, AttributeError):
                pass
        self.reasons.add('unsupported_value')
        return None

    def numeric_array(self, value, size):
        """Read a fixed-size numeric sequence without recursive expansion."""
        try:
            if len(value) != size:
                self.reasons.add('unsupported_value')
                return None
            result = []
            for index in range(size):
                self.check()
                number = value[index]
                if type(number) not in (int, float):
                    self.reasons.add('unsupported_value')
                    return None
                result.append(self.value(number))
            return result
        except (TypeError, AttributeError, IndexError, KeyError):
            self.reasons.add('unsupported_value')
            return None

    def socket_value(self, value, socket_type, array=False):
        if socket_type in ('ROTATION', 'NodeSocketRotation'):
            # Blender socket rotations are XYZ Euler angles, in radians.
            return self.numeric_array(value, 3)
        if socket_type in ('MATRIX', 'NodeSocketMatrix'):
            try:
                size = len(value)
                if size == 16:
                    return self.numeric_array(value, 16)
                if size == 4:
                    return [self.numeric_array(value[r], 4) for r in range(4)]
            except (TypeError, AttributeError, IndexError, KeyError):
                pass
            self.reasons.add('unsupported_value')
            return None
        if socket_type in ('OBJECT', 'COLLECTION', 'MATERIAL', 'IMAGE',
                           'NodeSocketObject', 'NodeSocketCollection', 'NodeSocketMaterial', 'NodeSocketImage'):
            return self.pointer(value)
        return self.value(value, array)

    def pointer(self, value):
        if value is None:
            return None
        import bpy
        for name in ('Object', 'Collection', 'Material', 'Image'):
            if isinstance(value, getattr(bpy.types, name)):
                return {'type': name, 'name': self.text(value.name)}
        self.reasons.add('unsupported_pointer')
        return {'status': 'unsupported_pointer'}

    def properties(self, item):
        result = {}
        props = item.bl_rna.properties
        if len(props) > _MAX_ROWS:
            self.reasons.add('property_limit')
        for prop in islice(props, _MAX_ROWS):
            self.check()
            key = prop.identifier
            if key in _SKIP or key.startswith('bl_'):
                continue
            if prop.is_runtime:
                self.reasons.add('runtime_property_uninspected')
                result[self.text(key)] = {'status': 'runtime_property_uninspected'}
                continue
            if prop.is_readonly and prop.type not in ('POINTER', 'COLLECTION'):
                continue
            if prop.type in ('BOOLEAN', 'INT', 'FLOAT', 'STRING', 'ENUM'):
                try:
                    value = getattr(item, key)
                    array = prop.type != 'STRING' and prop.array_length > 0 if prop.type != 'ENUM' else False
                    if array:
                        default = self.value(prop.default_array, True)
                        value = self.value(value, True)
                    elif prop.type == 'ENUM' and prop.is_enum_flag:
                        if len(value) > _MAX_ROWS or len(prop.default_flag) > _MAX_ROWS:
                            self.reasons.add('enum_flag_limit')
                            result[self.text(key)] = {'status': 'enum_flag_limit'}
                            continue
                        value = [self.text(v) for v in sorted(value)]
                        default = [self.text(v) for v in sorted(prop.default_flag)]
                    else:
                        default = self.value(prop.default)
                        value = self.value(value)
                    if value != default:
                        result[self.text(key)] = value
                except (AttributeError, TypeError, ValueError, RuntimeError):
                    self.reasons.add('property_unavailable')
                    result[self.text(key)] = {'status': 'unavailable'}
            elif prop.type == 'POINTER':
                try:
                    # Inactive Bevel custom profiles do not affect its settings.
                    if (key == 'custom_profile' and item.bl_rna.identifier == 'BevelModifier'
                            and item.profile_type != 'CUSTOM'):
                        result[self.text(key)] = {'status': 'inactive'}
                        continue
                    value = getattr(item, key)
                    if value is not None:
                        result[self.text(key)] = self.pointer(value)
                except (AttributeError, TypeError, RuntimeError):
                    self.reasons.add('property_unavailable')
                    result[self.text(key)] = {'status': 'unavailable'}
            elif prop.type == 'COLLECTION':
                try:
                    # Empty collections contain no settings to expand.
                    if len(getattr(item, key)):
                        self.reasons.add('unsupported_collection')
                        result[self.text(key)] = {'status': 'unsupported_collection'}
                except (AttributeError, TypeError, RuntimeError):
                    self.reasons.add('property_unavailable')
                    result[self.text(key)] = {'status': 'unavailable'}
            else:
                self.reasons.add('unsupported_property')
                result[self.text(key)] = {'status': 'unsupported_property'}
        return result

    def node(self, node):
        self.row()
        entry = {'name': self.text(node.name), 'type': self.text(node.bl_idname)}
        if node.type == 'CUSTOM':
            self.reasons.add('custom_node')
            entry['status'] = 'custom_node'
            return entry
        props = self.properties(node)
        if props:
            entry['settings'] = props
        nested = getattr(node, 'node_tree', None)
        if nested is not None:
            entry['group'] = self.text(nested.name)
        values = {}
        for direction in ('inputs', 'outputs'):
            sockets = getattr(node, direction)
            if len(sockets) > _MAX_ROWS:
                self.reasons.add('socket_limit')
            for socket in islice(sockets, _MAX_ROWS):
                self.row()
                key = direction[0] + ':' + self.text(socket.identifier)
                if socket.type == 'CUSTOM':
                    # Unlinked extension placeholders have no value in 5.2 LTS / 5.3.
                    # Keep linked, value-bearing and other custom sockets explicit.
                    if (socket.bl_rna.identifier == 'NodeSocketVirtual'
                            and socket.identifier == '__extend__'
                            and not socket.is_linked
                            and socket.bl_rna.properties.get('default_value') is None):
                        continue
                    self.reasons.add('unsupported_socket')
                    values[key] = {'status': 'unsupported_socket'}
                    continue
                prop = socket.bl_rna.properties.get('default_value')
                if prop is not None and prop.is_runtime:
                    self.reasons.add('runtime_property_uninspected')
                    continue
                if prop is None:
                    if socket.type == 'MATRIX':
                        values[key] = {'status': 'no_default'}
                    continue
                try:
                    value = getattr(socket, 'default_value')
                    if prop.type == 'POINTER':
                        value = self.pointer(value)
                        default = None
                    elif prop.type in ('BOOLEAN', 'INT', 'FLOAT', 'STRING', 'ENUM'):
                        array = prop.type not in ('STRING', 'ENUM') and prop.array_length > 0
                        value = self.socket_value(value, socket.type, array)
                        raw_default = prop.default_array if array else prop.default
                        default = self.socket_value(raw_default, socket.type, array)
                    else:
                        self.reasons.add('unsupported_socket')
                        values[key] = {'status': 'unsupported_socket'}
                        continue
                    if value != default:
                        values[key] = value
                except (AttributeError, TypeError, ValueError, RuntimeError):
                    self.reasons.add('socket_unavailable')
        if values:
            entry['values'] = values
        return entry

    def tree(self, tree, node_name=None):
        trees = []
        pending = [tree]
        seen = set()
        while pending:
            self.check()
            group = pending.pop(0)
            if group.bl_idname not in ('GeometryNodeTree', 'ShaderNodeTree', 'CompositorNodeTree'):
                self.reasons.add('unsupported_tree')
                continue
            if node_name is not None:
                node = group.nodes.get(node_name)
                if node is None:
                    raise _Stop('node_not_found')
                return [{'name': self.text(group.name), 'type': self.text(group.bl_idname),
                         'nodes': [self.node(node)]}]
            # Runtime identity is used only to prevent cycles, never serialized.
            identity = group.as_pointer()
            if identity in seen:
                continue
            seen.add(identity)
            if len(seen) > 8:
                self.reasons.add('group_limit')
                break
            row = {'name': self.text(group.name), 'type': self.text(group.bl_idname),
                   'interface': [], 'nodes': [], 'links': []}
            trees.append(row)
            interface = group.interface.items_tree
            if len(interface) > _MAX_ROWS:
                self.reasons.add('interface_limit')
            for socket in islice(interface, _MAX_ROWS):
                self.row()
                if socket.item_type != 'SOCKET':
                    self.reasons.add('interface_panel_uninspected')
                    continue
                entry = [self.text(socket.identifier), self.text(socket.name),
                         self.text(socket.in_out), self.text(socket.socket_type)]
                prop = socket.bl_rna.properties.get('default_value')
                if prop is not None:
                    try:
                        value = socket.default_value
                        if prop.type in ('BOOLEAN', 'INT', 'FLOAT', 'STRING', 'ENUM'):
                            array = prop.type not in ('STRING', 'ENUM') and prop.array_length > 0
                            entry.append(self.socket_value(value, socket.socket_type, array))
                        elif prop.type == 'POINTER':
                            entry.append(self.pointer(value))
                        elif value is not None:
                            self.reasons.add('unsupported_interface_default')
                    except (AttributeError, TypeError, ValueError, RuntimeError):
                        self.reasons.add('interface_default_unavailable')
                elif socket.socket_type == 'NodeSocketMatrix':
                    entry.append({'status': 'no_default'})
                row['interface'].append(entry)
            nodes = sorted(islice(group.nodes, _MAX_ROWS), key=lambda n: n.name)
            if len(group.nodes) > _MAX_ROWS:
                self.reasons.add('node_limit')
            for node in nodes:
                row['nodes'].append(self.node(node))
                nested = getattr(node, 'node_tree', None)
                if nested is not None and node.type != 'CUSTOM':
                    pending.append(nested)
            if len(group.links) > _MAX_ROWS:
                self.reasons.add('link_limit')
            for link in islice(group.links, _MAX_ROWS):
                self.row()
                # Delimiters are display only; endpoint fields remain separately encoded.
                row['links'].append([self.text(link.from_node.name), self.text(link.from_socket.identifier),
                                     self.text(link.to_node.name), self.text(link.to_socket.identifier)])
            row['links'].sort()
        return trees

    def modifier(self, mod):
        self.row()
        result = {'name': self.text(mod.name), 'type': self.text(mod.type)}
        props = self.properties(mod)
        if props:
            result['settings'] = props
        if mod.type == 'NODES':
            group = mod.node_group
            if group is None:
                self.reasons.add('node_group_unavailable')
            else:
                result['group'] = self.text(group.name)
                values = {}
                if len(group.interface.items_tree) > _MAX_ROWS:
                    self.reasons.add('interface_limit')
                for socket in islice(group.interface.items_tree, _MAX_ROWS):
                    self.row()
                    if socket.item_type != 'SOCKET' or socket.in_out != 'INPUT':
                        continue
                    if socket.socket_type == 'NodeSocketGeometry':
                        continue
                    try:
                        # 5.2 LTS / 5.3 expose keyed IDPropertyGroups on this non-iterable RNA object.
                        item = mod.properties.inputs.get(socket.identifier)
                        if item is None:
                            self.reasons.add('modifier_input_unavailable')
                            values[self.text(socket.identifier)] = {'status': 'unavailable'}
                            continue
                        value = item.get('value')
                        array = socket.socket_type in ('NodeSocketVector', 'NodeSocketColor', 'NodeSocketRotation')
                        if socket.socket_type == 'NodeSocketMatrix' and 'value' not in item:
                            entry = {'value': {'status': 'no_default'}}
                        else:
                            entry = {'value': self.socket_value(value, socket.socket_type, array)}
                        for key in ('type', 'attribute_name', 'layer_name'):
                            if key in item:
                                entry[key] = self.value(item.get(key))
                        values[self.text(socket.identifier)] = entry
                    except (AttributeError, KeyError, TypeError, ValueError, RuntimeError):
                        self.reasons.add('modifier_input_unavailable')
                        values[self.text(socket.identifier)] = {'status': 'unavailable'}
                if values:
                    result['inputs'] = values
        return result


def node_modifier_dump(kind, name=None, *, node=None, modifier=None, budget_s=0.2):
    """Inspect an object/tree, optionally scoped to one modifier or node.

    Returns a deterministic JSON string. Names are literal, untrusted data.
    See TOOLS_REFERENCE for scope, bounds and completeness semantics.
    """
    result = {'schema': 'blenderbot.result/0', 'tool': 'node_modifier_dump', 'ok': True,
              'blender_version': None, 'library_version': '0.1.0', 'elapsed_s': None,
              'checks_run': [], 'data': {}, 'hash': None,
              'truncated': {'complete': False, 'reasons': []}, 'error': None}
    reader = None
    reasons = set()
    try:
        if (type(kind) is not str or kind not in ('object', 'group', 'material', 'compositor')
                or (kind == 'compositor' and name is not None)
                or (kind != 'compositor' and (type(name) is not str or not 0 < len(name) <= _MAX_TEXT))
                or (node is not None and (kind == 'object' or type(node) is not str or not 0 < len(node) <= _MAX_TEXT))
                or (modifier is not None and (kind != 'object' or type(modifier) is not str or not 0 < len(modifier) <= _MAX_TEXT))
                or type(budget_s) not in (int, float) or not 0 <= budget_s <= 2):
            raise _Stop('invalid_input')
        if threading.current_thread() is not threading.main_thread():
            raise _Stop('main_thread_required')
        import bpy
        if not is_supported_blender(bpy.app.version):
            raise _Stop('unsupported_blender')
        result['blender_version'] = bpy.app.version_string
        reader = _Reader(budget_s)
        reader.check()
        data = {'kind': kind}
        result['data'] = data
        if kind == 'object':
            obj = bpy.context.scene.objects.get(name)
            if obj is None:
                raise _Stop('object_not_found')
            data['name'] = reader.text(obj.name)
            data['modifiers'] = []
            if modifier is not None:
                data['scope'] = {'modifier': modifier}
                mod = obj.modifiers.get(modifier)
                if mod is None:
                    raise _Stop('modifier_not_found')
                mods = [mod]
            else:
                if len(obj.modifiers) > _MAX_ROWS:
                    reasons.add('modifier_limit')
                mods = islice(obj.modifiers, _MAX_ROWS)
            for mod in mods:
                data['modifiers'].append(reader.modifier(mod))
        else:
            if kind == 'group':
                tree = bpy.data.node_groups.get(name)
            elif kind == 'material':
                material = bpy.data.materials.get(name)
                tree = material.node_tree if material is not None else None
            else:
                tree = bpy.context.scene.compositing_node_group
            if tree is None:
                raise _Stop('tree_not_found')
            if node is not None:
                data['scope'] = {'node': node}
            data['trees'] = reader.tree(tree, node)
        reader.check()
        result['checks_run'] = [kind]
    except _Stop as exc:
        code = exc.args[0]
        reasons.add(code)
        if code not in ('budget', 'row_limit'):
            result['ok'] = False
            result['error'] = {'type': code}
    except ImportError:
        reasons.add('blender_unavailable')
        result['ok'] = False
        result['error'] = {'type': 'blender_unavailable'}
    except Exception:
        reasons.add('backend_error')
        result['ok'] = False
        result['error'] = {'type': 'backend_error'}
    if reader:
        reasons.update(reader.reasons)
    result['truncated']['reasons'] = sorted(reasons)
    result['truncated']['complete'] = result['ok'] and not reasons
    if result['truncated']['complete']:
        result['hash'] = _hash(result['data'])
    if len(_json(result).encode('utf-8')) > MAX_BYTES:
        reasons.add('bytes')
        result['hash'] = None
        result['truncated'] = {'complete': False, 'reasons': sorted(reasons)}
        # Preserve only whole rows, dropping the largest trailing rows first.
        data = result['data']
        while len(_json(result).encode('utf-8')) > MAX_BYTES:
            trees = data.get('trees', [])
            if trees:
                last = trees[-1]
                if last.get('links'):
                    last['links'].pop()
                elif last['nodes']:
                    last['nodes'].pop()
                elif last.get('interface'):
                    last['interface'].pop()
                else:
                    trees.pop()
            elif data.get('modifiers'):
                data['modifiers'].pop()
            else:
                data.clear()
                break
    return _json(result)


def compare_node_modifier_dumps(before, after):
    """Return deterministic path/value changes for two complete valid reports."""
    def read(value):
        if type(value) is str:
            value = json.loads(value)
        if (type(value) is not dict or value.get('tool') != 'node_modifier_dump'
                or value.get('schema') != 'blenderbot.result/0' or value.get('ok') is not True
                or type(value.get('truncated')) is not dict
                or value['truncated'].get('complete') is not True
                or type(value.get('data')) is not dict or value.get('hash') != _hash(value['data'])):
            raise ValueError('invalid_or_incomplete_report')
        return value['data']
    left, right = read(before), read(after)
    changes = []
    def walk(a, b, path):
        if type(a) is dict and type(b) is dict:
            for key in sorted(a.keys() | b.keys()):
                if key not in a:
                    changes.append({'path': path + [key], 'before': None, 'after': b[key]})
                elif key not in b:
                    changes.append({'path': path + [key], 'before': a[key], 'after': None})
                else:
                    walk(a[key], b[key], path + [key])
        elif type(a) is list and type(b) is list and len(a) == len(b):
            for index, (x, y) in enumerate(zip(a, b)):
                walk(x, y, path + [index])
        elif a != b or type(a) is not type(b):
            changes.append({'path': path, 'before': a, 'after': b})
    walk(left, right, [])
    for change in changes:
        path = change['path']
        if len(path) >= 4 and path[0] == 'trees' and path[2] == 'nodes':
            try:
                tree = right['trees'][path[1]]
                change['tree'] = tree['name']
                change['node'] = tree['nodes'][path[3]]['name']
            except (IndexError, KeyError, TypeError):
                pass
        elif len(path) >= 2 and path[0] == 'modifiers':
            try:
                change['modifier'] = right['modifiers'][path[1]]['name']
            except (IndexError, KeyError, TypeError):
                pass
    return changes
