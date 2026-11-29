# SPDX-License-Identifier: GPL-3.0-or-later
"""Analytic T8 sections and bounded failure paths without Blender."""
import ast
import copy
import itertools
import json
import math
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch
from types import SimpleNamespace as NS

from aiball3d import lines_core as core, lines_scan as adapter

FACES = [(0,1,3,2), (4,6,7,5), (0,4,5,1), (2,3,7,6), (0,2,6,4), (1,5,7,3)]


def hull(rings=2):
    """Rectangular tapered prism, x=-2..2, half beam=1+x/4, half height=.5.

    No interior station vertices: interpolation, not vertex proximity, is needed.
    """
    points = [(x, y*(1+x/4), z*.5) for x in (-2+4*i/(rings-1) for i in range(rings))
              for y, z in itertools.product((-1,1), repeat=2)]
    faces = [(0,1,3,2), tuple(4*(rings-1)+i for i in (0,2,3,1))]
    for ring in range(rings-1):
        a, b = ring*4, (ring+1)*4
        faces.extend(tuple((a+i if end == 0 else b+i) for end, i in side)
                     for side in (((0,0),(1,0),(1,1),(0,1)),
                                  ((0,2),(0,3),(1,3),(1,2)),
                                  ((0,0),(0,2),(1,2),(1,0)),
                                  ((0,1),(1,1),(1,3),(0,3))))
    return points, faces


def table(*positions):
    return [dict(position=x, target_half_width=1+x/4) for x in positions]


def tabletop():
    """Synthetic closed 4 x 2 x .25 BU top; no live-trial geometry."""
    return [(x, y, z) for x in (-2, 2) for y in (-1, 1)
            for z in (-.125, .125)], list(FACES)


