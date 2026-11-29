# SPDX-License-Identifier: GPL-3.0-or-later
"""T3 preflight and transfer validation without Blender."""
import ast
import copy
import json
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from aiball3d import capture_geometry as tool
from tests.test_isolated_capture import VERTICES, FACES


def packet():
    return dict(schema=tool.SCHEMA, source_object=dict(name='Cube', uid='1'),
                source_mesh=dict(name='CubeMesh', uid='2'), geometry='base',
                coordinate_system='WORLD_BU', modifiers_excluded=True, modifier_count=0,
                vertices=copy.deepcopy(VERTICES), faces=copy.deepcopy(FACES))


class GeometryTransferTests(unittest.TestCase):
    def error(self, code, func, *args, **kwargs):
        with self.assertRaises(tool.GeometryTransferError) as cm:
            func(*args, **kwargs)
        self.assertEqual(cm.exception.code, code)
        self.assertLess(len(json.dumps(cm.exception.report())), 256)

    def test_packet_json_roundtrip_copies_geometry(self):
        data = json.loads(json.dumps(packet()))
        before = copy.deepcopy(data)
        args = tool.capture_arguments(data)
        self.assertEqual(set(args), {'vertices', 'faces', 'coordinate_system'})
        args['vertices'][0] = (9, 9, 9)
        self.assertEqual(data, before)

    def test_missing_extra_or_false_provenance_rejected(self):
        for key in packet():
            data = packet()
            del data[key]
            self.error('invalid_packet', tool.capture_arguments, data)
        for changes in ({'extra': 1}, {'geometry': 'evaluated'}, {'coordinate_system': 'LOCAL'},
                        {'modifiers_excluded': False}, {'modifier_count': True},
                        {'modifier_count': -1}, {'schema': 'other'},
                        {'source_object': {'name': 'Cube', 'uid': '0'}},
                        {'source_mesh': {'name': 'x'*257, 'uid': '2'}}):
            self.error('invalid_packet', tool.capture_arguments, packet() | changes)

    def test_capture_geometry_validation_is_shared(self):
        for changes in ({'vertices': [(1001, 0, 0)]*3}, {'vertices': [None]*4097},
                        {'faces': [(0, 1, 2)]*8193}, {'faces': [(0, 0, 1)]},
                        {'faces': [(0, 1, 99)]}, {'vertices': [(float('nan'), 0, 0)]*8}):
            self.error('invalid_geometry', tool.capture_arguments, packet() | changes)

    def test_size_checks_precede_all_element_reads(self):
        class CountsOnly:
            def __init__(self, count): self.count = count
            def __len__(self): return self.count
            def __iter__(self): raise AssertionError('oversized geometry traversed')
        for field, size in (('vertices', 4097), ('polygons', 8193),
                            ('loops', 32769), ('edges', 32769)):
            mesh = NS(vertices=CountsOnly(8), edges=CountsOnly(12),
                      polygons=CountsOnly(6), loops=CountsOnly(24))
            setattr(mesh, field, CountsOnly(size))
            self.error('geometry_limit', tool._copy, mesh, None, 4096, 8192,
                       tool.MAX_ELEMENTS, lambda: None)
        mesh = NS(vertices=CountsOnly(8), edges=CountsOnly(12),
                  polygons=CountsOnly(6), loops=CountsOnly(24))
        self.error('geometry_limit', tool._copy, mesh, None, 4096, 8192, 49, lambda: None)

    def test_ngon_not_copied(self):
        class Face:
            loop_total = 5
            @property
            def vertices(self): raise AssertionError('n-gon copied')
        mesh = NS(vertices=[NS(co=p) for p in VERTICES], edges=[], polygons=[Face()], loops=[0]*5)
        identity = tuple(tuple(int(r == c) for c in range(4)) for r in range(4))
        self.error('unsupported_faces', tool._copy, mesh, identity, 4096, 8192,
                   tool.MAX_ELEMENTS, lambda: None)

    def test_options_before_blender_import(self):
        for options in ({'max_vertices': 4097}, {'max_faces': 8193}, {'max_elements': -1},
                        {'max_elements': tool.MAX_ELEMENTS+1}, {'budget_s': float('nan')},
                        {'budget_s': 3}, {'budget_s': True}, {'evaluated': 1}):
            self.error('invalid_input', tool.extract_capture_geometry, None, **options)
        self.error('evaluated_unsupported', tool.extract_capture_geometry, None, evaluated=True)

    def test_worker_thread_rejected(self):
        errors = []
        def run():
            try: tool.extract_capture_geometry(None)
            except tool.GeometryTransferError as exc: errors.append(exc.code)
        t = threading.Thread(target=run)
        t.start()
        t.join()
        self.assertEqual(errors, ['main_thread_required'])

    def test_import_is_lazy_and_extractor_has_no_mutating_calls(self):
        result = subprocess.run([sys.executable, '-S', '-B', '-c',
            'from aiball3d.capture_geometry import extract_capture_geometry; import sys; '
            'assert not {"bpy", "bmesh", "mathutils"} & sys.modules.keys()'], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        tree = ast.parse(Path(tool.__file__).read_text())
        calls = {ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
        for name in calls:
            self.assertFalse(any(word in name for word in (
                'bpy.ops', 'evaluated_get', 'depsgraph', 'to_mesh', 'handlers',
                'select_set', 'frame_set', '.update', '.validate', '.new', 'subprocess'))
                and name not in ('used.update', 'surface_edges.update'))
            self.assertNotIn(name, ('open', 'exec', 'eval', 'print'))

    def test_backend_error_hides_details(self):
        for bad_ver in ((5, 1), (5, 4)):
            with self.subTest(bad_ver=bad_ver):
                fake = NS(app=NS(version=bad_ver))
                with patch.dict(sys.modules, bpy=fake), patch.object(tool.time, 'monotonic', return_value=0):
                    self.error('unsupported_blender', tool.extract_capture_geometry, None)
        for ok_ver in ((5, 2), (5, 3)):
            with self.subTest(ok_ver=ok_ver):
                fake = NS(app=NS(version=ok_ver))
                with patch.dict(sys.modules, bpy=fake), patch.object(tool.time, 'monotonic', return_value=0):
                    # Context is deliberately unavailable. Works on the target Python.
                    code = 'backend_error' if sys.version_info[:2] == (3, 13) else 'unsupported_blender'
                    self.error(code, tool.extract_capture_geometry, None)


if __name__ == '__main__': unittest.main()
