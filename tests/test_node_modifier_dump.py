# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure-Python validation, deterministic encoding and diff tests for T9."""
import json
import subprocess
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from aiball3d import node_modifier_dump as t


def report(data):
    return {'schema': 'blenderbot.result/0', 'tool': 'node_modifier_dump', 'ok': True,
            'truncated': {'complete': True}, 'data': data, 'hash': t._hash(data)}


class T9Tests(unittest.TestCase):
    def test_import_without_blender(self):
        r = subprocess.run([sys.executable, '-S', '-B', '-c',
            'import sys; import aiball3d.node_modifier_dump; assert "bpy" not in sys.modules'],
            capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_invalid_requests(self):
        for args, kw in [(('object', None), {}), (('invalid', 'secret'), {}),
                         (('compositor', 'secret'), {}), (('group', 'a'*129), {}),
                         (('object', 'a'), {'budget_s': True}),
                         (('object', 'a'), {'budget_s': float('nan')}),
                         (('object', 'a'), {'node': 'secret'}),
                         (('group', 'a'), {'modifier': 'secret'}),
                         (('group', 'a'), {'node': ''}),
                         (('compositor',), {'node': 1}),
                         (('object', 'a'), {'modifier': 'a'*129}),
                         (('object', 'a'), {'modifier': True}),
                         (('object', 'a'), {'budget_s': 3})]:
            r = json.loads(t.node_modifier_dump(*args, **kw))
            self.assertEqual(r['error']['type'], 'invalid_input')
            self.assertNotIn('secret', json.dumps(r))
            self.assertIsNone(r['hash'])

    def test_backend_errors_are_sanitized(self):
        for fake, error in [(None, 'blender_unavailable'),
                            (SimpleNamespace(app=SimpleNamespace(version=(5, 1))), 'unsupported_blender'),
                            (SimpleNamespace(app=SimpleNamespace(version=(5, 4))), 'unsupported_blender'),
                            (SimpleNamespace(app=SimpleNamespace(version=(5, 2), version_string='5.2')), 'backend_error'),
                            (SimpleNamespace(app=SimpleNamespace(version=(5, 3), version_string='5.3')), 'backend_error')]:
            with self.subTest(error=error, fake=fake):
                with patch.dict(sys.modules, {'bpy': fake}):
                    self.assertEqual(json.loads(t.node_modifier_dump('object', 'x'))['error']['type'], error)

    def test_thread_and_budget(self):
        out = []
        thread = threading.Thread(target=lambda: out.append(t.node_modifier_dump('object', 'x')))
        thread.start(); thread.join()
        self.assertEqual(json.loads(out[0])['error']['type'], 'main_thread_required')
        for ver, vstr in (((5, 2), '5.2'), ((5, 3), '5.3')):
            with self.subTest(ver=ver):
                fake = SimpleNamespace(app=SimpleNamespace(version=ver, version_string=vstr))
                with patch.dict(sys.modules, {'bpy': fake}):
                    r = json.loads(t.node_modifier_dump('object', 'x', budget_s=0))
                self.assertEqual(r['truncated']['reasons'], ['budget'])
                self.assertIsNone(r['hash'])

    def test_scalar_does_not_stringify(self):
        class Hostile:
            def __str__(self): raise AssertionError
            def __repr__(self): raise AssertionError
        reader = t._Reader(1)
        self.assertIsNone(reader.value(Hostile()))
        self.assertEqual(reader.reasons, {'unsupported_value'})

    def test_diff_and_validation(self):
        a = report({'trees': [{'nodes': [{'values': {'i:Value': 1}}]}]})
        b = report({'trees': [{'nodes': [{'values': {'i:Value': 2}}]}]})
        changes = t.compare_node_modifier_dumps(json.dumps(a), b)
        self.assertEqual(changes, [{'path': ['trees', 0, 'nodes', 0, 'values', 'i:Value'],
                                    'before': 1, 'after': 2}])
        self.assertEqual(t.compare_node_modifier_dumps(a, a), [])
        b['truncated']['complete'] = False
        with self.assertRaises(ValueError): t.compare_node_modifier_dumps(a, b)
        b['truncated']['complete'] = True; b['hash'] = 'forged'
        with self.assertRaises(ValueError): t.compare_node_modifier_dumps(a, b)

    def test_cycles_terminate(self):
        class Group:
            bl_idname = 'ShaderNodeTree'
            def __init__(self, name):
                self.name = name
                self.interface = SimpleNamespace(items_tree=[])
                self.nodes = []
                self.links = []
            def as_pointer(self): return id(self)
        a, b = Group('a'), Group('b')
        def node(name, group):
            return SimpleNamespace(name=name, type='GROUP', bl_idname='ShaderNodeGroup',
                                   node_tree=group, inputs=[], outputs=[])
        a.nodes.append(node('to b', b)); b.nodes.append(node('to a', a))
        reader = t._Reader(1)
        with patch.object(reader, 'properties', return_value={}):
            trees = reader.tree(a)
        self.assertEqual([tree['name'] for tree in trees], ['a', 'b'])
        self.assertEqual(reader.reasons, set())

    def test_hash_canonical(self):
        self.assertEqual(t._hash({'b': 2, 'a': 1}), t._hash({'a': 1, 'b': 2}))

    def test_virtual_socket_exception_fails_closed(self):
        for rna_type, identifier, linked, props, supported in [
                ('NodeSocketVirtual', '__extend__', False, {}, True),
                ('CustomSocket', '__extend__', False, {}, False),
                ('NodeSocketVirtualSubclass', '__extend__', False, {}, False),
                ('NodeSocketVirtual', 'real_input', False, {}, False),
                ('NodeSocketVirtual', '__extend__', True, {}, False),
                ('NodeSocketVirtual', '__extend__', False, {'default_value': object()}, False)]:
            with self.subTest(rna_type=rna_type, identifier=identifier, linked=linked, props=props):
                socket = SimpleNamespace(type='CUSTOM', identifier=identifier, is_linked=linked,
                                         bl_rna=SimpleNamespace(identifier=rna_type, properties=props))
                node = SimpleNamespace(name='Script', type='SCRIPT', bl_idname='ShaderNodeScript',
                                       bl_rna=SimpleNamespace(properties=[]), inputs=[socket], outputs=[])
                reader = t._Reader(1)
                entry = reader.node(node)
                if supported:
                    self.assertNotIn('values', entry)
                    self.assertEqual(reader.reasons, set())
                else:
                    self.assertEqual(entry['values'], {'i:'+identifier: {'status': 'unsupported_socket'}})
                    self.assertEqual(reader.reasons, {'unsupported_socket'})
                # Placeholders still count toward the existing traversal budget.
                self.assertEqual(reader.rows, 2)

    def test_rotation_and_matrix_values(self):
        reader = t._Reader(1)
        rotation = [0.25, -0.5, 1.0]
        matrix = [[float(4*r+c) for c in range(4)] for r in range(4)]
        self.assertEqual(reader.socket_value(rotation, 'NodeSocketRotation'), rotation)
        self.assertEqual(reader.socket_value(matrix, 'MATRIX'), matrix)
        flat = [v for row in matrix for v in row]
        self.assertEqual(reader.socket_value(flat, 'NodeSocketMatrix'), flat)
        self.assertEqual(reader.reasons, set())
        self.assertEqual(t._hash(matrix), t._hash(reader.socket_value(matrix, 'MATRIX')))

    def test_nonfinite_rotation_and_matrix(self):
        for kind, value in [('ROTATION', [0.0, float('nan'), 0.0]),
                            ('MATRIX', [float('inf')]*16),
                            ('MATRIX', [[0.0]*4]*3 + [[0.0]*3 + [float('-inf')]])]:
            reader = t._Reader(1)
            encoded = reader.socket_value(value, kind)
            self.assertIn('nonfinite_value', reader.reasons)
            self.assertNotIn('NaN', t._json(encoded))
            self.assertNotIn('Infinity', t._json(encoded))

    def test_malformed_and_bounded_numeric_values(self):
        class Oversized:
            def __len__(self): return 1000000
            def __getitem__(self, key): raise AssertionError('must not read')
        for kind, value in [('ROTATION', [0, 1]), ('MATRIX', Oversized()),
                            ('MATRIX', [[0]*5]*4), ('MATRIX', [[[[0]]]*4]*4),
                            ('ROTATION', [True, 0, 0]), ('MATRIX', None)]:
            reader = t._Reader(1)
            reader.socket_value(value, kind)
            self.assertEqual(reader.reasons, {'unsupported_value'})

    def test_numeric_budget(self):
        with self.assertRaises(t._Stop):
            t._Reader(0).socket_value([0.0]*16, 'MATRIX')

    def test_pointer_allowlist_and_no_recursion(self):
        class ID:
            name = 'untrusted $(never)'
            def __str__(self): raise AssertionError('must not stringify')
            def __repr__(self): raise AssertionError('must not stringify')
            def as_pointer(self): raise AssertionError('must not expose address')
        classes = {name: type(name, (ID,), {}) for name in ('Object', 'Collection', 'Material', 'Image')}
        fake = SimpleNamespace(types=SimpleNamespace(**classes))
        with patch.dict(sys.modules, {'bpy': fake}):
            reader = t._Reader(1)
            for name, cls in classes.items():
                self.assertEqual(reader.pointer(cls()), {'type': name, 'name': ID.name})
                self.assertEqual(reader.socket_value(cls(), 'NodeSocket'+name),
                                 {'type': name, 'name': ID.name})
            self.assertIsNone(reader.pointer(None))
            self.assertEqual(reader.reasons, set())
            self.assertEqual(reader.pointer(ID()), {'status': 'unsupported_pointer'})
            self.assertEqual(reader.reasons, {'unsupported_pointer'})

    def test_pointer_long_name_is_incomplete(self):
        cls = type('Object', (), {'name': 'a'*129})
        fake = SimpleNamespace(types=SimpleNamespace(**{n: cls for n in ('Object', 'Collection', 'Material', 'Image')}))
        with patch.dict(sys.modules, {'bpy': fake}):
            reader = t._Reader(1)
            self.assertEqual(len(reader.pointer(cls())['name']), 128)
            self.assertEqual(reader.reasons, {'text_limit'})

    def test_target_does_not_scan_stack(self):
        class Stack:
            def get(self, name): return SimpleNamespace(name=name)
            def __iter__(self): raise AssertionError('must not scan')
            def __len__(self): raise AssertionError('must not scan')
        obj = SimpleNamespace(name='Object', modifiers=Stack())
        fake = SimpleNamespace(app=SimpleNamespace(version=(5, 2), version_string='5.2'),
                               context=SimpleNamespace(scene=SimpleNamespace(objects={'Object': obj})))
        with patch.dict(sys.modules, {'bpy': fake}), patch.object(t._Reader, 'modifier', return_value={'name': 'Last'}):
            result = json.loads(t.node_modifier_dump('object', 'Object', modifier='Last'))
        self.assertTrue(result['truncated']['complete'], result)
        self.assertEqual(result['data']['scope'], {'modifier': 'Last'})
        self.assertEqual(result['hash'], t._hash(result['data']))

    def test_target_does_not_scan_tree(self):
        class Nodes:
            def get(self, name): return SimpleNamespace(name=name)
            def __iter__(self): raise AssertionError('must not scan')
            def __len__(self): raise AssertionError('must not scan')
        tree = SimpleNamespace(name='Group', bl_idname='GeometryNodeTree', nodes=Nodes())
        reader = t._Reader(1)
        with patch.object(reader, 'node', return_value={'name': 'Last'}):
            self.assertEqual(reader.tree(tree, 'Last'),
                             [{'name': 'Group', 'type': 'GeometryNodeTree', 'nodes': [{'name': 'Last'}]}])
        self.assertEqual(reader.reasons, set())

    def test_target_byte_limit_clears_hash(self):
        tree = SimpleNamespace(name='Group', bl_idname='GeometryNodeTree')
        fake = SimpleNamespace(app=SimpleNamespace(version=(5, 2), version_string='5.2'),
                               data=SimpleNamespace(node_groups={'Group': tree}))
        data = [{'name': 'Group', 'type': 'GeometryNodeTree', 'nodes': [{'name': 'Huge', 'values': 'x'*3000}]}]
        with patch.dict(sys.modules, {'bpy': fake}), patch.object(t._Reader, 'tree', return_value=data):
            result = t.node_modifier_dump('group', 'Group', node='Huge')
        self.assertLessEqual(len(result.encode()), 2048)
        result = json.loads(result)
        self.assertFalse(result['truncated']['complete'])
        self.assertEqual(result['truncated']['reasons'], ['bytes'])
        self.assertIsNone(result['hash'])
        self.assertEqual(result['data']['scope'], {'node': 'Huge'})

    def test_enum_flags_are_sorted_and_default_elided(self):
        prop = SimpleNamespace(identifier='flags', is_runtime=False, is_readonly=False,
                               type='ENUM', is_enum_flag=True, default_flag=set())
        item = SimpleNamespace(bl_rna=SimpleNamespace(properties=[prop]), flags={'Z', 'A'})
        reader = t._Reader(1)
        self.assertEqual(reader.properties(item), {'flags': ['A', 'Z']})
        prop.default_flag = {'Z', 'A'}
        self.assertEqual(reader.properties(item), {})
        self.assertEqual(reader.reasons, set())
        item.flags = {str(i) for i in range(129)}
        self.assertEqual(reader.properties(item), {'flags': {'status': 'enum_flag_limit'}})
        self.assertEqual(reader.reasons, {'enum_flag_limit'})

    def test_empty_and_nonempty_collections(self):
        prop = SimpleNamespace(identifier='entries', is_runtime=False, is_readonly=True, type='COLLECTION')
        item = SimpleNamespace(bl_rna=SimpleNamespace(properties=[prop]), entries=[])
        reader = t._Reader(1)
        self.assertEqual(reader.properties(item), {})
        self.assertEqual(reader.reasons, set())
        item.entries = [object()]
        self.assertEqual(reader.properties(item), {'entries': {'status': 'unsupported_collection'}})
        self.assertEqual(reader.reasons, {'unsupported_collection'})

if __name__ == '__main__': unittest.main()