class LinesTests(unittest.TestCase):
    def scan(self, vertices=None, faces=None, stations=None, **kwargs):
        v, f = hull()
        v = v if vertices is None else vertices
        f = f if faces is None else faces
        stations = table(-1, 0, 1) if stations is None else stations
        before = copy.deepcopy((v, f, stations))
        text = core.scan_lines(v, f, stations, **dict(dict(axis='X', width_axis='Y', space='LOCAL'), **kwargs))
        self.assertEqual((v, f, stations), before)
        self.assertLessEqual(len(text.encode()), 3072)
        self.encoded = text
        return json.loads(text)

    def test_analytic_tapered_hull(self):
        r = self.scan()
        self.assertEqual(r['summary']['status'], 'within_tolerance', r)
        for row in r['data']['stations']:
            self.assertEqual(row['actual_half_width'], 1+row['position']/4)
            self.assertEqual(row['deviation'], 0)
        self.assertTrue(r['truncated']['complete'])

    def test_deliberate_large_and_small_widths(self):
        for scale, deviation in ((1.25, .25), (.75, -.25)):
            v, f = hull()
            r = self.scan([(x,y*scale,z) for x,y,z in v], f, table(0))
            self.assertEqual(r['summary']['status'], 'out_of_tolerance')
            self.assertEqual(r['data']['stations'][0]['deviation'], deviation)

    def test_all_axis_permutations_and_dimensions(self):
        v, f = hull()
        for perm in itertools.permutations(range(3)):
            r = self.scan([tuple(p[i] for i in perm) for p in v], f,
                          axis='XYZ'[perm.index(0)], width_axis='XYZ'[perm.index(1)])
            self.assertEqual(r['summary']['status'], 'within_tolerance', r)
        r = self.scan(stations=[dict(position=0, target_half_width=.5)], width_axis='Z')
        self.assertEqual(r['data']['stations'][0]['actual_half_width'], .5)

    def test_inclusive_tolerance_and_adjacent_floats(self):
        # Binary exact delta .125; nextafter tolerances must stay distinct.
        for target in (.875, 1.125):
            for tol, verdict in ((.125, 'within_tolerance'),
                                 (math.nextafter(.125, 0), 'out_of_tolerance'),
                                 (math.nextafter(.125, math.inf), 'within_tolerance')):
                r = self.scan(stations=[dict(position=0, target_half_width=target)], tolerance=tol)
                self.assertEqual(r['data']['stations'][0]['verdict'], verdict)

    def test_half_span_does_not_assume_symmetry(self):
        v, f = hull()
        r = self.scan([(x,y+8,z) for x,y,z in v], f, table(0))
        row = r['data']['stations'][0]
        self.assertEqual((row['width_min'], row['width_max'], row['actual_half_width']), (7,9,1))

    def test_triangle_sections(self):
        v, f = hull()
        triangles = [t for a,b,c,d in f for t in ((a,b,c),(a,c,d))]
        self.assertEqual(self.scan(v, triangles)['summary']['status'], 'within_tolerance')

    def test_rectangular_tabletop_interior_and_touching_stations(self):
        v, f = tabletop()
        for faces in (f, [t for a,b,c,d in f for t in ((a,b,c),(a,c,d))]):
            with self.subTest(triangles=len(faces) == 12):
                positions = (-2, -.25, 0, .25, 2, 5.5)
                r = self.scan(v, faces, [dict(position=p, target_half_width=1) for p in positions])
                rows = r['data']['stations']
                for row in rows[1:4]:
                    self.assertEqual((row['actual_half_width'], row['deviation'], row['verdict']),
                                     (1, 0, 'within_tolerance'))
                for row in (rows[0], rows[4]):
                    self.assertIn(row['reason'], ('coplanar_intersection', 'degenerate_intersection'))
                    self.assertEqual(row['verdict'], 'unknown')
                    self.assertIsNone(row['actual_half_width'])
                self.assertEqual(rows[5]['reason'], 'outside_bounds')
                self.assertEqual([row['position'] for row in rows], list(positions))
                self.assertTrue(r['summary']['scan_complete'])
                self.assertFalse(r['summary']['observation_complete'])
                self.assertEqual(r['summary']['stations_measured'], 3)

    def test_unknown_guidance_preserves_report_fields(self):
        # Only the existing hint changes, including when a later row is omitted.
        for reason, phrase in (('unsupported_faces', 'n-gons'),
                               ('nonplanar_face', 'away from'),
                               ('degenerate_intersection', 'Vertex/edge'),
                               ('coplanar_intersection', 'contains a mesh face'),
                               ('outside_bounds', 'LOCAL/WORLD'),
                               ('evaluation_freshness_unknown', 'handlers may run')):
            with self.subTest(reason=reason):
                r = core.envelope([(0, 1)], 'X', 'Y', 'LOCAL', 1e-6)
                r['data']['stations'][0]['reason'] = reason
                r['data']['object'] = dict(name='SyntheticTop', uid='123')
                expected = copy.deepcopy(r)
                packed = core.pack(r)
                actual = json.loads(packed)
                self.assertIn(phrase, actual['truncated']['narrow_by'])
                expected['truncated']['narrow_by'] = actual['truncated']['narrow_by']
                expected['truncated']['shown'] = 1
                self.assertEqual(actual, expected)
                self.assertLessEqual(len(packed.encode()), core.MAX_BYTES)

    def test_unknown_guidance_uses_first_applicable_station(self):
        r = self.scan(*tabletop(), stations=[dict(position=p, target_half_width=1)
                                             for p in (5.5, -2)])
        self.assertIn('LOCAL/WORLD', r['truncated']['narrow_by'])
        self.assertEqual(r['data']['stations'][0]['reason'], 'outside_bounds')
        self.assertIn(r['data']['stations'][1]['reason'],
                      ('coplanar_intersection', 'degenerate_intersection'))

    def test_unknown_guidance_survives_byte_omission(self):
        r = self.scan(*tabletop(), stations=[dict(position=5.555555555555555,
                                                 target_half_width=.1234567890123456)] * 16)
        self.assertIn('LOCAL/WORLD', r['truncated']['narrow_by'])
        self.assertIn('bytes', r['truncated']['reasons'])
        self.assertFalse(r['truncated']['complete'])
        self.assertEqual(r['truncated']['total'], 16)
        self.assertEqual(r['summary']['stations_scanned'], 16)
        self.assertEqual(r['summary']['stations_measured'], 0)
        self.assertFalse(r['summary']['observation_complete'])
        self.assertTrue(all(row['verdict'] == 'unknown' and row['actual_half_width'] is None
                            for row in r['data']['stations']))

    def test_multiple_contours(self):
        v, f = hull()
        r = self.scan(v+[(x,y+5,z) for x,y,z in v], f+[tuple(i+8 for i in p) for p in f])
        self.assertTrue(all(row['reason'] == 'multiple_contours' and row['contours'] == 2
                            for row in r['data']['stations']))
        self.assertTrue(r['summary']['scan_complete'])
        self.assertFalse(r['summary']['observation_complete'])

    def test_missing_section_inside_combined_bounds(self):
        v, f = hull()
        r = self.scan([(x-5,y,z) for x,y,z in v]+[(x+5,y,z) for x,y,z in v],
                      f+[tuple(i+8 for i in p) for p in f], table(0))
        self.assertEqual(r['data']['stations'][0]['reason'], 'missing_section')

    def test_outside_and_boundary_station(self):
        r = self.scan(stations=table(-3, 2, 3))
        rows = r['data']['stations']
        self.assertEqual(rows[0]['reason'], 'outside_bounds')
        self.assertIn(rows[1]['reason'], ('coplanar_intersection', 'degenerate_intersection'))
        self.assertEqual(rows[2]['reason'], 'outside_bounds')
        self.assertTrue(all(row['verdict'] == 'unknown' for row in rows))

    def test_open_and_inconsistent_winding(self):
        v, f = hull()
        for faces in (f[:-1], [f[0][::-1]]+f[1:], f+[f[0]]):
            r = self.scan(v, faces)
            self.assertIn('open_or_nonmanifold_geometry', r['truncated']['reasons'])
            self.assertTrue(all(row['actual_half_width'] is None for row in r['data']['stations']))

    def test_degenerate_coplanar_and_vertex_touching(self):
        v, f = hull()
        r = self.scan([(x,y,0) for x,y,z in v], f)
        self.assertIn('degenerate_geometry', r['truncated']['reasons'])
        r = self.scan(stations=table(-2))
        self.assertEqual(r['data']['stations'][0]['reason'], 'coplanar_intersection')
        r = self.scan(*hull(3), stations=table(0))
        self.assertEqual(r['data']['stations'][0]['reason'], 'degenerate_intersection')

    def test_warped_faces(self):
        v, f = hull()
        v[0] = (-2, -.5, -.3)
        r = self.scan(v, f)
        self.assertIn('nonplanar_face', r['truncated']['reasons'])

    def test_concave_or_crossed_faces(self):
        v, f = hull()
        r = self.scan(v, [(0,3,1,2)]+f[1:])
        self.assertFalse(r['summary']['observation_complete'])
        self.assertIn(r['data']['stations'][0]['reason'], ('degenerate_geometry', 'degenerate_or_nonconvex_face'))

    def test_nonconvex_and_star_sections(self):
        for ring in (((-2,-2),(2,-2),(.5,0),(2,2),(-2,2)),
                     tuple((math.cos(i*4*math.pi/5),math.sin(i*4*math.pi/5)) for i in range(5))):
            n = len(ring)
            vertices = [(x,y,z) for x in (-1,1) for y,z in ring]
            # Caps use a fan. Internal crossing/concave section must be unknown.
            faces = [(0,i+1,i) for i in range(1,n-1)] + [(n,n+i,n+i+1) for i in range(1,n-1)]
            faces += [(i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n)]
            r = self.scan(vertices, faces, table(0))
            self.assertEqual(r['data']['stations'][0]['reason'], 'nonconvex_or_ambiguous_section')

    def test_malformed_and_nonfinite_inputs(self):
        for bad in (None, True, '1', float('nan'), float('inf'), 10**400):
            for key in ('position', 'target_half_width'):
                stations = table(0)
                stations[0][key] = bad
                # NaN cannot be compared by the input preservation helper.
                text = core.scan_lines(*hull(), stations, axis='X', width_axis='Y', space='LOCAL')
                self.assertEqual(json.loads(text)['error']['type'], 'invalid_input')
        for opts in ({'axis':'x'}, {'axis':[]}, {'width_axis':'X'}, {'space':'world'},
                     {'tolerance':0}, {'tolerance':True}, {'budget_s':2.01}, {'budget_s':-1},
                     {'max_elements':True}, {'max_elements':40001}):
            self.assertEqual(self.scan(**opts)['error']['type'], 'invalid_input')
        for stations in ([], [{}], table(0)*17, [{'position':0,'target_half_width':-1}],
                         [{'position':0,'target_half_width':1,'extra':1}]):
            self.assertEqual(self.scan(stations=stations)['error']['type'], 'invalid_input')

    def test_empty_unused_and_unsupported_faces(self):
        for v, f in (([], []), ([(0,0,0)], [])):
            r = self.scan(v, f)
            self.assertIn('missing_section', r['truncated']['reasons'])
        v, f = hull()
        r = self.scan(v+[(99,99,99)], f)
        self.assertIn('open_or_nonmanifold_geometry', r['truncated']['reasons'])
        r = self.scan(v, [(0,1,3,2,4)]+f[1:])
        self.assertIn('unsupported_faces', r['truncated']['reasons'])

    def test_adapter_rna_limits_precede_iteration(self):
        class NeverScan:
            def __len__(self):
                return 40001
            def __iter__(self):
                raise AssertionError('Oversize mesh was traversed')
        mesh = NS(vertices=NeverScan(), polygons=[], loops=[], edges=[])
        with self.assertRaises(core.Stop) as stopped:
            adapter._copy(mesh, None, 40000, lambda: None)
        self.assertEqual(stopped.exception.args[0], 'element_limit')

    def test_unknown_version_rejected_without_context(self):
        for bad_ver in ((5, 1), (5, 4)):
            with self.subTest(bad_ver=bad_ver):
                with patch.dict(sys.modules, {'bpy': NS(app=NS(version=bad_ver))}):
                    r = json.loads(adapter.lines_scan(None, table(0), axis='X', width_axis='Y', space='LOCAL'))
                self.assertEqual(r['error']['type'], 'unsupported_blender')
        with patch.dict(sys.modules, {'bpy': NS(app=NS(version=(5, 3)))}):
            r = json.loads(adapter.lines_scan(None, table(0), axis='X', width_axis='Y', space='LOCAL'))
        self.assertNotEqual(r['error']['type'], 'unsupported_blender')

    def test_malformed_geometry(self):
        for vertices, faces in (([(0,0)], [(0,0,0)]), ([(True,0,0)], [(0,0,0)]),
                                ([(math.nan,0,0)], [(0,0,0)]),
                                ([(0,0,0)], [(0,1,2)]), ([(0,0,0)], [(False,0,0)])):
            r = json.loads(core.scan_lines(vertices, faces, table(0), axis='X', width_axis='Y', space='LOCAL'))
            self.assertEqual(r['error']['type'], 'invalid_geometry')

    def test_precision_unavailable(self):
        r = self.scan(tolerance=1e-14)
        self.assertIn('precision_unavailable', r['truncated']['reasons'])
        v, f = hull()
        r = self.scan([(x+1e10,y,z) for x,y,z in v], f, table(1e10))
        self.assertIn('precision_unavailable', r['truncated']['reasons'])

    def test_element_limits_and_exact_boundary(self):
        v, f = hull()
        count = len(v)+len(f)+sum(map(len,f))
        self.assertTrue(self.scan(max_elements=count)['summary']['observation_complete'])
        self.assertIn('element_limit', self.scan(max_elements=count-1)['truncated']['reasons'])
        self.assertIn('element_limit', self.scan(vertices=[None]*40001)['truncated']['reasons'])

    def test_deadline_before_and_during_station(self):
        self.assertIn('deadline', self.scan(budget_s=0)['truncated']['reasons'])
        original = core.section
        clock = [0.0]
        def delayed(*args):
            result = original(*args)
            clock[0] = 2.0
            return result
        with patch.object(core.time, 'monotonic', lambda: clock[0]), patch.object(core, 'section', delayed):
            r = self.scan()
        self.assertEqual(r['summary']['stations_scanned'], 0)
        self.assertTrue(all(row['verdict'] == 'unknown' for row in r['data']['stations']))

    def test_deadline_after_one_complete_station(self):
        original = core.section
        clock, calls = [0.0], []
        def delayed(*args):
            calls.append(1)
            r = original(*args)
            if len(calls) == 2:
                clock[0] = 2
            return r
        with patch.object(core.time, 'monotonic', lambda: clock[0]), patch.object(core, 'section', delayed):
            r = self.scan()
        self.assertEqual(r['summary']['stations_scanned'], 1)
        self.assertEqual(r['data']['stations'][0]['verdict'], 'within_tolerance')
        self.assertFalse(r['summary']['observation_complete'])

    def test_output_omission_and_repeated_stability(self):
        self.scan(stations=table(*[i/20 for i in range(16)]))
        first = self.encoded
        r = self.scan(stations=table(*[i/20 for i in range(16)]))
        self.assertEqual(self.encoded, first)
        self.assertIn('bytes', r['truncated']['reasons'])
        self.assertEqual(r['truncated']['total'], 16)
        self.assertEqual(r['summary']['stations_scanned'], 16)
        self.assertEqual(r['truncated']['shown'], len(r['data']['stations']))
        self.assertFalse(r['truncated']['complete'])

    def test_lazy_import_and_no_mutating_calls(self):
        r = subprocess.run([sys.executable,'-S','-B','-c',
                            'from aiball3d.lines_scan import lines_scan; import sys; '
                            'assert not {"bpy","bmesh","mathutils"} & sys.modules.keys()'],capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        for module in (core, adapter):
            tree = ast.parse(Path(module.__file__).read_text())
            calls = {ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n,ast.Call)}
            for name in calls:
                self.assertFalse(any(x in name for x in ('bpy.ops',
                    '.calc_loop_triangles', 'select_set', 'frame_set', 'handlers', '.validate')))
                self.assertNotIn(name, ('open','exec','eval','print'))

    def test_adapter_worker_and_validation(self):
        out=[]
        t=threading.Thread(target=lambda:out.append(json.loads(adapter.lines_scan(None,table(0),axis='X',width_axis='Y',space='LOCAL'))))
        t.start(); t.join()
        self.assertEqual(out[0]['error']['type'],'main_thread_required')
        self.assertEqual(json.loads(adapter.lines_scan(None,table(0),axis='X',width_axis='Y',space='LOCAL',evaluated=1))['error']['type'],'invalid_input')

    def test_refresh_validation(self):
        for options in ({'refresh': 1}, {'refresh': True, 'evaluated': False}):
            r = json.loads(adapter.lines_scan(None, table(0), axis='X', width_axis='Y',
                                             space='LOCAL', **options))
            self.assertEqual(r['error']['type'], 'invalid_input')

    def test_cleanup_on_conversion_failure_and_null(self):
        for raises in (True, False):
            cleared=[]
            class Object:
                name='mesh'; session_uid=1; type='MESH'; mode='OBJECT'; instance_type='NONE'
                is_instancer=False; is_from_instancer=False; particle_systems=[]
                hide_viewport=False; is_evaluated=True; modifiers=[]
                data=NS(vertices=[None]*8,polygons=[None]*6,loops=[None]*24,shape_keys=None,
                        is_evaluated=True,is_editmode=False)
                def visible_get(self, **kwargs): return True
                def evaluated_get(self, graph):
                    return NS(type='MESH',mode='OBJECT',is_evaluated=True,modifiers=[],
                              data=NS(vertices=[None]*8,polygons=[None]*6,loops=[None]*24,
                                      edges=[None]*12,is_editmode=False),
                              to_mesh=self.to_mesh,to_mesh_clear=self.to_mesh_clear)
                def to_mesh(self, **kwargs):
                    if raises: raise RuntimeError('SECRET')
                    return None
                def to_mesh_clear(self): cleared.append(1)
            obj=Object()
            bpy=NS(app=NS(version=(5,2),version_string='5.2.4'),types=NS(Object=Object,Mesh=NS),
                   context=NS(mode='OBJECT',scene=NS(objects={'mesh':obj}),
                              view_layer=NS(objects={'mesh':obj},depsgraph=object())))
            graph_calls = []
            def graph_get():
                graph_calls.append(1)
                return object()
            bpy.context.evaluated_depsgraph_get = graph_get
            with patch.dict(sys.modules,{'bpy':bpy}):
                for refresh in (False, True):
                    text=adapter.lines_scan(obj,table(0),axis='X',width_axis='Y',
                                            space='LOCAL',refresh=refresh)
                    self.assertEqual(len(graph_calls), int(refresh))
                    self.assertNotIn('SECRET',text)
                    self.assertFalse(json.loads(text)['summary']['observation_complete'])
                def graph_fail(): raise RuntimeError('SECRET')
                bpy.context.evaluated_depsgraph_get = graph_fail
                failed=json.loads(adapter.lines_scan(obj,table(0),axis='X',width_axis='Y',
                                                     space='LOCAL',refresh=True))
                self.assertEqual(failed['error']['type'], 'backend_error')
                self.assertFalse(failed['summary']['observation_complete'])
            self.assertEqual(cleared,[1,1])


class EvaluatedBoundTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        class Mesh:
            is_evaluated = True
            is_editmode = False
            vertices = [NS(co=p) for p in hull()[0]]
            polygons = [NS(loop_total=len(f), vertices=f) for f in hull()[1]]
            loops = [None]*24
            edges = [None]*12
            shape_keys = None
        self.mesh = Mesh()
        self.owner = NS(type='MESH', mode='OBJECT', is_evaluated=True, modifiers=[],
                        data=self.mesh, to_mesh=self.convert, to_mesh_clear=self.clear)
        case = self
        class Object:
            name='Hull'; session_uid=1; type='MESH'; mode='OBJECT'; instance_type='NONE'
            is_instancer=False; is_from_instancer=False; particle_systems=[]; hide_viewport=False
            data=Mesh()
            def visible_get(self, **kwargs): return True
            def evaluated_get(self, graph): return case.owner
        self.obj = Object()
        self.bpy = NS(app=NS(version=(5,2), version_string='5.2.4'),
                      types=NS(Object=Object, Mesh=Mesh),
                      context=NS(mode='OBJECT', scene=NS(objects={'Hull':self.obj}),
                                 view_layer=NS(objects={'Hull':self.obj}, depsgraph=object())))

    def convert(self, **kwargs):
        self.events.append('convert')
        return self.mesh

    def clear(self):
        self.events.append('clear')

    def scan(self, **kwargs):
        with patch.dict(sys.modules, {'bpy':self.bpy}):
            return json.loads(adapter.lines_scan(self.obj, table(0), axis='X', width_axis='Y',
                                                 space='LOCAL', **kwargs))

    def unknown(self, reason, **kwargs):
        r = self.scan(**kwargs)
        self.assertEqual(self.events, [])
        self.assertIn(reason, r['truncated']['reasons'])
        self.assertFalse(r['summary']['scan_complete'])
        self.assertFalse(r['summary']['observation_complete'])
        self.assertIsNone(r['data']['stations'][0]['actual_half_width'])
        self.assertEqual(r['data']['stations'][0]['verdict'], 'unknown')

    def test_oversized_cached_mesh_rejected_without_iteration_or_conversion(self):
        class CountsOnly:
            def __len__(self): return 40001
            def __iter__(self): raise AssertionError('traversed oversized mesh')
        self.mesh.vertices = CountsOnly()
        self.unknown('element_limit')  # base remains only 38 records

    def test_all_cached_record_types_count_toward_bound(self):
        for field in ('vertices', 'polygons', 'loops'):
            with self.subTest(field=field):
                original = getattr(self.mesh, field)
                setattr(self.mesh, field, [None]*39)
                self.unknown('element_limit', max_elements=38)
                setattr(self.mesh, field, original)

    def test_small_cached_mesh_at_exact_limit(self):
        r = self.scan(max_elements=38)
        self.assertEqual(self.events, ['convert', 'clear'])
        self.assertTrue(r['summary']['scan_complete'], r)
        self.assertEqual(r['data']['stations'][0]['actual_half_width'], 1)
        self.assertEqual(r['data']['stations'][0]['reason'], 'evaluation_freshness_unknown')

    def test_unbounded_wire_edges_rejected_before_conversion(self):
        class CountsOnly:
            def __len__(self): return 40001
            def __iter__(self): raise AssertionError('traversed oversized edges')
        self.mesh.edges = CountsOnly()
        self.unknown('open_or_nonmanifold_geometry')

    def test_missing_or_original_cache_has_no_base_fallback(self):
        for data in (None, self.obj.data):
            self.owner.data = data
            self.unknown('evaluated_geometry_unavailable')

    def test_subdivision_rejected_before_potentially_materializing_data_getter(self):
        events = self.events
        class Deferred:
            type='MESH'; mode='OBJECT'; is_evaluated=True
            modifiers=[NS(type='SUBSURF', show_viewport=False)]
            @property
            def data(self):
                events.append('data_get')
                raise AssertionError('materialized deferred subdivision')
        self.owner = Deferred()
        self.unknown('evaluated_size_unavailable')

    def test_unreadable_cached_counts_are_explicitly_unavailable(self):
        class Unreadable:
            def __len__(self): raise RuntimeError('private backend detail')
        self.mesh.loops = Unreadable()
        self.unknown('evaluated_size_unavailable')

    def test_cleanup_after_copy_failure_and_postconversion_size_check(self):
        for reason in ('element_limit', 'deadline', 'invalid_geometry'):
            self.events.clear()
            with patch.object(adapter, '_copy', side_effect=core.Stop(reason)):
                r = self.scan()
            self.assertEqual(self.events, ['convert', 'clear'])
            self.assertIn(reason, r['truncated']['reasons'])
        self.events.clear()
        def changed(**kwargs):
            self.events.append('convert')
            self.mesh.loops = [None]*40001
            return self.mesh
        self.owner.to_mesh = changed
        r = self.scan()
        self.assertEqual(self.events, ['convert', 'clear'])
        self.assertIn('element_limit', r['truncated']['reasons'])


