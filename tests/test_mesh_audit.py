# SPDX-License-Identifier: GPL-3.0-or-later
"""T2 import, validation, report bounds and cleanup without Blender."""
import ast
import json
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from aiball3d import mesh_audit as tool


class MeshAuditTests(unittest.TestCase):
    def test_lazy_import(self):
        run = subprocess.run([sys.executable, '-S', '-B', '-c',
                              'import sys; from aiball3d.mesh_audit import mesh_audit; '
                              'assert not {"bpy", "bmesh", "mathutils"} & sys.modules.keys()'],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_invalid_inputs(self):
        for args in ({'refresh': 1}, {'refresh': True, 'evaluated': False}, {'evaluated': 1}, {'allow_boundary': 0}, {'symmetry_axis': 'x'},
                     {'symmetry_axis': []}, {'expected_dims': [1, 2]},
                     {'expected_dims': [1, -2, 3]}, {'expected_dims': [1, True, 3]},
                     {'expected_dims': [1, float('inf'), 3]}, {'tolerance': 0},
                     {'tolerance': float('nan')}, {'tolerance': True},
                     {'budget_s': -1}, {'budget_s': 11}, {'budget_s': False},
                     {'max_faces': 200001}, {'max_faces': True}, {'max_objects': 41},
                     {'max_objects': -1}, {'objects': 'SECRET'}, {'objects': iter(())},
                     {'checks': ['counts', 'counts']}):
            with self.subTest(args=args):
                text = tool.mesh_audit(**args)
                r = json.loads(text)
                self.assertFalse(r['ok'])
                self.assertIn(r['error']['type'], ('invalid_input', 'invalid_objects'))
                self.assertFalse(r['summary']['scan_complete'])
                self.assertNotIn('SECRET', text)
                self.assertLessEqual(len(text.encode()), 3072)

    def test_string_objects_explain_how_to_pass_blender_objects(self):
        for bad_objects in ('SECRET_OBJ', ['SECRET_OBJ'], ('SECRET_OBJ',)):
            with self.subTest(objects=bad_objects):
                text = tool.mesh_audit(objects=bad_objects)
                r = json.loads(text)
                self.assertFalse(r['ok'])
                self.assertEqual(r['error']['type'], 'invalid_objects')
                self.assertIn('bpy.data.objects', r['error']['message'])
                self.assertNotIn('SECRET_OBJ', text)
                self.assertLessEqual(len(text.encode()), 3072)

    def test_unknown_checks_explicit(self):
        for checks in ('materials', ['UV'], [], [None], 42):
            r = json.loads(tool.mesh_audit(checks=checks))
            self.assertEqual(r['error']['type'], 'unsupported_checks')

    def test_main_thread(self):
        out = []
        thread = threading.Thread(target=lambda: out.append(json.loads(tool.mesh_audit())))
        thread.start()
        thread.join()
        self.assertEqual(out[0]['error']['type'], 'main_thread_required')

    def test_version_and_backend_fixed_errors(self):
        for bpy, code in ((NS(app=NS(version=(5, 1))), 'unsupported_blender'),
                          (NS(app=NS(version=(5, 4))), 'unsupported_blender'),
                          (NS(app=NS(version=(5, 2), version_string='5.2.4')), 'backend_error'),
                          (NS(app=NS(version=(5, 3), version_string='5.3.0')), 'backend_error')):
            with self.subTest(version=bpy.app.version):
                with patch.dict(sys.modules, {'bpy': bpy}):
                    r = json.loads(tool.mesh_audit())
                self.assertEqual(r['error']['type'], code)

    def test_fixed_neighbour_queries_and_no_io(self):
        tree = ast.parse(Path(tool.__file__).read_text())
        imports = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                imports.update(i.name.split('.')[0] for i in n.names)
            elif isinstance(n, ast.ImportFrom):
                imports.add(n.module.split('.')[0])
        self.assertLessEqual(imports, {'_compat', 'contextlib', 'itertools', 'json', 'math',
                                      'threading', 'time', 'bpy', 'bmesh', 'mathutils'})
        calls = {ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
        for call in calls:
            self.assertFalse(any(x in call for x in ('bpy.ops', 'find_range', '.overlap',
                                                     '.validate', 'select_set', 'frame_set',
                                                     'handlers.remove')))
            self.assertNotIn(call, ('open', 'exec', 'eval', 'print'))

    def test_budget_zero_before_graph(self):
        for ver, vstr in (((5, 2), '5.2.4'), ((5, 3), '5.3.0')):
            with self.subTest(version=ver):
                fake = NS(app=NS(version=ver, version_string=vstr),
                          context=NS(view_layer=NS(objects=[object()])))
                with patch.dict(sys.modules, {'bpy': fake}):
                    r = json.loads(tool.mesh_audit(budget_s=0))
                self.assertTrue(r['ok'])
                self.assertEqual(r['truncated']['reasons'], ['budget'])
                self.assertEqual(r['summary']['status'], 'partial')

    def test_pack_unicode_and_omissions(self):
        r = json.loads(tool.mesh_audit(checks='unknown'))
        r['data']['objects'] = [{'name': '\u2603\n"' * 2000}] * 40
        r['data']['top_issues'] = [dict(code='test', severity='error', count=99,
                                       sample_ids=list(range(5)), hint='x' * 200)] * 100
        r['truncated']['total'] = 40
        r['summary']['objects_scanned'] = 40
        packed = tool._pack(r)
        out = json.loads(packed)
        self.assertLessEqual(len(packed.encode()), 3072)
        self.assertEqual(out['summary']['objects_scanned'], 40)
        self.assertEqual(out['truncated']['issues_total'], 100)
        self.assertIn('bytes', out['truncated']['reasons'])
        self.assertFalse(out['truncated']['complete'])
        self.assertEqual(out['truncated']['shown'], len(out['data']['objects']))
        self.assertEqual(out['truncated']['issues_shown'], len(out['data']['top_issues']))

    def test_to_mesh_failure_cleans_up(self):
        class Object:
            name = 'obj'
            session_uid = 1
            type = 'MESH'
            mode = 'OBJECT'
            is_instancer = False
            is_evaluated = True
            hide_viewport = False
            cleared = 0
            def visible_get(self, **kwargs):
                return True
            def evaluated_get(self, graph):
                return self
            def to_mesh(self, **kwargs):
                raise RuntimeError('SECRET')
            def to_mesh_clear(self):
                self.cleared += 1
        for ver, vstr in (((5, 2), '5.2.4'), ((5, 3), '5.3.0')):
            with self.subTest(ver=ver):
                obj = Object()
                graph_get = Mock(return_value=object())
                bpy = NS(app=NS(version=ver, version_string=vstr), types=NS(Object=Object),
                         context=NS(evaluated_depsgraph_get=graph_get, scene=NS(objects={'obj': obj}),
                                    view_layer=NS(objects={'obj': obj}, depsgraph=object())))
                with patch.dict(sys.modules, {'bpy': bpy}):
                    for refresh in (False, True):
                        text = tool.mesh_audit([obj], refresh=refresh)
                        self.assertNotIn('SECRET', text)
                        self.assertEqual(json.loads(text)['error']['type'], 'backend_error')
                        self.assertEqual(graph_get.call_count, int(refresh))
                    graph_get.side_effect = RuntimeError('SECRET')
                    failed = json.loads(tool.mesh_audit([obj], refresh=True))
                    self.assertEqual(failed['error']['type'], 'backend_error')
                    self.assertFalse(failed['summary']['observation_complete'])
                self.assertEqual(obj.cleared, 2)


if __name__ == '__main__':
    unittest.main()
