# SPDX-License-Identifier: GPL-3.0-or-later
"""Disposable bpy 5.2 LTS / 5.3 fixture; no owner scene."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy
from aiball3d._compat import is_supported_runtime
from aiball3d.multi_capture_geometry import extract_capture_geometries
from aiball3d.capture_geometry import GeometryTransferError
from aiball3d.capture_packet import dumps, loads
from tests.blender_spatial_adapter import cube
from tests.blender_view_capture_spike import source_state

class BlenderMulti(unittest.TestCase):
    def setUp(self):
        self.assertTrue(is_supported_runtime(bpy.app.version, sys.version_info))
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.a = cube('A'); self.b = bpy.data.objects.new('B', self.a.data)
        bpy.context.scene.collection.objects.link(self.b)
        bpy.context.view_layer.update()
        self.b.location.x = 4
        self.events = []
        def cb(*args): self.events.append(1)
        for name in ('depsgraph_update_pre', 'depsgraph_update_post', 'render_pre'):
            handlers = getattr(bpy.app.handlers, name); handlers.append(cb); self.addCleanup(handlers.remove, cb)

    def extract(self, objs, **kw):
        before = source_state(); self.events.clear()
        try: return extract_capture_geometries(objs, **kw)
        finally:
            self.assertEqual(before, source_state()); self.assertEqual(self.events, [])

    def reject(self, objs, code='visibility_unavailable', **kw):
        with self.assertRaises(GeometryTransferError) as e: self.extract(objs, **kw)
        self.assertEqual(e.exception.code, code)

    def test_two_four_shared_pending_and_roundtrip(self):
        result = self.extract([self.a, self.b]); records = loads(dumps(result))['objects']
        self.assertEqual(records[0]['source_mesh'], records[1]['source_mesh'])
        self.assertEqual(records[1]['vertices'][0][0] - records[0]['vertices'][0][0], 4)
        c = cube('C'); d = cube('D'); bpy.context.view_layer.update()
        self.assertEqual(len(self.extract([self.a,self.b,c,d])['objects']), 4)
        self.reject([self.a,self.a], 'invalid_object')
        self.reject([self.a,self.b], 'geometry_limit', max_vertices=15)
        self.reject([self.a,self.b], 'geometry_limit', max_faces=11)
        self.reject([self.a,self.b], 'geometry_limit', max_elements=99)

    def test_object_visibility_and_unsupported(self):
        for name in ('hide_render','hide_viewport','visible_camera'):
            old = getattr(self.a,name); setattr(self.a,name, not old)
            self.reject([self.a,self.b]); setattr(self.a,name,old)
        self.a.hide_set(True); self.reject([self.a,self.b]); self.a.hide_set(False)
        self.a.data.shape_keys  # no mutation
        empty = bpy.data.objects.new('empty',None); bpy.context.scene.collection.objects.link(empty)
        bpy.context.view_layer.update(); self.reject([self.a,empty], 'unsupported_geometry')
        self.a.constraints.new('COPY_LOCATION'); self.reject([self.a,self.b], 'base_transform_unavailable')

    def test_nested_and_ambiguous_paths(self):
        scene=bpy.context.scene; root=scene.collection
        outer=bpy.data.collections.new('outer'); inner=bpy.data.collections.new('inner')
        root.children.link(outer); outer.children.link(inner); inner.objects.link(self.a); root.objects.unlink(self.a)
        bpy.context.view_layer.update(); lc=bpy.context.view_layer.layer_collection.children[outer.name]
        self.extract([self.a,self.b])
        for owner, attr in ((outer,'hide_render'),(outer,'hide_viewport'),(lc,'hide_viewport'),(lc,'exclude')):
            setattr(owner,attr,True); self.reject([self.a,self.b]); setattr(owner,attr,False)
        root.objects.link(self.a); outer.hide_render=True
        self.reject([self.a,self.b])

if __name__ == '__main__': unittest.main(verbosity=2)