def synthetic_section_loft():
    """Closed triangulated loft with two reflex corners in every cross-section."""
    xs = (0.0, 2.5, 4.5, 5.0)
    widths = (1.0, 2.25, 1.25, 0.5)
    verts = []
    for x, width in zip(xs, widths):
        half = width / 2.0
        inset = half / 4.0
        height = width / 2.25
        verts.extend(((x, 0.0, 0.0), (x, -inset, height / 2.0), (x, -half, height),
                      (x, half, height), (x, inset, height / 2.0)))
    faces = [(0, 2, 1), (0, 3, 2), (0, 4, 3), (15, 16, 17), (15, 17, 18), (15, 18, 19)]
    for s in range(3):
        b0, b1 = 5 * s, 5 * (s + 1)
        for i in range(5):
            j = (i + 1) % 5
            a, b, c, d = b0 + i, b0 + j, b1 + j, b1 + i
            faces.extend(((a, b, c), (a, c, d)))
    return verts, faces, xs, widths


def l_prism(triangulate=True):
    """Closed L-profile extruded along X=-1..1 with concave reflex corner at (y=0, z=0)."""
    profile = ((-1.0, -1.0), (1.0, -1.0), (1.0, 0.0), (0.0, 0.0), (0.0, 1.0), (-1.0, 1.0))
    verts = [(x, y, z) for x in (-1.0, 1.0) for y, z in profile]
    # Decompose each end-cap into two rectangles: bottom [0,1,2,3,5] -> (0,1,2,3)+(0,3,4,5)
    cap_quads = ((0, 3, 2, 1), (0, 5, 4, 3), (6, 7, 8, 9), (6, 9, 10, 11))
    side_quads = tuple((i, (i + 1) % 6, 6 + (i + 1) % 6, 6 + i) for i in range(6))
    quads = cap_quads + side_quads
    if not triangulate:
        return verts, list(quads)
    return verts, [t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))]


