# SPDX-License-Identifier: GPL-3.0-or-later
"""Adapter checks which need no Blender; existing 51 core tests stay unchanged."""

import ast
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest

from aiball3d import blender_spatial as adapter
from aiball3d.spatial import engine as core


ROOT = Path(__file__).resolve().parents[1]


class AdapterStaticTests(unittest.TestCase):
    def test_import_does_not_load_blender(self):
        result = subprocess.run([sys.executable, '-S', '-B', '-c',
                                 'from aiball3d import blender_spatial; '
                                 'import sys; assert not {"bpy", "mathutils", "bmesh"} & sys.modules.keys()'],
                                cwd=ROOT, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_operators_or_rna_writes_in_adapter(self):
        tree = ast.parse((ROOT / 'aiball3d/blender_spatial.py').read_text())
        writes = []
        forbidden = {'ops', 'select_set', 'hide_set', 'frame_set', 'mode_set',
                     'save_mainfile', 'save_as_mainfile', 'remove', 'new'}
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                self.assertNotIn(node.attr, forbidden, (node.lineno, node.attr))
                if isinstance(node.ctx, (ast.Store, ast.Del)):
                    writes.append(node.lineno)
        self.assertEqual(writes, [])

    def test_rna_size_limits_precede_polygon_scan(self):
        class NeverScan:
            def __init__(self, count):
                self.count = count
            def __len__(self):
                return self.count
            def __iter__(self):
                raise AssertionError('oversize geometry scanned')
        for vertices, loops, polygons in ((50001, 3, 1), (3, 150001, 1), (3, 3, 25001)):
            mesh = SimpleNamespace(vertices=NeverScan(vertices), loops=NeverScan(loops),
                                   polygons=NeverScan(polygons))
            with self.assertRaises(core._Stop) as stopped:
                adapter._sizes([mesh, mesh], lambda: None)
            self.assertEqual(stopped.exception.code, 'geometry_limit')
            self.assertTrue(stopped.exception.partial)

    def test_ngon_triangle_estimate_checked_before_copy(self):
        mesh = SimpleNamespace(vertices=[None] * 3, loops=[None] * 25003,
                               polygons=[SimpleNamespace(loop_total=25003)])
        with self.assertRaises(core._Stop) as stopped:
            adapter._sizes([mesh, mesh], lambda: None)
        self.assertEqual(stopped.exception.code, 'geometry_limit')

    def test_missing_evaluated_mesh_is_invalid_and_cleared(self):
        cleared = []
        graph = object()
        evaluated = SimpleNamespace(to_mesh=lambda **kwargs: None,
                                    to_mesh_clear=lambda: cleared.append(True))
        obj = SimpleNamespace(evaluated_get=lambda depsgraph: evaluated)
        context = SimpleNamespace(evaluated_depsgraph_get=lambda: graph)
        with self.assertRaises(core._Stop) as stopped:
            adapter._extract(context, (obj, obj), ({}, {}), lambda: None)
        self.assertEqual(stopped.exception.code, 'invalid_geometry')
        self.assertEqual(cleared, [True])

    def test_invalid_request_rejected_without_host(self):
        for request in (None, [], {}, {'context': None, 'subject': {}, 'support': {}}):
            result = json.loads(adapter.spatial_map(request))
            self.assertEqual(result['error'], 'invalid_request')


if __name__ == '__main__':
    unittest.main()
