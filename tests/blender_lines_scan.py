# SPDX-License-Identifier: GPL-3.0-or-later
"""T8 analytic fixtures, state/handler preservation and small-mesh timings.

Official bpy 5.2 LTS / 5.3 / Python 3.13; disposable cloud scene, never a live session.
"""
from contextlib import ExitStack
from pathlib import Path
import json
import math
import statistics
import sys
import time
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy
from aiball3d import lines_scan as tool, lines_core as core
from tests.test_lines_scan import hull, table, tabletop
from tests.blender_spatial_adapter import mesh_object
from tests.blender_mesh_audit import full_state


def handlers():
    return tuple((name, tuple(getattr(bpy.app.handlers, name))) for name in dir(bpy.app.handlers)
                 if isinstance(getattr(bpy.app.handlers, name), list))


class BlenderLinesTests(unittest.TestCase):
    def setUp(self):
        if bpy.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        for mesh in list(bpy.data.meshes):
            if not mesh.users:
                bpy.data.meshes.remove(mesh)
        self.obj = mesh_object('Hull', *hull())
        self.obj.select_set(True)
        bpy.context.view_layer.objects.active = self.obj
        bpy.context.scene.unit_settings.system = 'METRIC'
        bpy.context.scene.unit_settings.scale_length = .01
        bpy.context.view_layer.update()

    def scan(self, obj=None, stations=None, **kwargs):
        obj = self.obj if obj is None else obj
        before, before_handlers = full_state(), handlers()
        registered, cleared = [], []
        class Cleanup(ExitStack):
            def callback(self, func, *args, **kwargs):
                registered.append(func)
                def invoke():
                    func(*args, **kwargs)
                    cleared.append(func)
                return super().callback(invoke)
        opts = dict(axis='X', width_axis='Y', space='LOCAL', evaluated=False)
        opts.update(kwargs)
        with patch.object(tool, 'ExitStack', Cleanup):
            text = tool.lines_scan(obj, table(-1,0,1) if stations is None else stations, **opts)
        # The adapter registers cleanup immediately before its sole to_mesh
        # call. Zero registrations proves it rejected before conversion.
        self.conversions = registered
        self.assertEqual(registered, cleared)
        self.assertEqual(full_state(), before, 'scanner changed Blender state')
        self.assertEqual(handlers(), before_handlers, 'scanner changed handlers')
        self.assertLessEqual(len(text.encode()), 3072)
        self.encoded = text
        return json.loads(text)

    def test_analytic_and_controlled_deviations(self):
        r = self.scan()
        self.assertTrue(r['summary']['observation_complete'], r)
        for row in r['data']['stations']:
            self.assertEqual(row['actual_half_width'], 1+row['position']/4)
        for factor, delta in ((1.25,.25),(.75,-.25)):
            obj = mesh_object('Width', [(x,y*factor,z) for x,y,z in hull()[0]], hull()[1])
            r = self.scan(obj, table(0))
            self.assertEqual(r['data']['stations'][0]['deviation'], delta)
            self.assertEqual(r['data']['stations'][0]['verdict'], 'out_of_tolerance')

    def test_rotated_translated_world_and_local(self):
        self.obj.location = (9,5,2)
        self.obj.rotation_euler.z = math.pi/2
        self.obj.scale = (2,3,4)
        # Pending transforms deliberately not refreshed.
        local = self.scan()
        self.assertEqual(local['summary']['status'], 'within_tolerance')
        world = self.scan(stations=[dict(position=5,target_half_width=3)],
                          axis='Y',width_axis='X',space='WORLD',tolerance=1e-5)
        row = world['data']['stations'][0]
        self.assertAlmostEqual(row['actual_half_width'],3,places=5)
        self.assertEqual(row['verdict'],'within_tolerance',world)
        self.assertAlmostEqual(row['width_min'],6,places=5)
        self.assertAlmostEqual(row['width_max'],12,places=5)

    def test_tabletop_base_interior_boundary_and_wrong_frame(self):
        obj = mesh_object('SyntheticTabletop', *tabletop())
        bpy.context.view_layer.update()
        for evaluated, refresh in ((False, False), (True, False), (True, True)):
            with self.subTest(evaluated=evaluated, refresh=refresh):
                positions = (-2, -.25, 0, .25, 2, 5.5)
                r = self.scan(obj, [dict(position=p, target_half_width=1) for p in positions],
                              evaluated=evaluated, refresh=refresh)
                rows = r['data']['stations']
                for row in rows[1:4]:
                    self.assertEqual(row['actual_half_width'], 1)
                    self.assertEqual(row['deviation'], 0)
                    self.assertEqual(row['verdict'], 'unknown' if evaluated and not refresh
                                     else 'within_tolerance')
                for row in (rows[0], rows[4]):
                    self.assertIn(row['reason'], ('coplanar_intersection', 'degenerate_intersection'))
                    self.assertEqual(row['verdict'], 'unknown')
                    self.assertIsNone(row['actual_half_width'])
                self.assertEqual(rows[5]['reason'], 'outside_bounds')
                self.assertEqual([row['position'] for row in rows], list(positions))
                self.assertEqual(r['data']['object']['uid'], str(obj.session_uid))
                self.assertTrue(r['summary']['scan_complete'])
                self.assertFalse(r['summary']['observation_complete'])
                self.assertFalse(r['truncated']['complete'])
                self.assertEqual(r['summary']['stations_measured'], 3)

    def test_tabletop_bevel_planarity_and_explicit_triangulation(self):
        stations = [dict(position=.25, target_half_width=1)]
        for segments in (1, 2, 3):
            with self.subTest(segments=segments):
                obj = mesh_object('SyntheticBeveledTabletop', *tabletop())
                bevel = obj.modifiers.new('Fixture bevel', 'BEVEL')
                bevel.width, bevel.segments = .0625, segments
                bpy.context.view_layer.update()
                owner = obj.evaluated_get(bpy.context.view_layer.depsgraph)
                self.assertTrue(all(p.loop_total in (3, 4) for p in owner.data.polygons))
                base = self.scan(obj, stations)
                self.assertEqual(base['summary']['status'], 'within_tolerance')
                for refresh in (False, True):
                    r = self.scan(obj, stations, evaluated=True, refresh=refresh)
                    row = r['data']['stations'][0]
                    if segments == 1:
                        self.assertEqual(row['actual_half_width'], 1)
                        self.assertEqual(row['verdict'], 'within_tolerance' if refresh else 'unknown')
                        self.assertEqual(row['reason'], None if refresh else 'evaluation_freshness_unknown')
                    else:
                        self.assertEqual(row['reason'], 'nonplanar_face')
                        self.assertIsNone(row['actual_half_width'])
                        self.assertEqual(row['verdict'], 'unknown')
                        self.assertFalse(r['summary']['scan_complete'])
                        self.assertIn('away from', r['truncated']['narrow_by'])
                # Explicit fixture setup only: the scanner never triangulates.
                obj.modifiers.new('Fixture triangulation', 'TRIANGULATE')
                bpy.context.view_layer.update()
                for refresh in (False, True):
                    r = self.scan(obj, stations, evaluated=True, refresh=refresh)
                    row = r['data']['stations'][0]
                    self.assertEqual(row['actual_half_width'], 1)
                    self.assertEqual(row['deviation'], 0)
                    self.assertEqual(row['reason'], None if refresh else 'evaluation_freshness_unknown')
                    self.assertEqual(row['verdict'], 'within_tolerance' if refresh else 'unknown')
                    self.assertEqual(r['summary']['observation_complete'], refresh)
                    self.assertEqual(r['truncated']['complete'], refresh)

    def test_tabletop_bevel_ngons_remain_unsupported(self):
        obj = mesh_object('SyntheticVertexBevel', *tabletop())
        bevel = obj.modifiers.new('Fixture vertex bevel', 'BEVEL')
        bevel.affect = 'VERTICES'
        bevel.width, bevel.segments = .0625, 1
        bpy.context.view_layer.update()
        owner = obj.evaluated_get(bpy.context.view_layer.depsgraph)
        self.assertTrue(any(p.loop_total > 4 for p in owner.data.polygons))
        stations = [dict(position=.25, target_half_width=1)]
        for refresh in (False, True):
            r = self.scan(obj, stations, evaluated=True, refresh=refresh)
            row = r['data']['stations'][0]
            self.assertEqual(row['reason'], 'unsupported_faces')
            self.assertEqual(row['verdict'], 'unknown')
            self.assertIsNone(row['actual_half_width'])
            self.assertFalse(r['summary']['scan_complete'])
            self.assertIn('n-gons', r['truncated']['narrow_by'])
        obj.modifiers.new('Fixture triangulation', 'TRIANGULATE')
        bpy.context.view_layer.update()
        r = self.scan(obj, stations, evaluated=True, refresh=True)
        self.assertEqual(r['data']['stations'][0]['actual_half_width'], 1)
        self.assertEqual(r['summary']['status'], 'within_tolerance')

    def test_tabletop_bevel_edge_stations_remain_unknown(self):
        obj = mesh_object('SyntheticBevelEdgeCuts', *tabletop())
        bevel = obj.modifiers.new('Fixture bevel', 'BEVEL')
        bevel.width, bevel.segments = .0625, 2
        obj.modifiers.new('Fixture triangulation', 'TRIANGULATE')
        bpy.context.view_layer.update()
        positions = (.25, 1.9375, 2)
        r = self.scan(obj, [dict(position=p, target_half_width=1) for p in positions],
                      evaluated=True, refresh=True)
        rows = r['data']['stations']
        self.assertEqual(rows[0]['verdict'], 'within_tolerance')
        for row in rows[1:]:
            self.assertEqual(row['reason'], 'degenerate_intersection')
            self.assertEqual(row['verdict'], 'unknown')
            self.assertIsNone(row['actual_half_width'])
        self.assertEqual([row['position'] for row in rows], list(positions))
        self.assertEqual(r['summary']['stations_measured'], 1)
        self.assertTrue(r['summary']['scan_complete'])
        self.assertFalse(r['summary']['observation_complete'])
        self.assertIn('Vertex/edge', r['truncated']['narrow_by'])

    def test_tabletop_transformed_local_and_world(self):
        obj = mesh_object('SyntheticTransformedTabletop', *tabletop())
        obj.location = (9, 5, 2)
        obj.rotation_euler.z = math.pi/2
        obj.scale = (2, 3, 4)
        bpy.context.view_layer.update()
        for evaluated, refresh in ((False, False), (True, False), (True, True)):
            with self.subTest(evaluated=evaluated, refresh=refresh):
                local = self.scan(obj, [dict(position=.25, target_half_width=1)],
                                  evaluated=evaluated, refresh=refresh)
                world = self.scan(obj, [dict(position=5.5, target_half_width=3)],
                                  axis='Y', width_axis='X', space='WORLD', tolerance=1e-5,
                                  evaluated=evaluated, refresh=refresh)
                self.assertEqual(local['data']['stations'][0]['actual_half_width'], 1)
                row = world['data']['stations'][0]
                self.assertAlmostEqual(row['actual_half_width'], 3, places=12)
                self.assertAlmostEqual(row['width_min'], 6, places=6)
                self.assertAlmostEqual(row['width_max'], 12, places=6)
                self.assertEqual(row['verdict'], 'unknown' if evaluated and not refresh
                                 else 'within_tolerance')
        wrong = self.scan(obj, [dict(position=5.5, target_half_width=1)])
        self.assertEqual(wrong['data']['stations'][0]['reason'], 'outside_bounds')
        self.assertIn('LOCAL/WORLD', wrong['truncated']['narrow_by'])

    def test_tabletop_pending_scale_cache_and_refresh(self):
        obj = mesh_object('SyntheticPendingTabletop', *tabletop())
        obj.scale.y = 3
        bpy.context.view_layer.update()
        obj.scale.y = 4
        stations = [dict(position=.25, target_half_width=4)]
        cached = self.scan(obj, stations, space='WORLD', evaluated=True)
        row = cached['data']['stations'][0]
        self.assertEqual((row['actual_half_width'], row['deviation'], row['verdict']),
                         (3, -1, 'unknown'))
        self.assertEqual(row['reason'], 'evaluation_freshness_unknown')
        self.assertIn('handlers may run', cached['truncated']['narrow_by'])
        fresh = json.loads(tool.lines_scan(obj, stations, axis='X', width_axis='Y',
                                          space='WORLD', evaluated=True, refresh=True))
        row = fresh['data']['stations'][0]
        self.assertEqual((row['actual_half_width'], row['deviation'], row['verdict']),
                         (4, 0, 'within_tolerance'))
        self.assertTrue(fresh['summary']['observation_complete'])
        self.assertTrue(fresh['truncated']['complete'])

    def test_parent_inverse_and_delta_channels(self):
        parent = bpy.data.objects.new('Parent',None)
        bpy.context.collection.objects.link(parent)
        parent.location.x=10
        self.obj.parent=parent
        self.obj.matrix_parent_inverse.translation.x=-3
        self.obj.delta_location.x=2
        self.obj.delta_scale.y=2
        r=self.scan(stations=[dict(position=9,target_half_width=2)],space='WORLD')
        self.assertEqual(r['summary']['status'],'within_tolerance',r)

    def test_unsupported_graph_dependent_base_transforms(self):
        self.obj.constraints.new('COPY_LOCATION')
        r=self.scan(space='WORLD')
        self.assertIn('base_transform_unavailable',r['truncated']['reasons'])
        self.assertEqual(self.scan()['summary']['status'],'within_tolerance')

    def test_cached_evaluation_and_modifier(self):
        modifier=self.obj.modifiers.new('Width','MIRROR')
        modifier.use_axis[0]=False
        modifier.use_axis[1]=True
        modifier.use_clip=False
        # Overlapping mirror shells should not be measured as a single section.
        bpy.context.view_layer.update()
        r=self.scan(evaluated=True)
        self.assertEqual(r['data']['geometry'],'evaluated_cached')
        self.assertFalse(r['summary']['observation_complete'])
        self.assertTrue(all(row['verdict']=='unknown' for row in r['data']['stations']))
        self.obj.modifiers.remove(modifier)
        bpy.context.view_layer.update()
        r=self.scan(evaluated=True)
        self.assertTrue(r['summary']['scan_complete'],r)
        self.assertEqual(r['data']['stations'][1]['actual_half_width'],1)
        self.assertEqual(r['data']['stations'][1]['reason'],'evaluation_freshness_unknown')
        self.assertEqual(r['data']['stations'][1]['verdict'],'unknown')

    def test_refresh_pending_modifier_transform_and_verdicts(self):
        modifier = self.obj.modifiers.new('Width', 'SIMPLE_DEFORM')
        modifier.deform_method = 'TAPER'
        modifier.deform_axis = 'X'
        modifier.factor = 0
        bpy.context.view_layer.update()
        modifier.factor = .5
        self.obj.scale.y = 2
        cached = self.scan(evaluated=True, stations=table(1), space='WORLD')
        self.assertEqual(cached['data']['stations'][0]['actual_half_width'], 1.25)
        self.assertEqual(cached['data']['stations'][0]['verdict'], 'unknown')
        fresh = json.loads(tool.lines_scan(self.obj, table(1), axis='X', width_axis='Y',
                                          space='WORLD', evaluated=True, refresh=True))
        row = fresh['data']['stations'][0]
        self.assertGreater(abs(row['actual_half_width'] - 1.25), .1)
        self.assertEqual(row['verdict'], 'out_of_tolerance', fresh)
        self.assertTrue(fresh['summary']['observation_complete'], fresh)
        self.assertEqual(fresh['data']['geometry'], 'evaluated_refreshed')
        # On a settled graph the refreshed path preserves persistent state.
        r = self.scan(evaluated=True, refresh=True, stations=[
            dict(position=1, target_half_width=row['actual_half_width'])], space='WORLD')
        self.assertEqual(r['summary']['status'], 'within_tolerance', r)
        self.assertTrue(r['truncated']['complete'])
        base = self.scan(stations=table(1))
        self.assertEqual(base['summary']['status'], 'within_tolerance')

    def test_refresh_subdivision_bevel_and_limits(self):
        from tests.blender_spatial_adapter import cube
        obj = cube('Modifiers')
        sub = obj.modifiers.new('Subdivision', 'SUBSURF')
        sub.subdivision_type = 'SIMPLE'
        sub.levels = 1
        # Off-grid station avoids the core's intentionally unsupported vertex cuts.
        stations = [dict(position=.25, target_half_width=1)]
        bpy.context.view_layer.update()
        cached = self.scan(obj, stations, evaluated=True)
        self.assertIn('evaluated_size_unavailable', cached['truncated']['reasons'])
        r = self.scan(obj, stations, evaluated=True, refresh=True)
        self.assertEqual(r['summary']['status'], 'within_tolerance', r)
        r = self.scan(obj, stations, evaluated=True, refresh=True, max_elements=38)
        self.assertIn('element_limit', r['truncated']['reasons'])
        self.assertEqual(self.conversions, [])
        obj.modifiers.remove(sub)
        bevel = obj.modifiers.new('Bevel', 'BEVEL')
        bevel.width, bevel.segments = .1, 2
        obj.modifiers.new('Supported triangles', 'TRIANGULATE')
        bpy.context.view_layer.update()
        r = self.scan(obj, stations, evaluated=True, refresh=True)
        self.assertEqual(r['summary']['status'], 'within_tolerance', r)

    def test_refresh_handlers_and_error_cleanup(self):
        calls = []
        def handler(scene, graph): calls.append(graph)
        bpy.app.handlers.depsgraph_update_post.append(handler)
        try:
            for failure in (None, RuntimeError('SECRET'), core.Stop('deadline')):
                self.obj.location.x += 1
                count = len(calls)
                with patch.object(tool, '_copy', side_effect=failure, wraps=tool._copy):
                    r = json.loads(tool.lines_scan(self.obj, table(0), axis='X', width_axis='Y',
                                                  space='LOCAL', evaluated=True, refresh=True))
                self.assertGreater(len(calls), count)
                self.assertIn(handler, bpy.app.handlers.depsgraph_update_post)
                self.assertNotIn('SECRET', json.dumps(r))
                self.assertEqual(r['summary']['scan_complete'], failure is None)
        finally:
            bpy.app.handlers.depsgraph_update_post.remove(handler)
        for failure in (RuntimeError('SECRET'), core.Stop('deadline')):
            with patch.object(tool, '_copy', side_effect=failure):
                r = self.scan(evaluated=True, refresh=True)
            self.assertEqual(len(self.conversions), 1)
            self.assertFalse(r['summary']['observation_complete'])
        self.obj.hide_viewport = True
        r = self.scan(evaluated=True, refresh=True)
        self.assertIn('evaluated_geometry_unavailable', r['truncated']['reasons'])

    def test_oversized_array_rejected_before_temporary_conversion(self):
        modifier = self.obj.modifiers.new('Large cached array', 'ARRAY')
        modifier.count = 1200
        bpy.context.view_layer.update()
        owner = self.obj.evaluated_get(bpy.context.view_layer.depsgraph)
        cached = owner.data
        size = len(cached.vertices)+len(cached.polygons)+len(cached.loops)
        self.assertEqual(size, 45600)
        self.assertEqual(len(self.obj.data.vertices)+len(self.obj.data.polygons)
                         +len(self.obj.data.loops), 38)
        r = self.scan(evaluated=True)
        self.assertEqual(self.conversions, [], 'oversized result reached to_mesh')
        self.assertIn('element_limit', r['truncated']['reasons'])
        self.assertFalse(r['summary']['scan_complete'])
        self.assertTrue(all(row['actual_half_width'] is None and row['verdict']=='unknown'
                            for row in r['data']['stations']))
        print('T8 PRECONVERSION base=38 evaluated=45600 limit=40000 to_mesh_calls=0', flush=True)

    def test_small_evaluated_mesh_converts_at_exact_bound(self):
        r = self.scan(evaluated=True, max_elements=38)
        self.assertEqual(len(self.conversions), 1)
        self.assertTrue(r['summary']['scan_complete'], r)
        self.assertEqual(r['data']['stations'][1]['actual_half_width'], 1)
        self.assertEqual(r['data']['stations'][1]['reason'], 'evaluation_freshness_unknown')

    def test_cached_subdivision_size_unavailable_before_conversion(self):
        modifier = self.obj.modifiers.new('Possibly deferred', 'SUBSURF')
        modifier.levels = 1
        bpy.context.view_layer.update()
        # The current stack no longer has subdivision, but the cached stack
        # still does. Do not trust current settings as a cached-geometry bound.
        self.obj.modifiers.remove(modifier)
        r = self.scan(evaluated=True)
        self.assertEqual(self.conversions, [])
        self.assertIn('evaluated_size_unavailable', r['truncated']['reasons'])
        self.assertTrue(all(row['actual_half_width'] is None for row in r['data']['stations']))

    def test_cleanup_on_evaluated_copy_failure(self):
        for failure in (RuntimeError('SECRET'), core.Stop('deadline')):
            with patch.object(tool, '_copy', side_effect=failure):
                r = self.scan(evaluated=True)
            self.assertEqual(len(self.conversions), 1)
            self.assertFalse(r['summary']['scan_complete'])
            self.assertNotIn('SECRET', self.encoded)

    def test_cached_scaled_geometry_not_base_fallback(self):
        # Simple Deform changes stored-independent evaluated width.
        modifier=self.obj.modifiers.new('Scale','SIMPLE_DEFORM')
        modifier.deform_method='TAPER'
        modifier.deform_axis='X'
        modifier.factor=.5
        bpy.context.view_layer.update()
        r=self.scan(evaluated=True,stations=table(1))
        self.assertFalse(r['summary']['observation_complete'])
        row=r['data']['stations'][0]
        self.assertIsNotNone(row['actual_half_width'],r)
        self.assertGreater(abs(row['actual_half_width']-1.25),.01)

    def test_disabled_and_uncached_evaluation(self):
        self.obj.hide_viewport=True
        r=self.scan(evaluated=True)
        self.assertIn('evaluated_geometry_unavailable',r['truncated']['reasons'])
        self.obj.hide_viewport=False
        obj=mesh_object('Uncached',*hull())  # no graph update
        r=self.scan(obj,evaluated=True)
        self.assertEqual(self.conversions, [])
        self.assertIn('evaluated_geometry_unavailable',r['truncated']['reasons'])
        self.assertTrue(all(row['actual_half_width'] is None for row in r['data']['stations']))

    def test_unsupported_evaluated_ngons(self):
        # A closed pentagonal prism requires unsupported ngon caps.
        ring = [(math.cos(i*2*math.pi/5), math.sin(i*2*math.pi/5)) for i in range(5)]
        vertices = [(x,y,z) for x in (-1,1) for y,z in ring]
        faces = [tuple(reversed(range(5))), tuple(range(5,10))]
        faces += [(i,(i+1)%5,(i+1)%5+5,i+5) for i in range(5)]
        obj = mesh_object('Ngons',vertices,faces)
        bpy.context.view_layer.update()
        r = self.scan(obj,evaluated=True)
        self.assertIn('unsupported_faces',r['truncated']['reasons'])
        self.assertTrue(all(row['verdict']=='unknown' for row in r['data']['stations']))

    def test_handlers_not_called_success_and_failure(self):
        calls=[]
        def handler(*args): calls.append(1)
        for name in ('depsgraph_update_pre','depsgraph_update_post'):
            getattr(bpy.app.handlers,name).append(handler)
        try:
            self.obj.location.x=17
            self.scan()
            self.scan(evaluated=True)
            self.scan(evaluated=True,max_elements=0)
            self.scan(evaluated=True,budget_s=0)
            self.assertEqual(calls,[])
        finally:
            for name in ('depsgraph_update_pre','depsgraph_update_post'):
                getattr(bpy.app.handlers,name).remove(handler)

    def test_preconversion_rejections_do_not_refresh_or_call_handlers(self):
        modifier = self.obj.modifiers.new('Cached large array', 'ARRAY')
        modifier.count = 1200
        bpy.context.view_layer.update()
        calls = []
        def handler(*args): calls.append(1)
        for name in ('depsgraph_update_pre', 'depsgraph_update_post'):
            getattr(bpy.app.handlers, name).append(handler)
        try:
            # A refresh would change this oversized cached result to a small
            # one and invoke handlers; the scanner must do neither.
            modifier.count = 2
            self.obj.location.x = 17
            r = self.scan(evaluated=True)
            self.assertIn('element_limit', r['truncated']['reasons'])
            self.assertEqual(self.conversions, [])
            self.assertEqual(calls, [])
        finally:
            for name in ('depsgraph_update_pre', 'depsgraph_update_post'):
                getattr(bpy.app.handlers, name).remove(handler)

    def test_open_geometry(self):
        v,f=hull()
        obj=mesh_object('Open',v,f[:-1])
        r=self.scan(obj)
        self.assertIn('open_or_nonmanifold_geometry',r['truncated']['reasons'])

    def test_multiple_missing_and_outside_sections(self):
        v,f=hull()
        for offset, position, reason in ((5,0,'multiple_contours'),(0,8,'outside_bounds')):
            obj=mesh_object('Two',v+[(x,y+offset,z) for x,y,z in v],f+[tuple(i+8 for i in p) for p in f])
            self.assertEqual(self.scan(obj,table(position))['data']['stations'][0]['reason'],reason)
        obj=mesh_object('Gap',[(x-5,y,z) for x,y,z in v]+[(x+5,y,z) for x,y,z in v],f+[tuple(i+8 for i in p) for p in f])
        self.assertEqual(self.scan(obj,table(0))['data']['stations'][0]['reason'],'missing_section')

    def test_tolerance_boundaries(self):
        for tolerance, verdict in ((.125,'within_tolerance'),(math.nextafter(.125,0),'out_of_tolerance')):
            r=self.scan(stations=[dict(position=0,target_half_width=.875)],tolerance=tolerance)
            self.assertEqual(r['data']['stations'][0]['verdict'],verdict)

    def test_coplanar_degenerate_and_nonfinite(self):
        self.assertEqual(self.scan(stations=table(-2))['data']['stations'][0]['verdict'],'unknown')
        self.obj.data.vertices[0].co.x=float('nan')
        # NaN snapshots compare unequal: use explicit bytes of coordinates.
        before=tuple(v.co.x.hex() for v in self.obj.data.vertices)
        text=tool.lines_scan(self.obj,table(0),axis='X',width_axis='Y',space='LOCAL',evaluated=False)
        self.assertEqual(json.loads(text)['error']['type'],'invalid_geometry')
        self.assertEqual(tuple(v.co.x.hex() for v in self.obj.data.vertices),before)

    def test_limits_deadline_and_byte_omissions(self):
        self.assertIn('deadline',self.scan(budget_s=0)['truncated']['reasons'])
        self.assertIn('element_limit',self.scan(max_elements=37)['truncated']['reasons'])
        self.assertTrue(self.scan(max_elements=38)['summary']['observation_complete'])
        self.obj.name='\x01'*60+'雪'*20
        r=self.scan(stations=table(*[i/20 for i in range(16)]))
        self.assertIn('bytes',r['truncated']['reasons'])
        self.assertEqual(r['summary']['stations_scanned'],16)
        self.assertLess(r['truncated']['shown'],16)

    def test_unsupported_mesh_types(self):
        self.obj.shape_key_add(name='Basis')
        self.assertIn('unsupported_geometry',self.scan()['truncated']['reasons'])
        other=bpy.data.objects.new('Empty',None)
        bpy.context.collection.objects.link(other)
        self.assertIn('unsupported_geometry',self.scan(other)['truncated']['reasons'])

    def test_invalid_inputs_and_object_membership(self):
        for opts in ({'evaluated':1},{'axis':'x'},{'tolerance':math.inf},{'space':'bad'}):
            self.assertEqual(self.scan(**opts)['error']['type'],'invalid_input')
        unlinked=bpy.data.objects.new('NotInScene',self.obj.data)
        self.assertEqual(self.scan(unlinked)['error']['type'],'invalid_object')

    def test_repeated_calls_are_identical_and_preserve_state(self):
        self.scan()
        first=self.encoded
        for _ in range(5):
            self.scan()
            self.assertEqual(self.encoded,first)
        self.scan(evaluated=True)
        first=self.encoded
        for _ in range(5):
            self.scan(evaluated=True)
            self.assertEqual(self.encoded,first)

    def test_performance_representative_small_meshes(self):
        for rings in (2,26,126):
            obj=mesh_object('Timing',*hull(rings))
            stations=table(-.731,.123,.821)
            before=full_state(),handlers()
            times=[]
            for _ in range(15):
                start=time.perf_counter()
                text=tool.lines_scan(obj,stations,axis='X',width_axis='Y',space='LOCAL',evaluated=False)
                times.append((time.perf_counter()-start)*1000)
                r=json.loads(text)
                self.assertTrue(r['summary']['observation_complete'],r)
                error=max(abs(row['deviation']) for row in r['data']['stations'])
                self.assertLess(error,2e-7)
            self.assertEqual((full_state(),handlers()),before)
            print('T8 PERF',len(obj.data.vertices),'vertices',len(obj.data.polygons),'faces',
                  'median_ms',round(statistics.median(times),3),'max_ms',round(max(times),3),
                  'max_abs_error',error,'bytes',len(text.encode()),flush=True)

    def test_synthetic_loft_concave_sections_in_blender(self):
        from tests.test_lines_scan import synthetic_section_loft

        verts, faces, xs, widths = synthetic_section_loft()
        boat = mesh_object('BoatHull', verts, faces)
        stations = []
        for pos in (1.0, 2.0, 3.0, 4.0):
            for idx in range(len(xs) - 1):
                if xs[idx] <= pos <= xs[idx + 1]:
                    t = (pos - xs[idx]) / (xs[idx + 1] - xs[idx])
                    hw = 0.5 * (widths[idx] + t * (widths[idx + 1] - widths[idx]))
                    stations.append({'position': pos, 'target_half_width': hw})
                    break
        r = self.scan(boat, stations, space='WORLD', tolerance=0.02)
        self.assertEqual(r['summary']['status'], 'within_tolerance', r)
        for row in r['data']['stations']:
            self.assertEqual(row['verdict'], 'within_tolerance')
            self.assertAlmostEqual(row['deviation'], 0.0, places=6)
            self.assertEqual(row['diagnostic']['category'], 'valid_concave_section')
            self.assertTrue(row['diagnostic']['triangulated_cut'])

        strict = self.scan(boat, stations, space='WORLD', tolerance=0.02, allow_concave=False)
        self.assertEqual(strict['summary']['status'], 'partial')
        self.assertEqual(strict['data']['stations'][0]['reason'], 'nonconvex_or_ambiguous_section')

    def test_multi_contour_and_multi_component_in_blender(self):
        v, f = hull()
        obj = mesh_object(
            'TwoComponents',
            [(x, y - 2.0, z) for x, y, z in v] + [(x, y + 2.0, z) for x, y, z in v],
            f + [tuple(i + 8 for i in p) for p in f],
        )
        r_single = self.scan(obj, [{'position': 0.0, 'target_half_width': 3.0}])
        self.assertEqual(r_single['data']['stations'][0]['reason'], 'multiple_contours')
        self.assertEqual(r_single['data']['stations'][0]['diagnostic']['components_cut'], 2)

        r_blocked = self.scan(obj, [{'position': 0.0, 'target_half_width': 3.0}], contour_mode='full_span')
        self.assertEqual(r_blocked['data']['stations'][0]['reason'], 'multiple_contours')
        self.assertEqual(r_blocked['data']['stations'][0]['diagnostic']['kind'], 'multiple_disconnected_components')

        r_full = self.scan(
            obj, [{'position': 0.0, 'target_half_width': 3.0}],
            contour_mode='full_span', allow_multi_component=True,
        )
        self.assertEqual(r_full['data']['stations'][0]['verdict'], 'within_tolerance')
        self.assertEqual(r_full['data']['stations'][0]['actual_half_width'], 3.0)

        for idx, span in ((0, (-3.0, -1.0)), (1, (1.0, 3.0))):
            r_cs = self.scan(
                obj, [{'position': 0.0, 'target_half_width': 1.0}],
                contour_mode='contour_span', contour_index=idx,
            )
            row = r_cs['data']['stations'][0]
            self.assertEqual(row['verdict'], 'within_tolerance')
            self.assertEqual((row['width_min'], row['width_max'], row['actual_half_width']),
                             (span[0], span[1], 1.0))

    def test_lines_scan_reference_cached_refreshed_and_units(self):
        from tests.test_lines_scan import synthetic_section_loft
        from aiball3d.reference_measurement import build_spec

        def obs(oid, target, value, *, view='plan'):
            return {
                'id': oid, 'target': target, 'value': value, 'unit': 'source', 'view': view,
                'status': 'observed', 'confidence': 0.95, 'evidence': ['measured in ' + view],
            }

        verts, faces, _xs, _widths = synthetic_section_loft()
        boat = mesh_object('BoatRef', verts, faces)
        bpy.context.scene.unit_settings.scale_length = 1.0
        bpy.context.view_layer.update()
        spec = build_spec({
            'schema': 'aiball3d.reference_observations',
            'version': 1,
            'object_class': 'prop',
            'reference': {'id': 'synthetic_blender_ref', 'layout': 'profile above plan'},
            'views': [
                {'id': 'plan', 'kind': 'PLAN', 'projection': 'orthographic', 'location': 'bottom',
                 'orientation': 'right +X; down +Y', 'length_source': 500.0, 'evidence': ['500 px']},
                {'id': 'profile', 'kind': 'PROFILE', 'projection': 'orthographic', 'location': 'top',
                 'orientation': 'right +X; up +Z', 'length_source': 500.0, 'evidence': ['500 px']},
            ],
            'owner_length_m': {'value': 5.0, 'evidence': ['5 m synthetic loft']},
            'tolerance': {'absolute_normalized': 4.0, 'relative': 0.004},
            'observations': [
                obs('l_len', 'overall.length', 500.0, view='plan'),
                obs('l_wid', 'overall.width', 225.0, view='plan'),
                obs('l_hei', 'overall.height', 100.0, view='profile'),
                obs('s0_x', 'landmarks.s0.x', 0.0, view='profile'),
                obs('s1_x', 'landmarks.s1.x', 250.0, view='profile'),
                obs('s0_w', 'features.s0.width', 100.0, view='plan'),
                obs('s1_w', 'features.s1.width', 225.0, view='plan'),
                obs('x1_x', 'landmarks.x1.x', 100.0, view='profile'),
                obs('x1_w', 'features.x1.width', 150.0, view='plan'),
            ],
        })
        sections = [
            {'station_target': 'landmarks.x1.x', 'target': 'features.x1.width'},
            {'position': 2.0, 'interpolate': {
                'from_target': 'features.s0.width',
                'to_target': 'features.s1.width',
                'from_station_target': 'landmarks.s0.x',
                'to_station_target': 'landmarks.s1.x',
            }},
        ]
        before = full_state(), handlers()
        text = tool.lines_scan_reference(boat, spec, sections, axis='X', width_axis='Y', space='WORLD', evaluated=False)
        self.assertLessEqual(len(text.encode()), 3072)
        self.assertEqual((full_state(), handlers()), before)
        r = json.loads(text)
        self.assertEqual(r['summary']['status'], 'within_tolerance', r)
        self.assertEqual(r['data']['stations'][0]['status'], 'PASS')
        self.assertEqual(r['data']['stations'][1]['status'], 'PASS')

        # Cached vs refreshed evaluated geometry with an active modifier.
        mod = boat.modifiers.new('Displace', 'SIMPLE_DEFORM')
        mod.deform_method = 'STRETCH'
        mod.factor = 0.0
        bpy.context.view_layer.update()
        cached = json.loads(tool.lines_scan_reference(
            boat, spec, sections[:1], axis='X', width_axis='Y', space='WORLD', evaluated=True, refresh=False
        ))
        self.assertEqual(cached['data']['geometry'], 'evaluated_cached')
        self.assertEqual(cached['data']['stations'][0]['status'], 'UNKNOWN')
        self.assertEqual(cached['data']['stations'][0]['reason'], 'evaluation_freshness_unknown')

        refreshed = json.loads(tool.lines_scan_reference(
            boat, spec, sections[:1], axis='X', width_axis='Y', space='WORLD', evaluated=True, refresh=True
        ))
        self.assertEqual(refreshed['data']['geometry'], 'evaluated_refreshed')
        self.assertEqual(refreshed['data']['stations'][0]['status'], 'PASS')

        # Scene unit scale length conversion.
        boat_scaled = mesh_object('BoatScaled', [(x * 2.0, y * 2.0, z * 2.0) for x, y, z in verts], faces)
        bpy.context.scene.unit_settings.scale_length = 0.5
        bpy.context.view_layer.update()
        try:
            scaled_res = json.loads(tool.lines_scan_reference(
                boat_scaled, spec, sections[:1], axis='X', width_axis='Y', space='WORLD', evaluated=False
            ))
            self.assertEqual(scaled_res['data']['stations'][0]['status'], 'PASS', scaled_res)
            self.assertAlmostEqual(scaled_res['data']['stations'][0]['position'], 2.0, places=6)
        finally:
            bpy.context.scene.unit_settings.scale_length = 1.0


if __name__ == '__main__':
    print('RUNTIME',bpy.app.version_string,sys.version,flush=True)
    unittest.main()