def u_arch_solid():
    """Single connected 3D U-shaped solid whose Z=0.5 slice has two contours."""
    # Base block z in [-1, 0], y in [-3, 3]; two towers z in [0, 1], y in [-3, -1] and [1, 3].
    verts = [
        # z = -1 (0..3)
        (-1.0, -3.0, -1.0), (-1.0, 3.0, -1.0), (1.0, 3.0, -1.0), (1.0, -3.0, -1.0),
        # z = 0 outer & inner (4..11)
        (-1.0, -3.0, 0.0), (-1.0, -1.0, 0.0), (-1.0, 1.0, 0.0), (-1.0, 3.0, 0.0),
        (1.0, -3.0, 0.0), (1.0, -1.0, 0.0), (1.0, 1.0, 0.0), (1.0, 3.0, 0.0),
        # z = 1 towers (12..19)
        (-1.0, -3.0, 1.0), (-1.0, -1.0, 1.0), (-1.0, 1.0, 1.0), (-1.0, 3.0, 1.0),
        (1.0, -3.0, 1.0), (1.0, -1.0, 1.0), (1.0, 1.0, 1.0), (1.0, 3.0, 1.0),
    ]
    quads = [
        # Bottom z=-1
        (0, 1, 2, 3),
        # Left outer y=-3: (0,3,8,4) and (4,8,16,12)
        (0, 3, 8, 4), (4, 8, 16, 12),
        # Right outer y=3: (1,7,11,2) and (7,15,19,11)
        (1, 7, 11, 2), (7, 15, 19, 11),
        # Top of towers z=1 and middle valley z=0
        (12, 16, 17, 13), (5, 9, 10, 6), (14, 18, 19, 15),
        # Inner tower walls y=-1 and y=1
        (5, 13, 17, 9), (6, 10, 18, 14),
        # Front x=-1 decomposed into 5 quads: base left/mid/right + 2 towers
        (0, 4, 5, 1),  # wait: use simple 3-box union along y at z=0
    ]
    # Simpler exact construction: 3-column base + 2 towers with shared vertices
    verts = []
    for x in (-1.0, 1.0):
        for z in (-1.0, 0.0, 1.0):
            for y in (-3.0, -1.0, 1.0, 3.0):
                verts.append((x, y, z))
    # Index helper: idx(xi, zi, yi) = xi*12 + zi*4 + yi
    def idx(xi, zi, yi):
        return xi * 12 + zi * 4 + yi
    # Occupied cells (zi, yi) in {(0,0),(0,1),(0,2),(1,0),(1,2)}
    cells = {(0, 0), (0, 1), (0, 2), (1, 0), (1, 2)}
    quads = []
    for zi, yi in sorted(cells):
        # x = -1 face (normal -X)
        quads.append((idx(0, zi, yi), idx(0, zi + 1, yi), idx(0, zi + 1, yi + 1), idx(0, zi, yi + 1)))
        # x = +1 face (normal +X)
        quads.append((idx(1, zi, yi), idx(1, zi, yi + 1), idx(1, zi + 1, yi + 1), idx(1, zi + 1, yi)))
        # y - 1 boundary
        if (zi, yi - 1) not in cells:
            quads.append((idx(0, zi, yi), idx(1, zi, yi), idx(1, zi + 1, yi), idx(0, zi + 1, yi)))
        # y + 1 boundary
        if (zi, yi + 1) not in cells:
            quads.append((idx(0, zi, yi + 1), idx(0, zi + 1, yi + 1), idx(1, zi + 1, yi + 1), idx(1, zi, yi + 1)))
        # z - 1 boundary
        if (zi - 1, yi) not in cells:
            quads.append((idx(0, zi, yi), idx(0, zi, yi + 1), idx(1, zi, yi + 1), idx(1, zi, yi)))
        # z + 1 boundary
        if (zi + 1, yi) not in cells:
            quads.append((idx(0, zi + 1, yi), idx(1, zi + 1, yi), idx(1, zi + 1, yi + 1), idx(0, zi + 1, yi + 1)))
    # Compact unused vertices (xi, zi=2, yi in (1,2) are used by (1,0) and (1,2) so all 24 vertices are used!)
    return verts, quads


