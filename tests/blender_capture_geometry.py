# SPDX-License-Identifier: GPL-3.0-or-later
"""T3 synthetic cloud tests. Never run in a live/owner Blender session."""
import json
import math
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
import bpy
from mathutils import Quaternion
from aiball3d import capture_geometry as tool
from aiball3d.capture_packet import dumps
from aiball3d.ortho_projection import OrthoProjection
from tests.blender_spatial_adapter import cube, mesh_object
from tests.blender_view_capture_spike import source_state


# Test-only explicit in-memory transfer to a standalone client; the toolkit
# extractor has no subprocess, serialization, networking or rendering path.
CLIENT = '''
import json, sys, tempfile
from pathlib import Path
from aiball3d.capture_geometry import capture_arguments
from aiball3d.capture_packet import loads
from aiball3d.isolated_capture import capture_orthographic, CaptureError, _decode_png
packet = loads(sys.stdin.buffer.read())
centre, failure = json.loads(sys.argv[1]), sys.argv[2] == '1'
assert 'bpy' not in sys.modules
with tempfile.TemporaryDirectory(dir='/tmp') as directory:
    try:
        with capture_orthographic(**capture_arguments(packet), python_executable=sys.executable,
                temp_dir=directory, view='top', centre=centre, span_x=8, width=64, height=64,
                timeout_s=.1 if failure else 30) as capture:
            rows = _decode_png(capture.png_path.read_bytes(), 64, 64)
            pixels = [(x,y) for y,row in enumerate(rows) for x in range(64) if row[x*4+3] > 127]
            for point in packet['vertices']:
                expected = (32+8*(point[0]-centre[0]), 32-8*(point[1]-centre[1]))
                assert max(abs(a-b) for a,b in zip(capture.calibration.world_to_pixel(point),expected)) < 1e-4
            result = dict(area=len(pixels), bounds=[min(x for x,y in pixels),max(x for x,y in pixels),
                min(y for x,y in pixels),max(y for x,y in pixels)], blender=capture.metadata['blender'])
            assert not Path('/proc/'+str(capture.metadata['pid'])).exists()
            path = capture.png_path
        assert not path.exists()
    except CaptureError as exc:
        assert failure and exc.code == 'worker_timeout'
        result = dict(error=exc.code)
    assert not list(Path(directory).iterdir())
print(json.dumps(result))
'''
DEFAULT_OBJECT = object()


