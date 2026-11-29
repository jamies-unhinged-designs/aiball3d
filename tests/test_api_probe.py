# SPDX-License-Identifier: GPL-3.0-or-later
"""T1 strict input grammar, bounded serializers and fail-closed behavior."""
import ast
import json
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from aiball3d import api_probe as tool


class ApiProbeTests(unittest.TestCase):
    def test_lazy_import(self):
        run = subprocess.run([sys.executable, '-S', '-B', '-c',
                              'import sys; from aiball3d.api_probe import api_probe; '
                              'assert not {"bpy", "bmesh", "mathutils"} & sys.modules.keys()'],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_invalid_options(self):
        for kw in ({'max_items': True}, {'max_items': -1}, {'max_items': 65},
                   {'enum_limit': 9}, {'enum_limit': False}, {'enum_limit': -1},
                   {'budget_s': -1}, {'budget_s': 2.1}, {'budget_s': True},
                   {'budget_s': 10 ** 10000},
                   {'budget_s': float('nan')}, {'budget_s': float('inf')}):
            with self.subTest(kw=kw):
                r = json.loads(tool.api_probe('bpy.types.Object', **kw))
                self.assertEqual(r['error']['type'], 'invalid_input')
                self.assertFalse(r['truncated']['complete'])

    def test_invalid_queries_do_not_touch_backend_or_echo(self):
        for q in (None, 1, [], object(), '', 'SECRET' * 100, 'bpy.types.__class__',
                  'bpy.types.Object.__dict__', 'bpy.types.Object.location.x',
                  "__import__('os').system('SECRET')", 'bpy.ops.wm.quit_blender()',
                  'bpy.types.Object;SECRET', 'bpy.types.Object\x00',
                  'bpy.context.scene', 'bpy.data.objects["SECRET"]',
                  'exists: bpy.types.Object\nSECRET', 'bpy.types.Öbject'):
            with self.subTest(q=type(q)):
                with patch.dict(sys.modules, {'bpy': None}):
                    text = tool.api_probe(q)
                r = json.loads(text)
                self.assertFalse(r['ok'])
                self.assertNotEqual(r['error']['type'], 'blender_unavailable')
                self.assertNotIn('SECRET', text)
                self.assertLessEqual(len(text.encode()), 2048)

    def test_registration_listing_explicitly_unsupported(self):
        for q, kw in (('list: Operator', {'registered_by': 'barge'}),
                      ('list: Operator', {}), ('bpy.types.Object', {'registered_by': 'barge'})):
            self.assertEqual(json.loads(tool.api_probe(q, **kw))['error']['type'],
                             'unsupported_query')

    def test_modifier_grammar_and_literal_names(self):
        for q in ('mod-inputs: a/b/c', 'mod-inputs: /b', 'mod-inputs: a/',
                  'mod-inputs: a /b', 'mod-inputs: a/ b', 'mod-inputs: a/\x00b',
                  'mod-inputs: ' + 'a' * 129 + '/b'):
            self.assertEqual(json.loads(tool.api_probe(q))['error']['type'],
                             'ambiguous_modifier_path')
        request = tool._request('mod-inputs: __import__("x")/$(touch x)', None, 8, 8, .05)
        self.assertEqual(request[2], ['__import__("x")', '$(touch x)'])

    def test_main_thread_required(self):
        out = []
        thread = threading.Thread(target=lambda: out.append(tool.api_probe('bpy.types.Object')))
        thread.start()
        thread.join()
        self.assertEqual(json.loads(out[0])['error']['type'], 'main_thread_required')

    def test_backend_version_and_exception_redaction(self):
        for fake, expected in ((None, 'blender_unavailable'),
                               (NS(app=NS(version=(5, 1))), 'unsupported_blender'),
                               (NS(app=NS(version=(5, 4))), 'unsupported_blender'),
                               (NS(app=NS(version=(5, 2), version_string='5.2')), 'backend_error'),
                               (NS(app=NS(version=(5, 3), version_string='5.3')), 'backend_error')):
            with self.subTest(expected=expected, fake=fake):
                with patch.dict(sys.modules, {'bpy': fake}):
                    r = json.loads(tool.api_probe('bpy.types.Object'))
                self.assertEqual(r['error']['type'], expected)

    def test_zero_budget_does_not_resolve(self):
        for ver, vstr in (((5, 2), '5.2'), ((5, 3), '5.3')):
            with self.subTest(ver=ver):
                fake = NS(app=NS(version=ver, version_string=vstr))
                with patch.dict(sys.modules, {'bpy': fake}):
                    r = json.loads(tool.api_probe('bpy.types.Object', budget_s=0))
                self.assertTrue(r['ok'])
                self.assertEqual(r['truncated']['reasons'], ['budget'])
                self.assertFalse(r['truncated']['complete'])

    def test_metadata_defaults_and_enum_bounds(self):
        reasons = set()
        prop = NS(type='ENUM', identifier='flags', description='a' * 121,
                  is_readonly=False, is_enum_flag=True,
                  enum_items_static=[NS(identifier=str(i)) for i in range(9)],
                  default_flag={'A', 'B'})
        row = tool._property(prop, 2, reasons, lambda: None)
        self.assertEqual(row['enum'], ['0', '1'])
        self.assertEqual(row['default'], ['A', 'B'])
        self.assertEqual(reasons, {'enum_limit', 'text_limit'})
        self.assertEqual(len(row['description']), 120)

    def test_array_and_nonfinite_default_bounds(self):
        reasons = set()
        prop = NS(type='FLOAT', identifier='array', description='', is_readonly=False,
                  array_length=100, default_array=[float('nan')] * 100)
        row = tool._property(prop, 8, reasons, lambda: None)
        self.assertEqual(row['default'], [None] * 16)
        self.assertEqual(reasons, {'array_limit', 'nonfinite_default'})

    def test_enum_separators_and_dynamic_defaults(self):
        prop = NS(type='ENUM', identifier='mode', description='', is_readonly=False,
                  is_enum_flag=False, default='A', enum_items_static=[
                      NS(identifier=''), NS(identifier='A'), NS(identifier='')])
        reasons = set()
        row = tool._property(prop, 8, reasons, lambda: None)
        self.assertEqual(row['enum'], ['A'])
        self.assertEqual(row['enum_total'], 1)
        self.assertEqual(reasons, set())
        # A dynamic enum has no static options; do not even access its default.
        del prop.default
        prop.enum_items_static = []
        row = tool._property(prop, 8, reasons, lambda: None)
        self.assertIsNone(row['default'])
        self.assertEqual(reasons, {'enum_options_unavailable'})

    def test_enum_traversal_bound(self):
        prop = NS(type='ENUM', identifier='mode', description='', is_readonly=False,
                  is_enum_flag=False, default='A',
                  enum_items_static=[NS(identifier=str(i)) for i in range(10000)])
        reasons = set()
        row = tool._property(prop, 1, reasons, lambda: None)
        self.assertEqual(row['enum'], ['0'])
        self.assertIsNone(row['enum_total'])
        self.assertEqual(reasons, {'enum_limit', 'enum_scan_limit'})

    def test_unknown_values_never_stringified(self):
        class Hostile:
            def __str__(self):
                raise AssertionError('Stringified hostile value')
        reasons = set()
        self.assertIsNone(tool._scalar(Hostile(), reasons))
        self.assertEqual(reasons, {'default_unavailable'})
        with self.assertRaises(tool._Stop):
            tool._text(Hostile(), reasons)

    def test_worst_case_pack_deterministic_and_bounded(self):
        # Data is bounded before packing in production. Stress escaped Unicode
        # plus rows large enough that even one does not fit.
        def pack():
            r = json.loads(tool.api_probe(None))
            r['ok'], r['error'] = True, None
            r['data'] = {'items': [{'name': '\U0001f600\n"' * 128}] * 64}
            r['truncated']['total'] = 64
            return tool._pack(r, set())
        text = pack()
        self.assertEqual(text, pack())
        r = json.loads(text)
        self.assertLessEqual(len(text.encode()), 2048)
        self.assertEqual(r['truncated']['shown'], len(r['data']['items']))
        self.assertEqual(r['truncated']['total'], 64)
        self.assertFalse(r['truncated']['complete'])
        self.assertEqual(r['truncated']['reasons'], ['bytes'])

    def test_header_overflow_fallback(self):
        r = json.loads(tool.api_probe(None))
        r['data']['object'] = {'name': '\U0001f600' * 512}
        packed = tool._pack(r, set())
        self.assertLessEqual(len(packed.encode()), 2048)
        self.assertEqual(json.loads(packed)['data'], {'items': []})

    def test_bounded_property_traversal(self):
        class Props:
            def __len__(self):
                return 10000
            def __iter__(self):
                for i in range(257):
                    if i == 256:
                        raise AssertionError('Traversal exceeded bound')
                    yield NS(identifier=f'p{i:03}')
        reasons = set()
        r = {'data': {'items': []}, 'truncated': {}}
        tool._properties(NS(properties=Props()), None, r, 0, 0, reasons, lambda: None)
        self.assertEqual(reasons, {'scan_limit', 'item_limit'})
        self.assertEqual(r['truncated']['total'], 10000)

    def test_no_execution_mutation_or_io_calls(self):
        tree = ast.parse(Path(tool.__file__).read_text())
        imports = set()
        calls = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(n.name for n in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.add(node.module)
            elif isinstance(node, ast.Call):
                calls.add(ast.unparse(node.func))
        self.assertLessEqual(imports, {'itertools', 'inspect', 'json', 'math', 're', 'threading',
                                      'time', '_compat', 'bpy'})
        for call in calls:
            self.assertNotIn(call, ('open', 'exec', 'eval', 'compile', 'print', 'setattr'))
            self.assertFalse(any(s in call for s in ('depsgraph', '.new', '.remove',
                                                     '.register', '.invoke', '.execute', '.poll')),
                             call)


if __name__ == '__main__':
    unittest.main()
