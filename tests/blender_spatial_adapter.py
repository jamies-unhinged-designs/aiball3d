# SPDX-License-Identifier: GPL-3.0-or-later
"""Tiny synthetic Blender-only fixtures; run with --python, never a live file.

Uses no add-ons, bridge, network, owner assets or renders. Saves/links only tiny
disposable fixtures in TemporaryDirectory. The separate Linux
launcher denies network syscalls; invocation and limits are recorded in the
Step 1b handoff. Not named test_* so plain Python keeps its 51-test suite.
"""

from pathlib import Path
from contextlib import contextmanager
import copy
import hashlib
import itertools
import json
import math
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bpy
from aiball3d import blender_spatial as adapter
from aiball3d.spatial import engine as core
from tests.spatial_fixtures import FakeClock, ReferenceCaster, patch as analytic_patch


def identity(obj):
    return {"name": obj.name, "uid": str(obj.session_uid)}


def context_identity():
    scene = bpy.context.scene
    return {"scene_uid": str(scene.session_uid), "view_layer": bpy.context.view_layer.name,
            "frame": scene.frame_current, "subframe": scene.frame_subframe}


def mesh_object(name, points, faces):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(points, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    return obj


def square(name, z=0, extent=0.5):
    return mesh_object(name, [(-extent, -extent, z), (extent, -extent, z),
                              (extent, extent, z), (-extent, extent, z)],
                       [(0, 1, 2), (0, 2, 3)])


def cube(name):
    points = list(itertools.product((-1, 1), repeat=3))
    return mesh_object(name, points, [(0, 1, 3, 2), (4, 6, 7, 5),
                                     (0, 4, 5, 1), (2, 3, 7, 6),
                                     (0, 2, 6, 4), (1, 5, 7, 3)])


def snapshot():
    scene = bpy.context.scene
    return (scene.as_pointer(), context_identity(), bpy.context.mode,
            bpy.context.view_layer.objects.active,
            tuple(sorted(o.name for o in bpy.context.selected_objects)),
            tuple((o.name, o.as_pointer(), o.data.as_pointer() if o.data else None,
                   o.parent, tuple(tuple(r) for r in o.matrix_world),
                   tuple(o.location), tuple(o.rotation_euler), tuple(o.scale),
                   o.hide_viewport, o.hide_render, o.hide_get(), o.select_get(),
                   tuple((m.name, m.type, m.show_viewport) for m in o.modifiers),
                   tuple(tuple(v.co) for v in o.data.vertices) if o.type == 'MESH' else (),
                   tuple(tuple(e.vertices) for e in o.data.edges) if o.type == 'MESH' else (),
                   o.library, o.override_library,
                   (o.data.library, o.data.override_library) if o.data else (),
                   tuple(tuple(p.vertices) for p in o.data.polygons) if o.type == 'MESH' else ())
                  for o in sorted(scene.objects, key=lambda x: x.name)),
            (scene.unit_settings.system, scene.unit_settings.scale_length),
            tuple((p.identifier, len(getattr(bpy.data, p.identifier)))
                  for p in bpy.data.bl_rna.properties
                  if p.type == 'COLLECTION'), bpy.data.filepath, bpy.data.is_dirty)


class BlenderAdapterTests(unittest.TestCase):
    def setUp(self):
        if bpy.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        for mesh in list(bpy.data.meshes):
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        scene = bpy.context.scene
        scene.frame_set(7, subframe=0.25)
        scene.unit_settings.system = 'METRIC'
        scene.unit_settings.scale_length = 1
        self.subject = square('Subject')
        self.support = square('Support', extent=2)
        self.subject.select_set(True)
        bpy.context.view_layer.objects.active = self.subject
        bpy.context.view_layer.update()

    def request(self):
        return {"context": context_identity(), "subject": identity(self.subject),
                "support": identity(self.support), "tolerance_m": 0.002}

    def measure(self, request=None, **kwargs):
        before = snapshot()
        req = self.request() if request is None else request
        original = copy.deepcopy(req)
        text = adapter.spatial_map(req, **kwargs)
        self.assertEqual(req, original)
        self.assertEqual(snapshot(), before, 'persistent scene/file state changed')
        self.assertLessEqual(len(text.encode('utf-8')), 3072)
        result = json.loads(text)
        self.assertEqual(result['schema'], 'aiball3d.spatial_map/1')
        self.assertLessEqual(result['sample_counts']['cast'], 32)
        self.assertNotIn('SECRET_FAILURE', text)
        return result

    def assert_complete(self, result, assessment):
        self.assertEqual(result['state'], 'complete', result)
        self.assertIsNone(result['error'], result)
        self.assertEqual(result['sample_assessment'], assessment, result)

    def oracle(self, meshes=None):
        independent = meshes is not None
        extracted = adapter._extract(bpy.context, (self.subject, self.support),
                                  (identity(self.subject), identity(self.support)), lambda: None)
        if meshes is None:
            meshes = extracted
        else:
            # Expected coordinates come from fixture math, never evaluated RNA
            # or the adapter. Check extraction as well as the public result.
            for actual, expected in zip(extracted, meshes):
                self.assertEqual(actual.triangles, expected.triangles)
                self.assertEqual(len(actual.vertices), len(expected.vertices))
                for point, target in zip(actual.vertices, expected.vertices):
                    for value, wanted in zip(point, target):
                        self.assertAlmostEqual(value, wanted, delta=1e-6)
        self.assertTrue(all(type(p) is tuple and all(type(v) is float for v in p)
                            for m in extracted for p in m.vertices))
        self.assertTrue(all(type(t) is tuple and all(type(i) is int for i in t)
                            for m in extracted for t in m.triangles))
        expected = json.loads(core.spatial_map(self.request(), context_identity(), *meshes,
                              unit_system=bpy.context.scene.unit_settings.system,
                              scale_length=bpy.context.scene.unit_settings.scale_length,
                              caster=ReferenceCaster(meshes[1])))
        result = self.measure()
        self.assertEqual(result['state'], expected['state'])
        self.assertEqual(result['sample_assessment'], expected['sample_assessment'])
        self.assertEqual(result['sample_counts'], expected['sample_counts'])
        epsilon = max(1e-9, result['precision_bu'])
        if independent:
            for key, mesh in zip(('subject', 'support'), meshes):
                for axis in range(3):
                    low = min(p[axis] for p in mesh.vertices)
                    high = max(p[axis] for p in mesh.vertices)
                    for bound, wanted in (('min', low), ('max', high), ('dimensions', high - low)):
                        self.assertAlmostEqual(result['bounds_bu'][key][bound][axis], wanted,
                                               delta=epsilon)
        if expected['clearance_bu'] is not None:
            for key in ('min', 'max'):
                self.assertAlmostEqual(result['clearance_bu'][key], expected['clearance_bu'][key],
                                       delta=epsilon)
        return result

    def saved_file_preservation(self, *, require_clean):
        other = square('ActiveSentinel', z=12)
        other.select_set(True)
        self.subject.select_set(False)
        self.support.select_set(True)
        bpy.context.view_layer.objects.active = other
        self.subject.location = (0.1, -0.2, 0.005)
        self.subject.rotation_euler.z = 0.23
        self.subject.scale = (-1.2, 0.8, 2)
        bpy.context.view_layer.update()
        with tempfile.TemporaryDirectory(prefix='aiball3d-clean-') as directory:
            path = Path(directory) / 'clean.blend'
            try:
                bpy.ops.wm.save_as_mainfile(filepath=str(path), check_existing=False)
                # Reopen only our own fixture. Do not fake/reset the read-only
                # dirty flag: some background runtimes never clear it.
                bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
                self.subject = bpy.data.objects['Subject']
                self.support = bpy.data.objects['Support']
                self.assertTrue(bpy.data.is_saved)
                if require_clean:
                    if bpy.app.background and bpy.app.version == (4, 3, 2) and bpy.data.is_dirty:
                        self.skipTest('BLOCKED: Blender 4.3.2 background save/reopen leaves is_dirty=True; '
                                      'no genuinely clean starting state')
                    self.assertFalse(bpy.data.is_dirty, 'fixture must start saved and clean')
                self.assertEqual(Path(bpy.data.filepath), path)
                self.assertEqual(bpy.context.scene.frame_current, 7)
                self.assertEqual(bpy.context.scene.frame_subframe, 0.25)
                self.assertEqual(bpy.context.view_layer.objects.active.name, 'ActiveSentinel')
                self.assertEqual({o.name for o in bpy.context.selected_objects},
                                 {'ActiveSentinel', 'Support'})
                self.assertLess(path.stat().st_size, 1048576)
                digest = hashlib.sha256(path.read_bytes()).digest()
                before = snapshot()
                self.assert_complete(self.measure(), 'sampled_gap')
                stale = self.request()
                stale['context']['frame'] += 1
                self.assertEqual(self.measure(stale)['error'], 'context_mismatch')
                with patch.object(adapter, '_copy_mesh', side_effect=RuntimeError('SECRET_FAILURE')):
                    self.assertEqual(self.measure()['error'], 'backend_error')
                self.assert_complete(self.measure(), 'sampled_gap')
                self.assertEqual(snapshot(), before)
                if require_clean:
                    self.assertFalse(bpy.data.is_dirty)
                self.assertEqual(hashlib.sha256(path.read_bytes()).digest(), digest)
            finally:
                # Leave no current file referencing the disposable path.
                bpy.ops.wm.read_factory_settings(use_empty=True)

    def test_saved_file_preserved(self):
        self.saved_file_preservation(require_clean=False)

    def test_saved_clean_file_preserved(self):
        self.saved_file_preservation(require_clean=True)

    # Smallest smoke fixtures run first via --smoke, before the wider suite.
    def test_interior_contact(self):
        self.assert_complete(self.measure(), 'within_tolerance')
        self.oracle()

    def test_five_mm_gap(self):
        self.subject.location.z = 0.005
        bpy.context.view_layer.update()
        result = self.oracle()
        self.assert_complete(result, 'sampled_gap')
        self.assertAlmostEqual(result['clearance_m']['min'], 0.005, delta=result['precision_bu'])

    def test_fifty_mm_gap_and_embedded(self):
        for z, kind in ((0.05, 'sampled_gap'), (-0.05, 'surface_above_sample')):
            self.subject.location.z = z
            bpy.context.view_layer.update()
            self.assert_complete(self.oracle(), kind)

    def test_parent_rotation_and_negative_unapplied_scale(self):
        parent = bpy.data.objects.new('Parent', None)
        bpy.context.collection.objects.link(parent)
        parent.location = (3, -2, 0.25)
        parent.rotation_euler.z = 0.31
        self.subject.parent = self.support.parent = parent
        self.subject.rotation_euler.z = 0.27
        self.subject.scale = (-1.2, 0.8, 2)
        self.subject.location.z = 0.005
        self.support.rotation_euler.z = -0.19
        self.support.scale = (1.3, -1.2, 0.9)
        bpy.context.view_layer.update()
        # Independent analytic composition, rather than reusing extraction as
        # its own transform oracle: scale, child Z rotation, then parent pose.
        expected = []
        for obj, extent, angle, z in (
                (self.subject, 0.5, 0.58, 0.255),
                (self.support, 2.0, 0.12, 0.25)):
            points = []
            for x, y in ((-extent, -extent), (extent, -extent),
                         (extent, extent), (-extent, extent)):
                x, y = x * obj.scale.x, y * obj.scale.y
                points.append((3 + x * math.cos(angle) - y * math.sin(angle),
                               -2 + x * math.sin(angle) + y * math.cos(angle), z))
            expected.append(core.WorldMesh(identity(obj), points, [(0, 1, 2), (0, 2, 3)]))
        result = self.oracle(expected)
        self.assert_complete(result, 'sampled_gap')
        self.assertAlmostEqual(result['clearance_bu']['min'], 0.005, delta=result['precision_bu'])

    def test_evaluated_matrix_includes_constraint(self):
        target = bpy.data.objects.new('TransformTarget', None)
        bpy.context.collection.objects.link(target)
        target.location = (0.2, -0.1, 0.005)
        constraint = self.subject.constraints.new('COPY_LOCATION')
        constraint.target = target
        bpy.context.view_layer.update()
        local = analytic_patch(identity(self.subject))
        subject = core.WorldMesh(identity(self.subject),
                                 [(x + 0.2, y - 0.1, z + 0.005) for x, y, z in local.vertices],
                                 local.triangles)
        result = self.oracle((subject, analytic_patch(identity(self.support), extent=2)))
        self.assert_complete(result, 'sampled_gap')
        self.assertAlmostEqual(result['clearance_bu']['min'], 0.005, delta=result['precision_bu'])

    def test_unrelated_distant_object_not_in_bvh_or_precision(self):
        square('Unrelated', z=500, extent=10000)
        self.subject.location.z = 0.005
        bpy.context.view_layer.update()
        self.assert_complete(self.oracle(), 'sampled_gap')

    def test_sloped_support(self):
        self.support.rotation_euler.x = 0.03
        bpy.context.view_layer.update()
        local = analytic_patch(identity(self.support), extent=2)
        support = core.WorldMesh(identity(self.support),
                                 [(x, y * math.cos(0.03), y * math.sin(0.03))
                                  for x, y, _ in local.vertices], local.triangles)
        result = self.oracle((analytic_patch(identity(self.subject)), support))
        self.assert_complete(result, 'mixed')
        # The support plane is z = y*tan(0.03); subject samples span y=+/-0.5.
        for key, sign in (('min', -1), ('max', 1)):
            self.assertAlmostEqual(result['clearance_bu'][key], sign * 0.5 * math.tan(0.03),
                                   delta=result['precision_bu'])

    def test_miss(self):
        self.subject.location.x = 10
        bpy.context.view_layer.update()
        result = self.oracle()
        self.assertEqual(result['sample_assessment'], 'unknown')
        self.assertIn('ray_miss', result['reasons'])

    def test_edge_aligned_rays_recorded_separately(self):
        self.subject.scale = (4, 4, 1)
        bpy.context.view_layer.update()
        result = self.measure()
        self.assertEqual(result['state'], 'complete')
        self.assertEqual(result['sample_counts']['planned'], 6)
        print('EDGE_ALIGNED_OBSERVATION', json.dumps(result['sample_counts'], sort_keys=True))
        self.assertEqual(result['sample_counts']['cast'], 6)
        self.assertIn(result['sample_assessment'], ('within_tolerance', 'unknown'))

    def test_unit_systems_and_precision(self):
        scene = bpy.context.scene
        for system in ('METRIC', 'IMPERIAL'):
            scene.unit_settings.system = system
            scene.unit_settings.scale_length = 0.1
            self.subject.location.z = 0.05
            bpy.context.view_layer.update()
            self.assert_complete(self.oracle(), 'sampled_gap')
        scene.unit_settings.system = 'NONE'
        req = self.request()
        del req['tolerance_m']
        req['tolerance_bu'] = 0.002
        self.assert_complete(self.measure(req), 'sampled_gap')
        req['tolerance_bu'] = 1e-10
        import mathutils.bvhtree
        with patch.object(mathutils.bvhtree, 'BVHTree') as bvh:
            result = self.measure(req)
            bvh.FromPolygons.assert_not_called()
        self.assertIn('tolerance_below_precision', result['reasons'])
        self.assertEqual(result['sample_counts']['cast'], 0)

    def test_request_and_context_rejected_before_evaluation(self):
        cases = []
        req = self.request(); req['extra'] = 1
        cases.append((req, 'invalid_request'))
        for field, value in (('scene_uid', '0'), ('view_layer', 'Stale'),
                             ('frame', 8), ('subframe', 0.5)):
            req = self.request(); req['context'][field] = value
            cases.append((req, 'context_mismatch'))
        for key in ('subject', 'support'):
            for field, value in (('uid', '0'), ('name', 'Missing')):
                req = self.request(); req[key][field] = value
                cases.append((req, 'target_mismatch'))
        req = self.request(); req['tolerance_bu'] = 1
        cases.append((req, 'invalid_request'))
        req = self.request(); req['tolerance_m'] = -1
        cases.append((req, 'invalid_units'))
        for req, code in cases:
            with self.subTest(code=code, request=req):
                with patch.object(adapter, '_extract', side_effect=AssertionError('no evaluation')) as extract:
                    self.assertEqual(self.measure(req)['error'], code)
                    extract.assert_not_called()

    def test_unsupported_objects_and_shapes(self):
        with patch.object(adapter, '_extract') as extract:
            self.subject.hide_set(True)
            self.assertEqual(self.measure()['error'], 'unsupported_geometry')
            self.subject.hide_set(False)
            self.subject.hide_viewport = True
            self.assertEqual(self.measure()['error'], 'unsupported_geometry')
            self.subject.hide_viewport = False
            self.subject.instance_type = 'VERTS'
            self.assertEqual(self.measure()['error'], 'unsupported_geometry')
            self.subject.instance_type = 'NONE'
            self.subject.shape_key_add(name='Basis')
            self.assertEqual(self.measure()['error'], 'unsupported_geometry')
            self.subject.shape_key_clear()
            req = self.request()
            obj = bpy.data.objects.new('Empty', None)
            bpy.context.collection.objects.link(obj)
            req['subject'] = identity(obj)
            self.assertEqual(self.measure(req)['error'], 'unsupported_geometry')
            extract.assert_not_called()

    def test_excluded_view_layer_target(self):
        collection = bpy.data.collections.new('Excluded')
        bpy.context.scene.collection.children.link(collection)
        collection.objects.link(self.subject)
        for previous in list(self.subject.users_collection):
            if previous != collection:
                previous.objects.unlink(self.subject)
        bpy.context.view_layer.layer_collection.children[collection.name].exclude = True
        self.assertEqual(self.measure()['error'], 'target_mismatch')

    def test_edit_mode_preserved_and_rejected(self):
        bpy.ops.object.mode_set(mode='EDIT')
        try:
            self.assertEqual(self.measure()['error'], 'unsupported_geometry')
            self.assertEqual(bpy.context.mode, 'EDIT_MESH')
        finally:
            bpy.ops.object.mode_set(mode='OBJECT')

    def test_empty_and_overflowing_world_geometry(self):
        with patch.object(adapter, '_support_caster') as caster:
            self.subject.data.clear_geometry()
            self.assertEqual(self.measure()['error'], 'invalid_geometry')
            caster.assert_not_called()
        self.subject = square('Nonfinite')
        self.subject.data.vertices[0].co.x = core.FLOAT32_MAX
        self.subject.scale.x = 2.0
        self.subject.data.update()
        bpy.context.view_layer.update()
        self.assertEqual(self.measure()['error'], 'invalid_geometry')

    def test_base_limit_before_evaluation(self):
        with patch.object(core, 'MAX_VERTICES', 7):
            with patch.object(adapter, '_extract') as extract:
                result = self.measure()
                self.assertEqual(result['state'], 'partial')
                self.assertEqual(result['reasons'], ['geometry_limit'])
                extract.assert_not_called()

    def test_evaluated_limit_before_copy_or_triangulation(self):
        original = adapter._sizes
        calls = []
        def sizes(meshes, check):
            calls.append(None)
            if len(calls) == 2:
                raise core._Stop('geometry_limit', partial=True)
            return original(meshes, check)
        with patch.object(adapter, '_sizes', side_effect=sizes):
            with patch.object(adapter, '_copy_mesh') as copier:
                result = self.measure()
                self.assertEqual(result['reasons'], ['geometry_limit'])
                copier.assert_not_called()
        self.assertEqual(len(calls), 2)
        self.assert_complete(self.measure(), 'within_tolerance')

    def test_modifier_expansion_hits_evaluated_limit_before_copy(self):
        modifier = self.subject.modifiers.new('Array', 'ARRAY')
        modifier.count = 3
        bpy.context.view_layer.update()
        # Base pair has 8 vertices; evaluated pair has 16.
        with patch.object(core, 'MAX_VERTICES', 12):
            with patch.object(adapter, '_copy_mesh') as copier:
                result = self.measure()
                self.assertEqual(result['state'], 'partial')
                self.assertEqual(result['reasons'], ['geometry_limit'])
                copier.assert_not_called()
        modifier.show_viewport = False
        bpy.context.view_layer.update()
        self.assert_complete(self.measure(), 'within_tolerance')

    def test_deadline_before_evaluation(self):
        ticks = iter([0, 2, 2])
        with patch.object(adapter, '_extract') as extract:
            result = self.measure(clock=lambda: next(ticks))
            self.assertEqual(result['state'], 'partial')
            self.assertEqual(result['reasons'], ['deadline'])
            self.assertEqual(result['elapsed_ms'], 2000)
            extract.assert_not_called()

    def test_extraction_consumes_core_budget(self):
        clock = FakeClock()
        original = adapter._extract
        def extract(*args):
            pair = original(*args)
            clock.value = 2.01
            return pair
        with patch.object(adapter, '_extract', side_effect=extract):
            result = self.measure(clock=clock)
            self.assertEqual(result['state'], 'partial')
            self.assertEqual(result['reasons'], ['deadline'])
            self.assertEqual(result['sample_counts']['cast'], 0)
            self.assertEqual(result['elapsed_ms'], math.floor(2.01 * 1000))

    def test_extraction_failure_cleanup_and_repeat(self):
        original = adapter._copy_mesh
        calls = []
        def fail_second(*args):
            calls.append(None)
            if len(calls) == 2:
                raise RuntimeError('SECRET_FAILURE')
            return original(*args)
        with patch.object(adapter, '_copy_mesh', side_effect=fail_second):
            self.assertEqual(self.measure()['error'], 'backend_error')
        self.assertEqual(len(calls), 2)
        for _ in range(3):
            self.assert_complete(self.measure(), 'within_tolerance')

    def test_bvh_failure_and_ray_failure_are_sanitized(self):
        import mathutils.bvhtree
        class BrokenBVH:
            @staticmethod
            def FromPolygons(*args, **kwargs):
                raise RuntimeError('SECRET_FAILURE')
        with patch.object(mathutils.bvhtree, 'BVHTree', BrokenBVH):
            self.assertEqual(self.measure()['error'], 'backend_error')
        with patch.object(adapter, '_support_caster', return_value=lambda *a: (_ for _ in ()).throw(RuntimeError('SECRET_FAILURE'))):
            result = self.measure()
            self.assertEqual(result['error'], 'backend_error')
            self.assertEqual(result['sample_counts']['cast'], 1)
        self.assert_complete(self.measure(), 'within_tolerance')

    def test_bvh_epsilon_zero_and_support_binding(self):
        import mathutils.bvhtree
        actual = mathutils.bvhtree.BVHTree
        square('DecoyAboveSupport', z=0.004, extent=3)
        self.subject.location.z = 0.005
        bpy.context.view_layer.update()
        calls = []
        class SpyBVH:
            @staticmethod
            def FromPolygons(vertices, triangles, **kwargs):
                calls.append((vertices, triangles, kwargs))
                return actual.FromPolygons(vertices, triangles, **kwargs)
        with patch.object(mathutils.bvhtree, 'BVHTree', SpyBVH):
            result = self.measure()
            self.assert_complete(result, 'sampled_gap')
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][2], {'all_triangles': True, 'epsilon': 0.0})
        expected = analytic_patch(identity(self.support), extent=2)
        self.assertEqual(calls[0][0], expected.vertices)
        self.assertEqual(calls[0][1], expected.triangles)
        self.assertAlmostEqual(result['clearance_bu']['min'], 0.005, delta=result['precision_bu'])

    def test_invalid_and_decreasing_clocks(self):
        for clock in (lambda: float('nan'), lambda: True):
            self.assertEqual(self.measure(clock=clock)['error'], 'backend_error')
        ticks = iter([1, 0, 0])
        self.assertEqual(self.measure(clock=lambda: next(ticks))['error'], 'backend_error')

    def test_direct_cleanup_callbacks_on_all_exit_paths(self):
        # Real evaluated meshes, instrumented handles: count clear calls even
        # when to_mesh allocates and then raises, or copying fails.
        modifier = self.subject.modifiers.new('Solidify', 'SOLIDIFY')
        modifier.thickness = 0.02
        modifier.offset = 1
        bpy.context.view_layer.update()
        for failure in (None, 'copy', 'allocation', 'cleanup'):
            with self.subTest(failure=failure):
                cleared = []
                before = snapshot()
                class Handle:
                    def __init__(self, evaluated, label):
                        self.evaluated, self.label = evaluated, label
                        self.matrix_world = evaluated.matrix_world
                        self.modifiers = evaluated.modifiers
                    def to_mesh(self, **kwargs):
                        mesh = self.evaluated.to_mesh(**kwargs)
                        if failure == 'allocation' and self.label == 1:
                            raise RuntimeError('SECRET_FAILURE')
                        return mesh
                    def to_mesh_clear(self):
                        self.evaluated.to_mesh_clear()
                        cleared.append(self.label)
                        if failure == 'cleanup' and self.label == 1:
                            raise RuntimeError('SECRET_FAILURE')
                proxies = []
                for label, obj in enumerate((self.subject, self.support)):
                    def evaluate(graph, obj=obj, label=label):
                        return Handle(obj.evaluated_get(graph), label)
                    proxies.append(SimpleNamespace(evaluated_get=evaluate))
                if failure == 'copy':
                    with patch.object(adapter, '_copy_mesh', side_effect=RuntimeError('SECRET_FAILURE')):
                        with self.assertRaises(RuntimeError):
                            adapter._extract(bpy.context, proxies, (identity(self.subject), identity(self.support)), lambda: None)
                elif failure:
                    with self.assertRaises(RuntimeError):
                        adapter._extract(bpy.context, proxies, (identity(self.subject), identity(self.support)), lambda: None)
                else:
                    adapter._extract(bpy.context, proxies, (identity(self.subject), identity(self.support)), lambda: None)
                self.assertEqual(cleared, [1, 0])
                self.assertEqual(snapshot(), before)
        self.assert_complete(self.measure(), 'within_tolerance')

    def test_linked_and_override_targets_rejected_without_assets(self):
        # Simulate RNA provenance flags without writing/loading any .blend file.
        for field in ('library', 'override_library'):
            class LinkedProxy:
                def __getattr__(_, name):
                    return object() if name == field else getattr(self.subject, name)
            context = SimpleNamespace(view_layer=SimpleNamespace(
                objects=SimpleNamespace(get=lambda name: LinkedProxy())))
            with self.assertRaises(core._Stop) as stopped:
                adapter._target(context, identity(self.subject))
            self.assertEqual(stopped.exception.code, 'unsupported_geometry')

    @contextmanager
    def linked_asset(self):
        # A tiny library written by this test, never an owner/project asset.
        baseline = {kind: {item.as_pointer() for item in getattr(bpy.data, kind)}
                    for kind in ('objects', 'meshes', 'libraries')}
        with tempfile.TemporaryDirectory(prefix='aiball3d-linked-') as directory:
            try:
                path = Path(directory) / 'library.blend'
                geometry = analytic_patch(extent=2)
                source = mesh_object('LibraryFixture', geometry.vertices, geometry.triangles)
                source_mesh = source.data
                object_name, mesh_name = source.name, source_mesh.name
                bpy.data.libraries.write(str(path), {source}, fake_user=True)
                self.assertLess(path.stat().st_size, 1048576)
                bpy.data.objects.remove(source, do_unlink=True)
                bpy.data.meshes.remove(source_mesh)
                with bpy.data.libraries.load(str(path), link=True) as (_, loaded):
                    loaded.objects = [object_name]
                    loaded.meshes = [mesh_name]
                linked, mesh = loaded.objects[0], loaded.meshes[0]
                bpy.context.collection.objects.link(linked)
                self.assertIsNotNone(linked.library)
                self.assertIsNotNone(mesh.library)
                self.assertEqual(linked.data, mesh)
                yield linked, mesh
            finally:
                # Remove only IDs made by this fixture, in dependency order.
                for kind in ('objects', 'meshes', 'libraries'):
                    collection = getattr(bpy.data, kind)
                    for item in list(collection):
                        if item.as_pointer() not in baseline[kind]:
                            collection.remove(item, do_unlink=True)
                    self.assertEqual({item.as_pointer() for item in collection}, baseline[kind])

    def assert_provenance_rejected(self, obj):
        # Test both subject and support slots through the public callable.
        bpy.context.view_layer.update()
        for role in ('subject', 'support'):
            with self.subTest(role=role):
                request = self.request()
                request[role] = identity(obj)
                with patch.object(adapter, '_extract') as extract:
                    result = self.measure(request)
                    self.assertEqual(result['error'], 'unsupported_geometry')
                    self.assertEqual(result['sample_counts']['cast'], 0)
                    extract.assert_not_called()

    def test_actual_linked_object_rejected(self):
        with self.linked_asset() as (linked, _):
            self.assert_provenance_rejected(linked)

    def test_actual_linked_mesh_on_local_object_rejected(self):
        with self.linked_asset() as (_, mesh):
            carrier = bpy.data.objects.new('LocalLinkedMesh', mesh)
            bpy.context.collection.objects.link(carrier)
            self.assertIsNone(carrier.library)
            self.assertIsNone(carrier.override_library)
            self.assertIsNotNone(carrier.data.library)
            self.assert_provenance_rejected(carrier)

    def test_actual_object_override_with_local_mesh_rejected(self):
        with self.linked_asset() as (linked, mesh):
            overridden = linked.override_create(remap_local_usages=False)
            overridden.name = 'OverrideFixture'
            bpy.context.collection.objects.link(overridden)
            overridden.data = mesh.copy()
            self.assertIsNone(overridden.library)
            self.assertIsNotNone(overridden.override_library)
            self.assertIsNone(overridden.data.library)
            self.assertIsNone(overridden.data.override_library)
            self.assert_provenance_rejected(overridden)

    def test_actual_mesh_override_on_local_object_rejected(self):
        with self.linked_asset() as (_, mesh):
            # Blender 5.3 keeps linked data-blocks indirect until used locally.
            carrier = bpy.data.objects.new('LocalOverrideMesh', mesh)
            bpy.context.collection.objects.link(carrier)
            overridden = mesh.override_create(remap_local_usages=False)
            self.assertIsNotNone(overridden)
            self.assertIsNone(overridden.library)
            self.assertIsNotNone(overridden.override_library)
            carrier.data = overridden
            self.assertIsNone(carrier.library)
            self.assertIsNone(carrier.override_library)
            self.assertIsNone(carrier.data.library)
            self.assertIsNotNone(carrier.data.override_library)
            self.assert_provenance_rejected(carrier)

    def test_more_than_32_samples_remain_bounded(self):
        points = [(math.cos(i * math.tau / 40) * 0.5,
                   math.sin(i * math.tau / 40) * 0.5, 0.005) for i in range(40)]
        self.subject = mesh_object('Ring', points, [(0, i, i + 1) for i in range(1, 39)])
        bpy.context.view_layer.update()
        result = self.oracle()
        self.assert_complete(result, 'sampled_gap')
        self.assertEqual(result['sample_counts']['cast'], 32)

    def test_single_twist_extraction_fixture(self):
        # Independent deformation math checks the evaluated extraction seam.
        from tests.spatial_fixtures import box
        mesh = box(top=2)
        self.subject = mesh_object('Twisted', mesh.vertices, mesh.triangles)
        modifier = self.subject.modifiers.new('Twist', 'SIMPLE_DEFORM')
        modifier.deform_method = 'TWIST'
        modifier.deform_axis = 'Z'
        modifier.angle = 0.2
        bpy.context.view_layer.update()
        subject, _ = adapter._extract(bpy.context, (self.subject, self.support),
                                     (identity(self.subject), identity(self.support)), lambda: None)
        theta = float(modifier.angle)
        for original, observed in zip(mesh.vertices, subject.vertices):
            x, y, z = original
            angle = z * theta / 2  # Z extent is 2 BU, origin is zero.
            expected = (x * math.cos(angle) - y * math.sin(angle),
                        x * math.sin(angle) + y * math.cos(angle), z)
            for actual, target in zip(observed, expected):
                self.assertAlmostEqual(actual, target, delta=1e-6)
        self.assertEqual(subject.triangles, mesh.triangles)

    def test_single_bounded_twist_public_path(self):
        from tests.spatial_fixtures import box
        mesh = box(top=2)
        self.subject = mesh_object('Twisted', mesh.vertices, mesh.triangles)
        self.subject.location.z = 0.005
        self.subject.rotation_euler.z = 0.17
        self.subject.scale = (1.2, -0.8, 0.7)
        modifier = self.subject.modifiers.new('Twist', 'SIMPLE_DEFORM')
        modifier.deform_method = 'TWIST'
        modifier.deform_axis = 'Z'
        modifier.angle = 0.2
        for theta in (0.2, -0.4):
            modifier.angle = theta
            bpy.context.view_layer.update()
            points = []
            for x, y, z in mesh.vertices:
                # Independent deformation then unapplied scale, Z rotation,
                # translation. A 2-BU height catches missing normalization.
                angle = z * theta / 2
                u = (x * math.cos(angle) - y * math.sin(angle)) * 1.2
                v = (x * math.sin(angle) + y * math.cos(angle)) * -0.8
                points.append((u * math.cos(0.17) - v * math.sin(0.17),
                               u * math.sin(0.17) + v * math.cos(0.17), z * 0.7 + 0.005))
            expected = core.WorldMesh(identity(self.subject), points, mesh.triangles)
            result = self.oracle((expected, analytic_patch(identity(self.support), extent=2)))
            self.assert_complete(result, 'sampled_gap')
            self.assertAlmostEqual(result['clearance_bu']['min'], 0.005, delta=result['precision_bu'])

    def test_solidify_subject_and_support_clearance(self):
        self.subject.location.z = 0.1
        subject_modifier = self.subject.modifiers.new('Thickness', 'SOLIDIFY')
        subject_modifier.thickness = 0.02
        subject_modifier.offset = -1
        support_modifier = self.support.modifiers.new('RaisedSupport', 'SOLIDIFY')
        support_modifier.thickness = 0.03
        support_modifier.offset = 1
        bpy.context.view_layer.update()
        result = self.measure()
        self.assert_complete(result, 'sampled_gap')
        # Subject bottom .08, support top .03: using either base mesh is wrong.
        self.assertAlmostEqual(result['bounds_bu']['subject']['min'][2], 0.08, delta=1e-6)
        self.assertAlmostEqual(result['bounds_bu']['support']['max'][2], 0.03, delta=1e-6)
        self.assertAlmostEqual(result['clearance_bu']['min'], 0.05, delta=result['precision_bu'])
        subject_modifier.show_viewport = False
        support_modifier.show_viewport = False
        bpy.context.view_layer.update()
        result = self.measure()
        self.assert_complete(result, 'sampled_gap')
        self.assertAlmostEqual(result['clearance_bu']['min'], 0.1, delta=result['precision_bu'])

    def assert_cube_modifier_vertices(self, expected):
        extracted, _ = adapter._extract(bpy.context, (self.subject, self.support),
                                       (identity(self.subject), identity(self.support)), lambda: None)
        actual = [tuple(round(v, 5) for v in point) for point in extracted.vertices]
        expected = [tuple(round(v, 5) for v in point) for point in expected]
        self.assertCountEqual(actual, expected)

    def test_bevel_changes_evaluated_surface(self):
        self.subject = cube('Beveled')
        self.subject.location.z = 1.05
        modifier = self.subject.modifiers.new('Bevel', 'BEVEL')
        modifier.width = 0.2
        modifier.segments = 1
        modifier.limit_method = 'NONE'
        bpy.context.view_layer.update()
        expected = []
        # Each old corner becomes three vertices on the adjacent inset edges.
        for corner in itertools.product((-1, 1), repeat=3):
            for axis in range(3):
                point = [value if i == axis else value * 0.8
                         for i, value in enumerate(corner)]
                point[2] += 1.05
                expected.append(point)
        self.assert_cube_modifier_vertices(expected)
        result = self.measure()
        self.assert_complete(result, 'sampled_gap')
        self.assertAlmostEqual(result['clearance_bu']['min'], 0.05, delta=result['precision_bu'])

    def test_mirror_subject_and_support(self):
        from tests.spatial_fixtures import combine, translate
        # Base support only covers positive X. The subject is on its mirror.
        self.subject.location = (-0.5, 0, 0.05)
        self.subject.scale = (0.2, 0.2, 1)
        self.support.location.x = 0
        self.support.data.clear_geometry()
        self.support.data.from_pydata([(0.25, -1, 0), (0.75, -1, 0),
                                      (0.75, 1, 0), (0.25, 1, 0)], [], [(0, 1, 2, 3)])
        modifier = self.support.modifiers.new('MirrorSupport', 'MIRROR')
        bpy.context.view_layer.update()
        result = self.measure()
        self.assert_complete(result, 'sampled_gap')
        self.assertAlmostEqual(result['clearance_bu']['min'], 0.05, delta=result['precision_bu'])
        self.assertAlmostEqual(result['bounds_bu']['support']['min'][0], -0.75, delta=1e-6)
        modifier.show_viewport = False
        bpy.context.view_layer.update()
        self.assertIn('ray_miss', self.measure()['reasons'])
        # Subject mirror about an external origin, with independent world points.
        modifier.show_viewport = True
        self.subject.scale = (1, 1, 1)
        self.subject.location = (0.6, 0, 0.05)
        origin = bpy.data.objects.new('MirrorOrigin', None)
        bpy.context.collection.objects.link(origin)
        mirror = self.subject.modifiers.new('MirrorSubject', 'MIRROR')
        mirror.mirror_object = origin
        bpy.context.view_layer.update()
        local = analytic_patch(identity(self.subject))
        expected = combine(identity(self.subject), translate(local, x=0.6, z=0.05),
                           core.WorldMesh(identity(self.subject),
                                          [(-x - 0.6, y, z + 0.05) for x, y, z in local.vertices],
                                          [(0, 2, 1), (0, 3, 2)]))
        extracted, _ = adapter._extract(bpy.context, (self.subject, self.support),
                                       (identity(self.subject), identity(self.support)), lambda: None)
        self.assertCountEqual([tuple(round(v, 5) for v in p) for p in extracted.vertices],
                              [tuple(round(v, 5) for v in p) for p in expected.vertices])
        self.assertEqual(len(extracted.triangles), 4)
        self.assertEqual(self.measure()['state'], 'complete')

    def test_subdivision_surface_catmull_clark(self):
        self.subject = cube('Subdivided')
        self.subject.location.z = 1.05
        modifier = self.subject.modifiers.new('Subdivision', 'SUBSURF')
        modifier.subdivision_type = 'CATMULL_CLARK'
        modifier.use_limit_surface = False
        modifier.levels = 1
        modifier.render_levels = 3  # Measurement follows viewport evaluation.
        bpy.context.view_layer.update()
        # Analytic one-step Catmull-Clark cube: 8 corners, 12 edges, 6 faces.
        points = list(itertools.product((-5 / 9, 5 / 9), repeat=3))
        for axis in range(3):
            for a, b in itertools.product((-0.75, 0.75), repeat=2):
                point = [a, b]
                point.insert(axis, 0)
                points.append(point)
            for sign in (-1, 1):
                point = [0, 0, 0]
                point[axis] = sign
                points.append(point)
        self.assert_cube_modifier_vertices([(x, y, z + 1.05) for x, y, z in points])
        result = self.measure()
        self.assert_complete(result, 'unknown')
        self.assertAlmostEqual(result['bounds_bu']['subject']['min'][2], 0.05, delta=1e-6)
        self.assertEqual(result['reasons'], ['insufficient_coverage'])
        self.assertIsNone(result['clearance_bu'])

    def test_modifier_stack_and_parameter_changes(self):
        self.subject.location.z = 0.1
        solidify = self.subject.modifiers.new('Solidify', 'SOLIDIFY')
        solidify.thickness = 0.02
        solidify.offset = -1
        displace = self.subject.modifiers.new('Displace', 'DISPLACE')
        displace.direction = 'Z'
        displace.mid_level = 0
        displace.strength = 0.03
        for thickness in (0.02, 0.03):
            solidify.thickness = thickness
            bpy.context.view_layer.update()
            result = self.measure()
            self.assert_complete(result, 'sampled_gap')
            self.assertAlmostEqual(result['clearance_bu']['min'], 0.13 - thickness,
                                   delta=result['precision_bu'])

    def test_deadline_after_mesh_allocation_cleans_and_stops(self):
        clock = FakeClock()
        original_extract = adapter._extract
        cleared, allocations = [], []
        class Handle:
            def __init__(self, evaluated):
                self.evaluated = evaluated
                self.matrix_world = evaluated.matrix_world
                self.modifiers = evaluated.modifiers
            def to_mesh(self, **kwargs):
                mesh = self.evaluated.to_mesh(**kwargs)
                allocations.append(None)
                clock.value = 2.0
                return mesh
            def to_mesh_clear(self):
                self.evaluated.to_mesh_clear()
                cleared.append(None)
        def extract(context, objects, identities, check):
            proxies = [SimpleNamespace(evaluated_get=lambda graph, o=o: Handle(o.evaluated_get(graph)))
                       for o in objects]
            return original_extract(context, proxies, identities, check)
        with patch.object(adapter, '_extract', side_effect=extract):
            result = self.measure(clock=clock)
        self.assertEqual(result['state'], 'partial')
        self.assertEqual(result['reasons'], ['deadline'])
        self.assertEqual(len(allocations), 1)
        self.assertEqual(len(cleared), 1)
        self.assertEqual(result['sample_counts']['cast'], 0)

    def test_deadline_during_bvh_stops_before_ray(self):
        import mathutils.bvhtree
        actual = mathutils.bvhtree.BVHTree
        clock = FakeClock()
        rays = []
        class ExpiringBVH:
            @staticmethod
            def FromPolygons(*args, **kwargs):
                tree = actual.FromPolygons(*args, **kwargs)
                clock.value = 2.0
                def ray(*args):
                    rays.append(None)
                    return tree.ray_cast(*args)
                return SimpleNamespace(ray_cast=ray)
        with patch.object(mathutils.bvhtree, 'BVHTree', ExpiringBVH):
            result = self.measure(clock=clock)
        self.assertEqual(result['state'], 'partial')
        self.assertEqual(result['reasons'], ['deadline'])
        self.assertEqual(rays, [])
        self.assertEqual(result['sample_counts']['cast'], 1)  # attempted caster call

    def test_selection_active_and_visibility_of_unrelated_objects(self):
        other = square('Other', z=100)
        other.select_set(True)
        other.hide_render = True
        self.subject.select_set(False)
        bpy.context.view_layer.objects.active = other
        bpy.context.view_layer.update()
        self.assert_complete(self.measure(), 'within_tolerance')


if __name__ == '__main__':
    print('BLENDER_RUNTIME', bpy.app.version_string, 'PYTHON', sys.version.split()[0], flush=True)
    def resources():
        if sys.platform.startswith('linux'):
            import resource
            peak = next(line for line in Path('/proc/self/status').read_text().splitlines()
                        if line.startswith('VmPeak:'))
            print('BLENDER_RESOURCE', 'RLIMIT_AS', resource.getrlimit(resource.RLIMIT_AS),
                  peak, flush=True)
    resources()
    if '--smoke' in sys.argv:
        suite = unittest.TestSuite(BlenderAdapterTests(name) for name in
                                 ('test_interior_contact', 'test_five_mm_gap'))
    else:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(BlenderAdapterTests)
    outcome = unittest.TextTestRunner(verbosity=2).run(suite)
    resources()
    if not outcome.wasSuccessful():
        raise SystemExit(1)