class BlenderGeometryTransferTests(unittest.TestCase):
    def setUp(self):
        from aiball3d._compat import is_supported_runtime
        self.assertTrue(is_supported_runtime(bpy.app.version, sys.version_info),
                        (bpy.app.version, sys.version_info[:2]))
        self.assertTrue(bpy.app.background)
        self.assertFalse(bpy.data.filepath)
        if bpy.context.mode != 'OBJECT': bpy.ops.object.mode_set(mode='OBJECT')
        for obj in list(bpy.data.objects): bpy.data.objects.remove(obj, do_unlink=True)
        for mesh in list(bpy.data.meshes):
            if not mesh.users: bpy.data.meshes.remove(mesh)
        self.obj = cube('T3 synthetic cube')
        self.obj.select_set(True)
        bpy.context.view_layer.objects.active = self.obj
        bpy.context.scene.render.engine = 'CYCLES'
        bpy.context.scene.unit_settings.system = 'METRIC'
        bpy.context.scene.unit_settings.scale_length = .01
        bpy.context.view_layer.update()
        self.events = []
        def callback(*args): self.events.append('called')
        self.callback = callback
        for name in ('depsgraph_update_pre', 'depsgraph_update_post', 'render_pre',
                     'frame_change_pre', 'frame_change_post'):
            handlers = getattr(bpy.app.handlers, name)
            handlers.append(callback)
            self.addCleanup(handlers.remove, callback)

    def state(self):
        return (source_state(), tuple((o.session_uid, tuple(o.delta_location), tuple(o.delta_scale),
                tuple(o.rotation_quaternion), tuple(o.delta_rotation_euler),
                tuple(tuple(row) for row in o.matrix_parent_inverse)) for o in bpy.data.objects))

    def extract(self, obj=DEFAULT_OBJECT, **kwargs):
        before = self.state()
        self.events.clear()
        try:
            return tool.extract_capture_geometry(self.obj if obj is DEFAULT_OBJECT else obj, **kwargs)
        finally:
            self.assertEqual(self.state(), before, 'source scene or handlers changed')
            self.assertEqual(self.events, [], 'a source callback ran')

    def reject(self, code, obj=DEFAULT_OBJECT, **kwargs):
        with self.assertRaises(tool.GeometryTransferError) as cm: self.extract(obj, **kwargs)
        self.assertEqual(cm.exception.code, code)

    def test_cube_provenance_repeatability_and_detached_copy(self):
        first = self.extract()
        self.assertEqual(len(first['vertices']), 8)
        self.assertEqual(len(first['faces']), 6)
        self.assertEqual(first['source_object'], dict(name=self.obj.name, uid=str(self.obj.session_uid)))
        self.assertEqual(first['source_mesh']['uid'], str(self.obj.data.session_uid))
        self.assertEqual(first['geometry'], 'base')
        self.assertTrue(first['modifiers_excluded'])
        self.assertEqual(first['modifier_count'], 0)
        self.assertEqual(json.dumps(first, allow_nan=False), json.dumps(self.extract(), allow_nan=False))
        self.assertLess(len(json.dumps(first)), 2048)
        self.obj.data.vertices[0].co.x = 10
        self.assertEqual(first['vertices'][0], (-1., -1., -1.))

    def test_pending_translation_rotation_nonuniform_scale_world_projection(self):
        stale = tuple(tuple(r) for r in self.obj.matrix_world)
        self.obj.location = (2, 3, 4)
        self.obj.rotation_euler.z = math.pi/2
        self.obj.scale = (2, 3, .5)
        packet = self.extract()
        self.assertEqual(tuple(tuple(r) for r in self.obj.matrix_world), stale)
        for local, world in zip(self.obj.data.vertices, packet['vertices']):
            x, y, z = local.co
            expected = (2-3*y, 3+2*x, 4+.5*z)
            for a,b in zip(world,expected): self.assertAlmostEqual(a,b,places=5)
            for right,up in (((1,0,0),(0,1,0)), ((1,0,0),(0,0,1)), ((0,1,0),(0,0,1))):
                p = OrthoProjection((2,3,4), right, up, 8, 8, 64, 64)
                pixels = p.world_to_pixel(world)
                expected_px = (32+8*sum((a-c)*r for a,c,r in zip(expected,p.centre,right)),
                               32-8*sum((a-c)*u for a,c,u in zip(expected,p.centre,up)))
                for a,b in zip(pixels,expected_px): self.assertAlmostEqual(a,b,places=4)

    def test_parent_inverse_and_delta_channels(self):
        parent = bpy.data.objects.new('Parent', None)
        bpy.context.collection.objects.link(parent)
        parent.location.x = 10
        self.obj.parent = parent
        self.obj.matrix_parent_inverse.translation.x = -3
        self.obj.delta_location.x = 2
        self.obj.delta_scale.y = 2
        packet = self.extract()
        self.assertEqual(packet['vertices'][0], (8., -2., -1.))

    def test_quaternion_reflection_and_delta_rotation(self):
        self.obj.rotation_mode = 'QUATERNION'
        self.obj.rotation_quaternion = Quaternion((0,0,1), math.pi/2)
        self.obj.scale.x = -2
        self.obj.delta_location.z = 3
        self.obj.delta_rotation_quaternion = Quaternion((0,0,1), math.pi/2)
        packet = self.extract()
        for vertex, point in zip(self.obj.data.vertices, packet['vertices']):
            x,y,z = vertex.co
            for a,b in zip(point,(2*x,-y,z+3)): self.assertAlmostEqual(a,b,places=5)

    def test_modifiers_excluded_without_evaluation(self):
        first = self.extract()
        for kind in ('SUBSURF', 'ARRAY', 'NODES'):
            modifier = self.obj.modifiers.new('Excluded', kind)
            if kind == 'SUBSURF': modifier.levels = 6
        second = self.extract()
        self.assertEqual(second['vertices'], first['vertices'])
        self.assertEqual(second['faces'], first['faces'])
        self.assertEqual(second['modifier_count'], 3)
        self.reject('evaluated_unsupported', evaluated=True)

    def test_invalid_objects_types_and_membership(self):
        for obj in (None, 'T3 synthetic cube', 1, [], object()): self.reject('invalid_object', obj)
        for data in (None, bpy.data.curves.new('Curve', 'CURVE')):
            obj = bpy.data.objects.new('Not mesh', data)
            bpy.context.collection.objects.link(obj)
            self.reject('unsupported_geometry', obj)
        unlinked = bpy.data.objects.new('Not in scene', self.obj.data)
        self.reject('invalid_object', unlinked)
        owner = self.obj.evaluated_get(bpy.context.view_layer.depsgraph)  # fixture only
        self.reject('invalid_object', owner)

    def test_instances_and_shape_keys_rejected(self):
        self.obj.instance_type = 'VERTS'
        self.reject('unsupported_geometry')
        self.obj.instance_type = 'NONE'
        self.obj.shape_key_add(name='Basis')
        self.reject('unsupported_geometry')

    def test_edit_mode_rejected_without_sync(self):
        bpy.ops.object.mode_set(mode='EDIT')  # fixture only
        import bmesh
        bm = bmesh.from_edit_mesh(self.obj.data)
        bm.verts.ensure_lookup_table()
        bm.verts[0].co.x = 7  # pending edit data must remain untouched
        before = tuple(tuple(v.co) for v in bm.verts)
        try:
            self.reject('unsupported_geometry')
            self.assertEqual(tuple(tuple(v.co) for v in bm.verts), before)
        finally:
            bpy.ops.object.mode_set(mode='OBJECT')

    def test_constraints_animation_drivers_and_parent_graph_dependency(self):
        constraint = self.obj.constraints.new('COPY_LOCATION')
        self.reject('base_transform_unavailable')
        self.obj.constraints.remove(constraint)
        self.obj.keyframe_insert('location')
        self.reject('base_transform_unavailable')
        self.obj.animation_data_clear()
        self.obj.driver_add('location', 0)
        self.reject('base_transform_unavailable')
        self.obj.animation_data_clear()
        parent = bpy.data.objects.new('Constrained parent', None)
        bpy.context.collection.objects.link(parent)
        parent.constraints.new('COPY_LOCATION')
        self.obj.parent = parent
        self.reject('base_transform_unavailable')
        parent = cube('Vertex parent')
        self.obj.parent = parent
        self.obj.parent_type = 'VERTEX'
        self.reject('base_transform_unavailable')

    def test_limits_exact_and_one_below(self):
        self.extract(max_vertices=8, max_faces=6, max_elements=50)
        for options in ({'max_vertices':7}, {'max_faces':5}, {'max_elements':49}):
            self.reject('geometry_limit', **options)
        oversized = mesh_object('Oversized', [(0,0,0)]*4097, [(0,1,2)])
        self.reject('geometry_limit', oversized)
        oversized_faces = mesh_object('Many faces', [(0,0,0),(1,0,0),(0,1,0)], [(0,1,2)]*8193)
        self.reject('geometry_limit', oversized_faces)

    def test_capture_hard_caps_are_usable(self):
        points = [(x/64,y/64,0) for y in range(64) for x in range(64)]
        faces = [(y*64+x,y*64+x+1,(y+1)*64+x+1,(y+1)*64+x) for y in range(63) for x in range(63)]
        grid = mesh_object('Exact vertex cap', points, faces)
        self.assertEqual(len(self.extract(grid)['vertices']), 4096)
        quads = mesh_object('Exact face and loop caps', [(0,0,0),(1,0,0),(1,1,0),(0,1,0)],
                            [(0,1,2,3)]*8192)
        packet = self.extract(quads)
        self.assertEqual(len(packet['faces']), 8192)
        self.assertEqual(sum(map(len, packet['faces'])), 32768)

    def test_rigid_body_transform_rejected(self):
        bpy.ops.rigidbody.object_add()  # disposable fixture only
        self.reject('base_transform_unavailable')

    def test_loose_ngon_empty_and_out_of_range(self):
        self.reject('invalid_geometry', mesh_object('Empty', [], []))
        self.reject('unsupported_faces', mesh_object('Ngon', [(0,0,0),(1,0,0),(2,1,0),(1,2,0),(0,1,0)], [(0,1,2,3,4)]))
        self.reject('incomplete_geometry', mesh_object('Loose', [(0,0,0),(1,0,0),(0,1,0),(9,9,9)], [(0,1,2)]))
        wire = cube('Wire')
        wire.data.edges.add(1)
        wire.data.edges[-1].vertices = (0,7)
        self.reject('incomplete_geometry', wire)
        self.obj.location.x = 1002
        self.reject('invalid_geometry')

    def test_deadline_and_backend_failure_leave_no_resources(self):
        self.reject('deadline', budget_s=0)
        with patch.object(tool, '_copy', side_effect=RuntimeError('private source detail')):
            self.reject('backend_error')
        with patch.object(tool.time, 'monotonic', side_effect=[0]+[0]*10+[3]*100):
            self.reject('deadline')
        self.extract()  # recovery and no leaked Blender IDs

    def test_registered_handlers_are_active_outside_extraction(self):
        self.extract()
        self.obj.location.x = 1
        bpy.context.view_layer.update()  # fixture positive control
        self.assertTrue(self.events)

    def test_explicit_extraction_capture_roundtrip_and_failure(self):
        for transformed, failure in ((False,False), (True,False), (True,True)):
            if transformed:
                self.obj.location = (2,3,4)
                self.obj.rotation_euler.z = math.pi/2
                self.obj.scale = (2,1,.5)
            packet = self.extract()
            before = self.state()
            centre = (2,3,4) if transformed else (0,0,0)
            encoded = dumps(packet)
            proc = subprocess.run([sys.executable, '-B', '-c', CLIENT, json.dumps(centre),
                                   '1' if failure else '0'], cwd=REPO,
                input=encoded, capture_output=True, timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode()[-2000:])
            result = json.loads(proc.stdout)
            if failure:
                self.assertEqual(result, dict(error='worker_timeout'))
            else:
                self.assertEqual(result['bounds'], [24,39,16,47] if transformed else [24,39,24,39])
                self.assertEqual(result['area'], 512 if transformed else 256)
            self.assertEqual(self.state(), before)
            self.assertEqual(self.events, [])
            print('T3_TRANSFER', json.dumps(dict(transformed=transformed, failure=failure,
                  source_unchanged=True, callbacks=0, packet_bytes=len(encoded), **result)), flush=True)


if __name__ == '__main__':
    print('T3_ENV', bpy.app.version_string, bpy.app.build_hash.decode(), sys.version, flush=True)
    unittest.main(verbosity=2)