class SectionDiagnosticsAndReferenceTests(unittest.TestCase):
    def scan(self, vertices, faces, stations, **kwargs):
        params = dict(axis='X', width_axis='Y', space='LOCAL')
        params.update(kwargs)
        text = core.scan_lines(vertices, faces, stations, **params)
        self.assertLessEqual(len(text.encode()), 3072)
        return json.loads(text)

    def test_synthetic_triangulated_loft_sections(self):
        verts, faces, xs, widths = synthetic_section_loft()
        stations = []
        for pos in (1.0, 2.0, 3.0, 4.0):
            for idx in range(len(xs) - 1):
                if xs[idx] <= pos <= xs[idx + 1]:
                    t = (pos - xs[idx]) / (xs[idx + 1] - xs[idx])
                    hw = 0.5 * (widths[idx] + t * (widths[idx + 1] - widths[idx]))
                    stations.append({'position': pos, 'target_half_width': hw})
                    break
        r = self.scan(verts, faces, stations, space='WORLD', tolerance=0.02)
        self.assertEqual(r['summary']['status'], 'within_tolerance', r)
        self.assertEqual(r['summary']['stations_scanned'], 4)
        self.assertEqual(r['summary']['stations_measured'], 4)
        for row in r['data']['stations']:
            self.assertEqual(row['verdict'], 'within_tolerance')
            self.assertAlmostEqual(row['deviation'], 0.0, places=9)
            self.assertEqual(row['diagnostic']['category'], 'valid_concave_section')
            self.assertTrue(row['diagnostic']['triangulated_cut'])
            self.assertEqual(row['diagnostic']['reflex_vertices'], 2)

        # Strict convex mode preserves legacy rejection while exposing candidate_half_width in diagnostic.
        strict = self.scan(verts, faces, stations, space='WORLD', tolerance=0.02, allow_concave=False)
        self.assertEqual(strict['summary']['status'], 'partial')
        for row, expected in zip(strict['data']['stations'], stations):
            self.assertEqual(row['verdict'], 'unknown')
            self.assertEqual(row['reason'], 'nonconvex_or_ambiguous_section')
            self.assertEqual(row['diagnostic']['category'], 'valid_concave_section')
            self.assertAlmostEqual(row['diagnostic']['candidate_half_width'], expected['target_half_width'], places=9)

        # Cutting directly through station ring 1 vertices diagnoses the vertex-plane touch.
        on_ring = self.scan(
            verts, faces, [{'position': xs[1], 'target_half_width': 0.5 * widths[1]}],
            space='WORLD', tolerance=0.02,
        )
        row = on_ring['data']['stations'][0]
        self.assertEqual(row['verdict'], 'unknown')
        self.assertEqual(row['reason'], 'degenerate_intersection')
        self.assertEqual(row['diagnostic']['category'], 'degenerate_or_coplanar_cut')
        self.assertEqual(row['diagnostic']['kind'], 'vertex_or_edge_on_plane')
        self.assertEqual(row['diagnostic']['vertex_touches'], 5)

    def test_triangulated_vs_quad_concave_sections_and_diagnostics(self):
        v_tri, f_tri = l_prism(triangulate=True)
        r_tri = self.scan(v_tri, f_tri, [{'position': 0.0, 'target_half_width': 1.0}])
        row_tri = r_tri['data']['stations'][0]
        self.assertEqual(row_tri['verdict'], 'within_tolerance')
        self.assertEqual(row_tri['actual_half_width'], 1.0)
        self.assertEqual(row_tri['diagnostic']['category'], 'valid_concave_section')
        self.assertTrue(row_tri['diagnostic']['triangulated_cut'])

        v_quad, f_quad = l_prism(triangulate=False)
        r_quad_default = self.scan(v_quad, f_quad, [{'position': 0.0, 'target_half_width': 1.0}])
        row_qd = r_quad_default['data']['stations'][0]
        self.assertEqual(row_qd['verdict'], 'unknown')
        self.assertEqual(row_qd['reason'], 'nonconvex_or_ambiguous_section')
        self.assertEqual(row_qd['diagnostic']['category'], 'valid_concave_section')
        self.assertFalse(row_qd['diagnostic']['triangulated_cut'])
        self.assertEqual(row_qd['diagnostic']['candidate_half_width'], 1.0)

        r_quad_optin = self.scan(
            v_quad, f_quad, [{'position': 0.0, 'target_half_width': 1.0}], allow_concave=True
        )
        row_qo = r_quad_optin['data']['stations'][0]
        self.assertEqual(row_qo['verdict'], 'within_tolerance')
        self.assertEqual(row_qo['actual_half_width'], 1.0)

    def test_multi_contour_and_multi_component_modes(self):
        v, f = hull()
        two_v = [(x, y - 2.0, z) for x, y, z in v] + [(x, y + 2.0, z) for x, y, z in v]
        two_f = f + [tuple(i + 8 for i in p) for p in f]

        # Default single mode rejects multiple contours with structured span diagnostics.
        r_single = self.scan(two_v, two_f, [{'position': 0.0, 'target_half_width': 3.0}])
        row_s = r_single['data']['stations'][0]
        self.assertEqual(row_s['verdict'], 'unknown')
        self.assertEqual(row_s['reason'], 'multiple_contours')
        self.assertEqual(row_s['diagnostic']['category'], 'multiple_disconnected_contours')
        self.assertEqual(row_s['diagnostic']['contours'], 2)
        self.assertEqual(row_s['diagnostic']['components_cut'], 2)
        self.assertEqual(row_s['diagnostic']['full_width_min'], -3.0)
        self.assertEqual(row_s['diagnostic']['full_width_max'], 3.0)
        self.assertEqual(row_s['diagnostic']['full_half_width'], 3.0)
        self.assertEqual(len(row_s['diagnostic']['contour_spans']), 2)

        # full_span across 2 disconnected 3D components requires allow_multi_component=True.
        r_full_blocked = self.scan(
            two_v, two_f, [{'position': 0.0, 'target_half_width': 3.0}], contour_mode='full_span'
        )
        row_fb = r_full_blocked['data']['stations'][0]
        self.assertEqual(row_fb['verdict'], 'unknown')
        self.assertEqual(row_fb['reason'], 'multiple_contours')
        self.assertEqual(row_fb['diagnostic']['kind'], 'multiple_disconnected_components')
        self.assertEqual(row_fb['diagnostic']['components_cut'], 2)

        r_full_ok = self.scan(
            two_v, two_f, [{'position': 0.0, 'target_half_width': 3.0}],
            contour_mode='full_span', allow_multi_component=True,
        )
        row_fo = r_full_ok['data']['stations'][0]
        self.assertEqual(row_fo['verdict'], 'within_tolerance')
        self.assertEqual((row_fo['width_min'], row_fo['width_max'], row_fo['actual_half_width']), (-3.0, 3.0, 3.0))

        # Individual contour_span selection works per contour index without merging components.
        for idx, span in ((0, (-3.0, -1.0)), (1, (1.0, 3.0))):
            r_cs = self.scan(
                two_v, two_f, [{'position': 0.0, 'target_half_width': 1.0}],
                contour_mode='contour_span', contour_index=idx,
            )
            row_cs = r_cs['data']['stations'][0]
            self.assertEqual(row_cs['verdict'], 'within_tolerance')
            self.assertEqual((row_cs['width_min'], row_cs['width_max'], row_cs['actual_half_width']),
                             (span[0], span[1], 1.0))

        r_oob = self.scan(
            two_v, two_f, [{'position': 0.0, 'target_half_width': 1.0}],
            contour_mode='contour_span', contour_index=2,
        )
        self.assertEqual(r_oob['data']['stations'][0]['reason'], 'multiple_contours')
        self.assertEqual(r_oob['data']['stations'][0]['diagnostic']['kind'], 'contour_index_out_of_range')

        # Single connected 3D U-shaped solid sliced at Z=0.5 has 2 contours in 1 component:
        # full_span succeeds without allow_multi_component=True.
        u_v, u_f = u_arch_solid()
        r_u = self.scan(
            u_v, u_f, [{'position': 0.5, 'target_half_width': 3.0}],
            axis='Z', width_axis='Y', contour_mode='full_span',
        )
        row_u = r_u['data']['stations'][0]
        self.assertEqual(row_u['verdict'], 'within_tolerance', r_u)
        self.assertEqual(row_u['actual_half_width'], 3.0)
        self.assertEqual(row_u['contours'], 2)
        self.assertEqual(row_u['diagnostic']['components_cut'], 1)

    def test_self_intersecting_and_invalid_contour_diagnostics(self):
        # Extruded bowtie quad (self-intersecting 4-cycle in Y-Z plane)
        profile = ((-1.0, -1.0), (1.0, 1.0), (1.0, -1.0), (-1.0, 1.0))
        verts = [(x, y, z) for x in (-1.0, 1.0) for y, z in profile]
        faces = [
            (0, 1, 2), (0, 2, 3), (4, 6, 5), (4, 7, 6),
            (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0),
        ]
        r = self.scan(verts, faces, [{'position': 0.0, 'target_half_width': 1.0}])
        row = r['data']['stations'][0]
        self.assertEqual(row['verdict'], 'unknown')
        self.assertEqual(row['reason'], 'nonconvex_or_ambiguous_section')
        self.assertEqual(row['diagnostic']['category'], 'self_intersection_or_invalid_traversal')
        self.assertEqual(row['diagnostic']['kind'], 'self_intersecting_section')
        self.assertGreater(row['diagnostic']['self_intersections'], 0)

    def test_structured_diagnostics_for_unsupported_and_precision_failures(self):
        v, f = hull()
        # Ngon face
        ngon_r = self.scan(v + [(0.0, 0.0, 0.0)], f + [(0, 1, 2, 3, 8)], table(0))
        self.assertEqual(ngon_r['data']['diagnostic']['category'], 'unsupported_geometry')
        self.assertEqual(ngon_r['data']['diagnostic']['kind'], 'ngon_face')
        self.assertEqual(ngon_r['data']['stations'][0]['diagnostic']['kind'], 'ngon_face')

        # Nonplanar quad face
        warped = list(v)
        warped[0] = (warped[0][0] + 0.25, warped[0][1], warped[0][2])
        np_r = self.scan(warped, f, table(0))
        self.assertEqual(np_r['data']['diagnostic']['category'], 'unsupported_geometry')
        self.assertEqual(np_r['data']['diagnostic']['kind'], 'nonplanar_face')

        # Open mesh
        open_r = self.scan(v, f[:-1], table(0))
        self.assertEqual(open_r['data']['diagnostic']['category'], 'unsupported_geometry')
        self.assertEqual(open_r['data']['diagnostic']['kind'], 'open_or_nonmanifold_mesh')

        # Sub-epsilon tolerance
        prec_r = self.scan(v, f, table(0), tolerance=1e-13)
        self.assertEqual(prec_r['data']['diagnostic']['category'], 'numerical_precision')
        self.assertEqual(prec_r['data']['diagnostic']['kind'], 'tolerance_below_eps')

    def test_scan_reference_lines_independent_targets_units_and_uncertainty(self):
        from aiball3d.reference_measurement import build_spec

        def obs(oid, target, value, *, view='plan', unit='source', status='observed', confidence=0.95):
            return {
                'id': oid, 'target': target, 'value': value, 'unit': unit, 'view': view,
                'status': status, 'confidence': confidence, 'evidence': ['measured in ' + str(view)],
            }

        verts, faces, xs, widths = synthetic_section_loft()
        spec = build_spec({
            'schema': 'aiball3d.reference_observations',
            'version': 1,
            'object_class': 'prop',
            'reference': {'id': 'synthetic_loft_ref', 'layout': 'profile above plan'},
            'views': [
                {'id': 'plan', 'kind': 'PLAN', 'projection': 'orthographic', 'location': 'bottom',
                 'orientation': 'right +X; down +Y', 'length_source': 500.0, 'evidence': ['overall length 500 px']},
                {'id': 'profile', 'kind': 'PROFILE', 'projection': 'orthographic', 'location': 'top',
                 'orientation': 'right +X; up +Z', 'length_source': 500.0, 'evidence': ['overall length 500 px']},
                {'id': 'end', 'kind': 'FRONT', 'projection': 'orthographic', 'location': 'right',
                 'orientation': 'left +Y; up +Z', 'length_source': None, 'evidence': ['uncalibrated end view']},
            ],
            'owner_length_m': {'value': 5.0, 'evidence': ['5 m synthetic loft']},
            'tolerance': {'absolute_normalized': 4.0, 'relative': 0.004},
            'observations': [
                obs('l_len', 'overall.length', 500.0, view='plan'),
                obs('l_wid', 'overall.width', 225.0, view='plan'),
                obs('l_hei', 'overall.height', 100.0, view='profile'),
                obs('s0_x', 'landmarks.s0.x', 0.0, view='profile'),
                obs('s1_x', 'landmarks.s1.x', 250.0, view='profile'),
                obs('s2_x', 'landmarks.s2.x', 450.0, view='profile'),
                obs('s3_x', 'landmarks.s3.x', 500.0, view='profile'),
                obs('s0_w', 'features.s0.width', 100.0, view='plan'),
                obs('s1_w', 'features.s1.width', 225.0, view='plan'),
                obs('s2_w', 'features.s2.width', 125.0, view='plan'),
                obs('s3_w', 'features.s3.width', 50.0, view='plan'),
                obs('x1_pos', 'landmarks.x1.x', 100.0, view='profile'),
                obs('x1_w', 'features.x1.width', 150.0, view='plan'),
                obs('low_c', 'features.low_conf.width', 150.0, view='plan',
                    status='inferred', confidence=0.4),
                obs('uncal', 'features.uncal.width', 90.0, view='end', confidence=0.9),
                obs('conf_a', 'features.conflict.width', 150.0, view='plan', confidence=0.9),
                obs('conf_b', 'features.conflict.width', 170.0, view='profile', confidence=0.9),
                obs('glare_w', 'features.glare.width', 150.0, view='plan', confidence=0.9),
            ],
            'issues': [
                {'id': 'bow_glare', 'targets': ['features.glare.width'],
                 'observations': ['glare_w'], 'evidence': ['glare hides bow width']},
            ],
        })
        stations = [
            {'station_target': 'landmarks.x1.x', 'target': 'features.x1.width'},
            {'position': 2.0, 'interpolate': {
                'from_target': 'features.s0.width',
                'to_target': 'features.s1.width',
                'from_station_target': 'landmarks.s0.x',
                'to_station_target': 'landmarks.s1.x',
            }},
            {'position': 1.0, 'target': 'features.low_conf.width'},
            {'position': 1.0, 'target': 'features.uncal.width'},
            {'position': 1.0, 'target': 'features.conflict.width'},
            {'position': 1.0, 'target': 'features.glare.width'},
            {'position': 1.0, 'target': 'features.missing.width'},
        ]
        r = json.loads(core.scan_reference_lines(
            verts, faces, spec, stations[:3], axis='X', width_axis='Y', space='WORLD',
        ))
        self.assertEqual(r['tool'], 'lines_scan_reference')
        rows = r['data']['stations']
        self.assertEqual(rows[0]['status'], 'PASS', rows[0])
        self.assertEqual(rows[0]['verdict'], 'within_tolerance')
        self.assertEqual(rows[0]['source_view'], 'plan')
        self.assertEqual(rows[0]['view_length_source'], 500.0)
        self.assertAlmostEqual(rows[0]['deviation'], 0.0, places=6)
        self.assertAlmostEqual(rows[0]['pct_deviation'], 0.0, places=6)

        self.assertEqual(rows[1]['status'], 'PASS', rows[1])
        self.assertEqual(rows[1]['verdict'], 'within_tolerance')
        self.assertEqual(rows[1]['reference_status'], 'inferred')
        self.assertIn('interpolated', rows[1]['uncertainty'])
        self.assertAlmostEqual(rows[1]['deviation'], 0.0, places=6)

        self.assertEqual(rows[2]['status'], 'UNKNOWN')
        self.assertEqual(rows[2]['reason'], 'reference_low_confidence')
        self.assertIsNotNone(rows[2]['actual_width'])

        r_unc = json.loads(core.scan_reference_lines(
            verts, faces, spec, stations[3:], axis='X', width_axis='Y', space='WORLD',
        ))
        urows = r_unc['data']['stations']
        self.assertEqual(urows[0]['status'], 'UNKNOWN')
        self.assertEqual(urows[0]['reason'], 'reference_uncalibrated_or_unresolved')

        self.assertEqual(urows[1]['status'], 'UNKNOWN')
        self.assertEqual(urows[1]['reason'], 'reference_conflicting_or_provisional')

        self.assertEqual(urows[2]['status'], 'UNKNOWN')
        self.assertEqual(urows[2]['reason'], 'reference_ambiguous_or_issue')

        self.assertEqual(urows[3]['status'], 'UNKNOWN')
        self.assertEqual(urows[3]['reason'], 'reference_missing')

        # Cached/stale evaluation preserves actual measurement and deviation but forces UNKNOWN verdict.
        cached = json.loads(core.scan_reference_lines(
            verts, faces, spec, stations[:1], axis='X', width_axis='Y', space='WORLD', fresh=False,
        ))
        crow = cached['data']['stations'][0]
        self.assertEqual(crow['status'], 'UNKNOWN')
        self.assertEqual(crow['verdict'], 'unknown')
        self.assertEqual(crow['reason'], 'evaluation_freshness_unknown')
        self.assertAlmostEqual(crow['deviation'], 0.0, places=6)

        # Scene unit scale conversion: if 1 BU = 0.5 m, scaled vertices by 2.0 match the 5 m spec.
        scaled_v = [(x * 2.0, y * 2.0, z * 2.0) for x, y, z in verts]
        r_scaled = json.loads(core.scan_reference_lines(
            scaled_v, faces, spec, [{'station_target': 'landmarks.x1.x', 'target': 'features.x1.width'}],
            axis='X', width_axis='Y', space='WORLD', scene_scale_length=0.5,
        ))
        srow = r_scaled['data']['stations'][0]
        self.assertEqual(srow['status'], 'PASS', r_scaled)
        self.assertAlmostEqual(srow['position'], 2.0, places=6)
        self.assertAlmostEqual(srow['deviation'], 0.0, places=6)

        # Tampered spec is rejected.
        tampered = copy.deepcopy(spec)
        tampered['measurements']['features.x1.width']['value'] = 999.0
        bad = json.loads(core.scan_reference_lines(verts, faces, tampered, stations[:1]))
        self.assertEqual(bad['error']['type'], 'invalid_input')


if __name__ == '__main__':
    unittest.main()



