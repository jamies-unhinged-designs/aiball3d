# SPDX-License-Identifier: GPL-3.0-or-later
import sys
import json
import math
from copy import deepcopy
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy
from tests.test_reference_measurement import fixture, observation
from aiball3d.reference_measurement import build_spec
from aiball3d.reference_assertions import assert_reference, summarize_reference_verification
from aiball3d.run_guard import guard
from aiball3d.mesh_audit import mesh_audit
from aiball3d.lines_scan import lines_scan
from aiball3d.blender_spatial import spatial_map
from aiball3d.node_modifier_dump import node_modifier_dump
from tests.blender_spatial_adapter import square, cube, identity, context_identity


class ReferenceAssertionsTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.object.select_all(action='SELECT')
        bpy.ops.object.delete(use_global=False)
        bpy.context.scene.unit_settings.scale_length = 1
        bpy.ops.mesh.primitive_cube_add(size=1, location=(4.5, 0, 0.9))
        self.obj = bpy.context.object
        self.obj.scale = (9, 2.25, 1.8)
        self.spec = build_spec(fixture())
        self.tol = {"absolute_normalized": 0.001, "relative": 0}

    def check(self, **kw):
        return assert_reference(self.spec, [self.obj], origin_world_bu=(0, 0, 0), tolerance=self.tol, **kw)

    def test_match_mismatch_and_vertex(self):
        vertex = next(v.index for v in self.obj.data.vertices if v.co.x > 0)
        result = self.check(landmarks={"landmarks.front.x": (self.obj, vertex)})
        self.assertEqual([result['overall.' + k]['status'] for k in ('length', 'width', 'height')], ['PASS'] * 3)
        self.assertEqual(result['landmarks.front.x']['status'], 'PASS')
        self.obj.scale.x = 8
        r = self.check()['overall.length']
        self.assertEqual(r['status'], 'FAIL')
        self.assertAlmostEqual(r['actual'], 8000 / 9, places=3)
        self.assertEqual(r['provenance']['selected_observation'], 'length')

    def test_tolerance_boundary(self):
        self.obj.scale.x = 9.9
        self.tol = {"absolute_normalized": 101, "relative": 0}
        self.assertEqual(self.check()['overall.length']['status'], 'PASS')
        self.tol['absolute_normalized'] = 99
        self.assertEqual(self.check()['overall.length']['status'], 'FAIL')
        self.obj.scale.x = 9.9
        measured_error = self.check()['overall.length']['absolute_error']
        self.tol['absolute_normalized'] = measured_error
        self.assertEqual(self.check()['overall.length']['status'], 'PASS')
        self.tol['absolute_normalized'] = measured_error - 0.001
        self.assertEqual(self.check()['overall.length']['status'], 'FAIL')
        self.tol = {'absolute_normalized': 0, 'relative': 0.1}
        self.assertEqual(self.check()['overall.length']['status'], 'PASS')
        self.tol['relative'] = 0.05
        self.assertEqual(self.check()['overall.length']['status'], 'FAIL')

    def test_units_and_world_axes(self):
        bpy.context.scene.unit_settings.scale_length = 0.1
        self.obj.scale = (90, 22.5, 18)
        self.obj.location = (45, 0, 9)
        vertex = next(v.index for v in self.obj.data.vertices if v.co.x > 0)
        result = self.check(landmarks={"landmarks.front.x": (self.obj, vertex)})
        self.assertEqual(result['overall.length']['status'], 'PASS')
        self.assertEqual(result['landmarks.front.x']['status'], 'PASS')
        self.obj.rotation_euler.z = 1.5707963267948966
        self.assertEqual(self.check()['overall.length']['status'], 'FAIL')

    def test_unknown_conflict_missing_mapping_and_scale(self):
        data = fixture()
        data['observations'].append(observation('other', 'overall.width', 500, view='plan'))
        data['choices'] = {'overall.width': {'observation': 'width', 'rationale': 'provisional'}}
        self.spec = build_spec(data)
        r = self.check()
        self.assertEqual(r['overall.width']['status'], 'UNKNOWN')
        self.assertEqual(r['landmarks.front.x']['status'], 'UNKNOWN')
        data['owner_length_m'] = None
        self.spec = build_spec(data)
        self.assertEqual(self.check()['overall.length']['status'], 'UNKNOWN')

    def test_explicit_normalized_mapping_and_scope(self):
        data = fixture()
        data['owner_length_m'] = None
        self.spec = build_spec(data)
        vertex = next(v.index for v in self.obj.data.vertices if v.co.x > 0)
        args = dict(normalized_units_per_bu=1000 / 9,
                    expected_object_names=[self.obj.name],
                    landmarks={'landmarks.front.x': (self.obj, vertex)})
        result = self.check(**args)
        self.assertEqual([result['overall.' + k]['status'] for k in ('length', 'width', 'height')], ['PASS'] * 3)
        self.assertEqual(result['landmarks.front.x']['status'], 'PASS')
        self.assertIn('physical size not checked', result['overall.length']['provenance']['scale_basis'])
        # Changing Blender's physical unit scale does not change normalized checks.
        bpy.context.scene.unit_settings.scale_length = 0.01
        self.assertEqual(self.check(**args)['overall.length']['status'], 'PASS')
        self.assertEqual(self.check()['overall.length']['status'], 'UNKNOWN')
        self.obj.scale.x = 8
        self.assertEqual(self.check(**args)['overall.length']['status'], 'FAIL')
        self.obj.scale.x = 9
        self.assertEqual(self.check(normalized_units_per_bu=1000 / 9)['overall.length']['status'], 'UNKNOWN')

        unresolved = deepcopy(data)
        unresolved['observations'].append(observation('missing_width', 'overall.width', None,
                                                       unit='normalized', status='unresolved', confidence=0))
        self.spec = build_spec(unresolved)
        self.assertEqual(self.check(**args)['overall.width']['status'], 'UNKNOWN')
        self.spec = build_spec(data)

        # A contained omitted part cannot be detected by bounds alone.
        bpy.ops.mesh.primitive_cube_add(size=0.1, location=(4, 0, 1))
        extra = bpy.context.object
        expected = [self.obj.name, extra.name]
        incomplete = self.check(normalized_units_per_bu=1000 / 9, expected_object_names=expected)
        self.assertEqual(incomplete['overall.length']['status'], 'UNKNOWN')
        self.assertIn('scope', incomplete['overall.length']['reason'])
        whole = assert_reference(self.spec, [self.obj, extra], origin_world_bu=(0, 0, 0),
                                 tolerance=self.tol, normalized_units_per_bu=1000 / 9,
                                 expected_object_names=expected)
        self.assertEqual(whole['overall.length']['status'], 'PASS')
        self.assertEqual(whole['overall.length']['provenance']['expected_object_names'], expected)
        physical = build_spec(fixture())
        omitted = assert_reference(physical, [self.obj], origin_world_bu=(0, 0, 0),
                                   tolerance=self.tol, expected_object_names=expected)
        self.assertEqual(omitted['overall.length']['status'], 'UNKNOWN')
        for bad in (0, -1, True, float('inf')):
            with self.assertRaises(ValueError): self.check(normalized_units_per_bu=bad)
        for bad in ([], [self.obj.name, self.obj.name], [None], 'Cube'):
            with self.assertRaises(ValueError): self.check(normalized_units_per_bu=1, expected_object_names=bad)

    def test_invalid_inputs_and_unavailable_vertex(self):
        for tolerance in ({'absolute_normalized': -1, 'relative': 0}, {'absolute_normalized': 0, 'relative': 1}, {'absolute_normalized': True, 'relative': 0}):
            self.tol = tolerance
            with self.assertRaises(ValueError): self.check()
        self.tol = {'absolute_normalized': 1, 'relative': 0}
        self.assertEqual(self.check(landmarks={'landmarks.front.x': (self.obj, 999)})['landmarks.front.x']['status'], 'UNKNOWN')
        with self.assertRaises(ValueError): self.check(landmarks={'overall.length': (self.obj, 0)})
        self.spec['measurements']['overall.length']['value'] = 123
        with self.assertRaises(ValueError): self.check()


    def test_y_axis_origin_and_unsupported_feature(self):
        data = fixture()
        data['observations'] += [observation('side', 'landmarks.side.y', 125, unit='normalized'),
                                 observation('feature', 'features.part.width', 10, unit='normalized')]
        self.spec = build_spec(data)
        vertex = next(v.index for v in self.obj.data.vertices if v.co.y < 0)
        r = self.check(landmarks={'landmarks.side.y': (self.obj, vertex)})
        self.assertEqual(r['landmarks.side.y']['status'], 'PASS')
        self.assertEqual(r['features.part.width']['status'], 'UNKNOWN')
        shifted = assert_reference(self.spec, [self.obj], origin_world_bu=(0, 1, 0), tolerance=self.tol,
                                   landmarks={'landmarks.side.y': (self.obj, vertex)})
        self.assertEqual(shifted['landmarks.side.y']['status'], 'FAIL')

    def test_null_alternative_and_issue_remain_unknown(self):
        data = fixture()
        data['observations'].append(observation('missing', 'overall.width', None, unit='normalized', status='unresolved'))
        data['issues'] = [dict(id='shape', targets=['overall.height'], observations=['height'], evidence=['ambiguous'])]
        self.spec = build_spec(data)
        r = self.check()
        self.assertEqual(r['overall.width']['status'], 'UNKNOWN')
        self.assertEqual(r['overall.height']['status'], 'UNKNOWN')

    def test_base_mesh_excludes_modifiers_and_empty_mesh_unknown(self):
        modifier = self.obj.modifiers.new('subdivide', 'SUBSURF')
        modifier.levels = 1
        self.assertEqual(self.check()['overall.length']['status'], 'PASS')
        mesh = bpy.data.meshes.new('empty')
        empty = bpy.data.objects.new('empty', mesh)
        bpy.context.collection.objects.link(empty)
        bpy.context.view_layer.update()
        result = assert_reference(self.spec, [self.obj, empty], origin_world_bu=(0, 0, 0), tolerance=self.tol)
        self.assertEqual(result['overall.length']['status'], 'UNKNOWN')

    def test_omitted_object_is_caller_scope_not_scene_completeness(self):
        bpy.ops.mesh.primitive_cube_add(size=1, location=(12, 0, 0))
        extra = bpy.context.object
        bpy.context.view_layer.update()
        # A plausible subset can pass even though the full intended set fails.
        subset = self.check()['overall.length']
        full = assert_reference(self.spec, [self.obj, extra], origin_world_bu=(0, 0, 0), tolerance=self.tol)['overall.length']
        self.assertEqual(subset['status'], 'PASS')
        self.assertEqual(subset['provenance']['objects'], [self.obj.name])
        self.assertEqual(full['status'], 'FAIL')
        self.assertGreater(full['actual'], subset['actual'])

    def test_piece_and_assembly_scopes_with_units_and_uncertainty(self):
        data = fixture()
        data['reference']['id'] = 'synthetic-side-board'
        data['owner_length_m'] = {'value': 0.14, 'evidence': ['side-board depth']}
        data['observations'] = [
            observation('board_depth', 'overall.length', 400),
            observation('width_a', 'overall.width', 100),
            observation('width_b', 'overall.width', 200),
            observation('unknown_joint', 'landmarks.joint.z', None,
                        unit='normalized', status='unresolved', confidence=0),
            observation('board_detail', 'features.board.width', 100),
        ]
        data['choices'] = {'overall.width': {'observation': 'width_a', 'rationale': 'provisional'}}
        board_spec = build_spec(data)
        assembly_data = deepcopy(data)
        assembly_data['reference']['id'] = 'synthetic-assembly'
        assembly_data['owner_length_m'] = {'value': 0.22, 'evidence': ['assembly depth']}
        assembly_data['observations'][0]['id'] = 'assembly_depth'
        assembly_spec = build_spec(assembly_data)
        board = self.obj
        board.name = 'SideBoard'
        bpy.ops.mesh.primitive_cube_add(size=1)
        roof = bpy.context.object
        roof.name = 'Roof'
        mesh = bpy.data.meshes.new('MissingMesh')
        empty = bpy.data.objects.new('MissingMesh', mesh)
        bpy.context.collection.objects.link(empty)

        def check(spec, objects):
            return assert_reference(spec, objects, origin_world_bu=(0, 0, 0), tolerance=self.tol)

        try:
            for metres_per_bu in (1.0, 0.01):
                with self.subTest(metres_per_bu=metres_per_bu):
                    bpy.context.scene.unit_settings.scale_length = metres_per_bu
                    board.scale = (0.14 / metres_per_bu, 0.018 / metres_per_bu, 0.2 / metres_per_bu)
                    board.location = (0.07 / metres_per_bu, 0, 0)
                    roof.scale = (0.22 / metres_per_bu, 0.18 / metres_per_bu, 0.018 / metres_per_bu)
                    roof.location = (0.11 / metres_per_bu, 0, 0.2 / metres_per_bu)
                    piece = check(board_spec, [board])
                    depth = piece['overall.length']
                    self.assertEqual(depth['status'], 'PASS')
                    self.assertAlmostEqual(depth['actual'], 1000, places=3)
                    self.assertEqual(depth['provenance']['reference'], 'synthetic-side-board')
                    self.assertEqual(depth['provenance']['selected_observation'], 'board_depth')
                    self.assertEqual(depth['provenance']['objects'], ['SideBoard'])
                    self.assertAlmostEqual(depth['provenance']['scene_scale_length_m_per_bu'], metres_per_bu)
                    for target in ('overall.width', 'landmarks.joint.z', 'features.board.width'):
                        self.assertEqual(piece[target]['status'], 'UNKNOWN')
                    self.assertTrue(board_spec['conflicts'])
                    self.assertTrue(board_spec['measurements']['overall.width']['provisional'])
                    self.assertEqual(check(board_spec, [roof])['overall.length']['status'], 'FAIL')
                    self.assertEqual(check(board_spec, [board, roof])['overall.length']['status'], 'FAIL')
                    whole = check(assembly_spec, [board, roof])['overall.length']
                    self.assertEqual(whole['status'], 'PASS')
                    self.assertEqual(whole['provenance']['objects'], ['SideBoard', 'Roof'])
                    self.assertEqual(whole['provenance']['selected_observation'], 'assembly_depth')
                    self.assertEqual(check(assembly_spec, [board])['overall.length']['status'], 'FAIL')
                    self.assertEqual(check(board_spec, [board, empty])['overall.length']['status'], 'UNKNOWN')
                    with self.assertRaises(ValueError):
                        check(board_spec, [])
        finally:
            bpy.data.objects.remove(empty, do_unlink=True)
            bpy.data.meshes.remove(mesh)

    def test_assembly_bounds_do_not_prove_contact_or_no_intersection(self):
        # The envelope fixes the overall bounds; the smaller parts remain inside it.
        subject, support = square('Contact'), square('Support', extent=1)
        subject.location = support.location = (4.5, 0, 0.5)
        first, second = cube('First'), cube('Second')
        first.scale = second.scale = (0.2, 0.2, 0.2)
        first.location, second.location = (3, 0, 1), (4, 0, 1)
        parts = [self.obj, subject, support, first, second]
        data = fixture()
        data['observations'].append(observation('missing_part', 'landmarks.missing.x', 500, unit='normalized'))
        spec = build_spec(data)

        def bounds():
            report = assert_reference(spec, parts, origin_world_bu=(0, 0, 0), tolerance=self.tol)
            self.assertEqual([report['overall.' + k]['status'] for k in ('length', 'width', 'height')], ['PASS'] * 3)
            # No mapping for an intended but unsupplied part: the checker cannot infer it.
            self.assertEqual(report['landmarks.missing.x']['status'], 'UNKNOWN')

        def contact():
            request = dict(context=context_identity(), subject=identity(subject), support=identity(support), tolerance_m=0.002)
            result = json.loads(spatial_map(request))
            self.assertEqual(result['state'], 'complete', result)
            return result

        def intersections():
            report = json.loads(mesh_audit([first, second], evaluated=False, checks=['interpenetration']))
            self.assertTrue(report['summary']['observation_complete'], report)
            return [dict(row['issues']).get('surface_intersection', 0) for row in report['data']['objects']]

        bpy.context.view_layer.update()
        bounds()
        self.assertEqual(contact()['sample_assessment'], 'within_tolerance')
        self.assertEqual(intersections(), [0, 0])
        support.location.z -= 0.08
        bpy.context.view_layer.update()
        bounds()
        gap = contact()
        self.assertEqual(gap['sample_assessment'], 'sampled_gap')
        self.assertAlmostEqual(gap['clearance_m']['min'], 0.08, delta=1e-5)
        self.assertEqual(intersections(), [0, 0])
        support.location.z += 0.08
        second.location = (3.2, 0.1, 1.1)
        bpy.context.view_layer.update()
        bounds()
        self.assertEqual(contact()['sample_assessment'], 'within_tolerance')
        self.assertEqual(intersections(), [1, 1])

    def test_assembly_modifier_requires_evaluated_geometry(self):
        modifier = self.obj.modifiers.new('Taper', 'SIMPLE_DEFORM')
        modifier.deform_method = 'TAPER'
        modifier.deform_axis = 'X'
        modifier.factor = 0.5
        bpy.context.view_layer.update()
        report = json.loads(node_modifier_dump('object', self.obj.name))
        self.assertTrue(report['truncated']['complete'], report)
        self.assertEqual(report['data']['modifiers'][0]['type'], 'SIMPLE_DEFORM')
        self.assertAlmostEqual(report['data']['modifiers'][0]['settings']['factor'], 0.5)
        self.assertEqual(self.check()['overall.length']['status'], 'PASS')  # base mesh only
        stations = [dict(position=0.25, target_half_width=0.5)]
        def scan(**kwargs):
            return json.loads(lines_scan(self.obj, stations, axis='X', width_axis='Y', space='LOCAL', **kwargs))['data']['stations'][0]
        base = scan(evaluated=False)
        cached = scan(evaluated=True)
        calls = []
        def on_update(scene, depsgraph):
            calls.append(1)
        bpy.app.handlers.depsgraph_update_post.append(on_update)
        try:
            self.obj.update_tag()
            fresh = scan(evaluated=True, refresh=True)
            self.assertTrue(calls, 'refresh may run dependency-graph handlers')
        finally:
            bpy.app.handlers.depsgraph_update_post.remove(on_update)
        self.assertEqual(base['verdict'], 'within_tolerance')
        self.assertAlmostEqual(base['actual_half_width'], 0.5)
        self.assertEqual(cached['verdict'], 'unknown')
        self.assertEqual(cached['reason'], 'evaluation_freshness_unknown')
        self.assertEqual(fresh['verdict'], 'out_of_tolerance')
        self.assertAlmostEqual(fresh['actual_half_width'], 0.5625)

    def test_duplicate_supplied_objects_rejected(self):
        alias = bpy.data.objects[self.obj.name]
        self.assertEqual(alias, self.obj)
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            assert_reference(self.spec, [self.obj, alias], origin_world_bu=(0, 0, 0), tolerance=self.tol)

    def test_removed_object_and_stale_landmark_mappings(self):
        bpy.ops.mesh.primitive_cube_add(size=1)
        removed = bpy.context.object
        bpy.data.objects.remove(removed, do_unlink=True)
        with self.assertRaises(ValueError):
            assert_reference(self.spec, [removed], origin_world_bu=(0, 0, 0), tolerance=self.tol)
        with self.assertRaises(ValueError):
            self.check(landmarks={'landmarks.front.x': (removed, 0)})
        for index in (-1, True, 1.0, '1'):
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.check(landmarks={'landmarks.front.x': (self.obj, index)})
        # A formerly valid index can become out of range after topology changes.
        index = len(self.obj.data.vertices) - 1
        self.obj.data.clear_geometry()
        self.obj.data.from_pydata([(1, 0, 0)], [], [])
        self.obj.data.update()
        result = self.check(landmarks={'landmarks.front.x': (self.obj, index)})
        self.assertEqual(result['landmarks.front.x']['status'], 'UNKNOWN')
        self.assertIn('unavailable', result['landmarks.front.x']['reason'])

    def test_modifier_result_is_not_base_mesh_proof(self):
        array = self.obj.modifiers.new('Extend', 'ARRAY')
        array.count = 2
        bpy.context.view_layer.update()
        result = self.check()['overall.length']
        self.assertEqual(result['status'], 'PASS')  # explicitly base geometry only
        self.assertIn('base mesh', result['provenance']['geometry'])
        evaluated_obj = self.obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        evaluated_mesh = evaluated_obj.to_mesh()
        try:
            vertices = [evaluated_obj.matrix_world @ v.co for v in evaluated_mesh.vertices]
            evaluated_length = max(v.x for v in vertices) - min(v.x for v in vertices)
            self.assertAlmostEqual(evaluated_length, 18, places=4)
            self.assertAlmostEqual(result['actual'], 1000, places=3)
        finally:
            evaluated_obj.to_mesh_clear()

    def test_array_base_reference_and_refreshed_t2_t8(self):
        # Base matches the reference, but the second copy doubles world Y bounds.
        array = self.obj.modifiers.new('Width copies', 'ARRAY')
        array.count = 2
        array.relative_offset_displace = (0, 1, 0)
        base_reference = self.check()['overall.width']
        self.assertEqual(base_reference['status'], 'PASS')
        self.assertAlmostEqual(base_reference['actual'], 250, places=4)
        self.assertIn('base mesh', base_reference['provenance']['geometry'])

        def audit(evaluated, refresh, expected):
            return json.loads(mesh_audit([self.obj], evaluated=evaluated, refresh=refresh,
                                        checks=['dimensions'], expected_dims=expected))

        def scan(evaluated, refresh, position, target):
            return json.loads(lines_scan(self.obj, [{'position': position, 'target_half_width': target}],
                                         axis='Y', width_axis='X', space='WORLD',
                                         evaluated=evaluated, refresh=refresh))

        base = audit(False, False, (9, 2.25, 1.8))
        self.assertEqual(base['summary']['status'], 'no_issues_found')
        self.assertTrue(base['summary']['observation_complete'])
        self.assertAlmostEqual(base['data']['objects'][0]['dimensions'][1], 2.25, places=5)
        cached = audit(True, False, (9, 4.5, 1.8))
        self.assertEqual(cached['summary']['geometry'], 'evaluated_cached')
        self.assertFalse(cached['summary']['observation_complete'])
        self.assertIn('evaluation_freshness_unknown', cached['truncated']['reasons'])
        cached_section = scan(True, False, 2.25, 4.5)
        self.assertEqual(cached_section['data']['geometry'], 'evaluated_cached')
        self.assertEqual(cached_section['data']['stations'][0]['verdict'], 'unknown')
        self.assertEqual(cached_section['data']['stations'][0]['reason'], 'evaluation_freshness_unknown')

        fresh = audit(True, True, (9, 4.5, 1.8))
        self.assertEqual(fresh['summary']['geometry'], 'evaluated_refreshed')
        self.assertTrue(fresh['summary']['observation_complete'])
        self.assertEqual(fresh['summary']['status'], 'no_issues_found')
        self.assertAlmostEqual(fresh['data']['objects'][0]['dimensions'][1], 4.5, places=5)
        wrong = audit(True, True, (9, 2.25, 1.8))
        self.assertTrue(wrong['summary']['observation_complete'])
        self.assertEqual(wrong['summary']['status'], 'issues_found')
        self.assertIn('dimension_mismatch', [issue['code'] for issue in wrong['data']['top_issues']])

        # Independently inspect evaluated vertices, not object dimensions or modifier labels.
        owner = self.obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        mesh = owner.to_mesh()
        try:
            points = [owner.matrix_world @ vertex.co for vertex in mesh.vertices]
            self.assertAlmostEqual(max(v.y for v in points) - min(v.y for v in points), 4.5, places=5)
        finally:
            owner.to_mesh_clear()

        section = scan(True, True, 2.25, 4.5)
        self.assertEqual(section['data']['geometry'], 'evaluated_refreshed')
        self.assertTrue(section['summary']['observation_complete'])
        row = section['data']['stations'][0]
        self.assertAlmostEqual(row['actual_half_width'], 4.5, places=5)
        self.assertEqual(row['verdict'], 'within_tolerance')
        self.assertEqual(scan(True, True, 2.25, 4.0)['data']['stations'][0]['verdict'],
                         'out_of_tolerance')
        base_section = scan(False, False, 2.25, 4.5)['data']['stations'][0]
        self.assertEqual(base_section['verdict'], 'unknown')
        self.assertEqual(base_section['reason'], 'outside_bounds')
        self.assertIsNone(base_section['actual_half_width'])
        boundary = scan(True, True, 1.125, 4.5)['data']['stations'][0]
        self.assertEqual(boundary['verdict'], 'unknown')
        self.assertIsNone(boundary['actual_half_width'])

    def test_modifier_only_mesh_does_not_invent_base_measurements(self):
        mesh = bpy.data.meshes.new('NoBaseVertices')
        obj = bpy.data.objects.new('GeneratedOnly', mesh)
        bpy.context.collection.objects.link(obj)
        group = bpy.data.node_groups.new('GeneratedMesh', 'GeometryNodeTree')
        group.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
        cube = group.nodes.new('GeometryNodeMeshCube')
        output = group.nodes.new('NodeGroupOutput')
        group.links.new(cube.outputs['Mesh'], output.inputs['Geometry'])
        modifier = obj.modifiers.new('Generated', 'NODES')
        modifier.node_group = group
        bpy.context.view_layer.update()
        evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        evaluated_mesh = evaluated.to_mesh()
        try:
            self.assertGreater(len(evaluated_mesh.vertices), 0)
        finally:
            evaluated.to_mesh_clear()
        result = assert_reference(self.spec, [obj], origin_world_bu=(0, 0, 0), tolerance=self.tol)
        self.assertEqual(result['overall.length']['status'], 'UNKNOWN')
        self.assertIsNone(result['overall.length']['actual'])
        self.assertIn('empty', result['overall.length']['reason'])

    def test_frozen_inventory_guards_contained_missing_part(self):
        # Independently declared inputs, frozen before the S7-style build. The
        # small insert is inside the envelope, so bounds alone cannot detect it.
        inventory = ('ChallengeBoard', 'ChallengeRoof', 'ChallengeInsert')
        expected_depth_bu = {'board': 0.14, 'assembly': 0.22}
        data = fixture()
        data['reference']['id'] = 'synthetic-frozen-assembly'
        data['owner_length_m'] = None
        data['observations'] = [
            observation('depth', 'overall.length', 400),
            observation('unknown_height', 'overall.height', None, unit='normalized',
                        view=None, status='unresolved', confidence=0),
        ]
        assembly_spec = build_spec(data)
        piece_data = deepcopy(data)
        piece_data['reference']['id'] = 'synthetic-frozen-board'
        piece_spec = build_spec(piece_data)
        frozen = json.dumps([inventory, expected_depth_bu, assembly_spec, piece_spec], sort_keys=True)
        tolerance = {'absolute_normalized': 0.01, 'relative': 0}

        with guard('frozen-inventory-challenge', checkpoint='none') as g:
            built = []
            for name, size, location in (
                (inventory[0], (0.14, 0.10, 0.02), (0.07, 0, 0)),
                (inventory[1], (0.22, 0.10, 0.02), (0.11, 0, 0.03)),
                (inventory[2], (0.02, 0.02, 0.02), (0.10, 0, 0.015)),
            ):
                bpy.ops.mesh.primitive_cube_add(size=1, location=location)
                obj = bpy.context.object
                obj.name = name
                obj.scale = size
                built.append(obj)
        self.assertTrue(json.loads(g.report())['ok'])

        def check(spec, objects, names, factor):
            return assert_reference(spec, objects, origin_world_bu=(0, 0, 0),
                                    tolerance=tolerance, expected_object_names=names,
                                    normalized_units_per_bu=factor)

        whole = check(assembly_spec, built, inventory, 1000 / expected_depth_bu['assembly'])
        self.assertEqual(whole['overall.length']['status'], 'PASS')
        self.assertEqual(whole['overall.height']['status'], 'UNKNOWN')
        board = check(piece_spec, built[:1], inventory[:1], 1000 / expected_depth_bu['board'])
        self.assertEqual(board['overall.length']['status'], 'PASS')
        wrong_scope = check(piece_spec, built, inventory, 1000 / expected_depth_bu['board'])
        self.assertEqual(wrong_scope['overall.length']['status'], 'FAIL')

        # Removing an interior part leaves the envelope unchanged, yet the
        # declared full inventory prevents a full-assembly PASS.
        bpy.data.objects.remove(built.pop(), do_unlink=True)
        missing = check(assembly_spec, built, inventory, 1000 / expected_depth_bu['assembly'])
        self.assertEqual(missing['overall.length']['status'], 'UNKNOWN')
        self.assertIn('scope', missing['overall.length']['reason'])
        subset = check(assembly_spec, built, inventory[:2], 1000 / expected_depth_bu['assembly'])
        self.assertEqual(subset['overall.length']['status'], 'PASS')
        self.assertEqual(subset['overall.length']['provenance']['expected_object_names'], list(inventory[:2]))
        self.assertEqual(json.dumps([inventory, expected_depth_bu, assembly_spec, piece_spec], sort_keys=True), frozen)

    def test_guarded_multi_mesh_reference_build_and_distortion(self):
        # Fresh synthetic bracket-like prop: a top slab and a narrow end support.
        # All inputs below are authored for this test, not benchmark data.
        data = {
            'schema': 'aiball3d.reference_observations', 'version': 1,
            'object_class': 'prop', 'reference': {'id': 'synthetic-bracket', 'layout': 'orthographic'},
            'views': [{'id': 'profile', 'kind': 'PROFILE', 'projection': 'orthographic',
                       'location': 'synthetic', 'orientation': '+X forward, +Z up',
                       'length_source': 120, 'evidence': ['synthetic length endpoints']}],
            'owner_length_m': {'value': 1.6, 'evidence': ['synthetic sole physical length']},
            'tolerance': {'absolute_normalized': 1, 'relative': 0},
            'observations': [observation('length', 'overall.length', 120),
                             observation('width', 'overall.width', 48),
                             observation('height', 'overall.height', 36),
                             observation('front', 'landmarks.front.x', 120),
                             observation('unknown', 'landmarks.tip.z', None,
                                         unit='normalized', view=None, status='unresolved'),
                             observation('detail', 'features.fastener.width', 25,
                                         unit='normalized', view=None)],
        }
        spec = build_spec(data)
        self.assertEqual(spec['physical_scale']['owner_length_m'], data['owner_length_m'])
        self.assertAlmostEqual(spec['physical_scale']['metres_per_normalized_unit'], 0.0016)
        self.assertEqual(spec['measurements']['overall.length']['value'], 1000)
        bpy.context.scene.unit_settings.scale_length = 0.1
        unit_scale = bpy.context.scene.unit_settings.scale_length
        factor = spec['physical_scale']['metres_per_normalized_unit'] / unit_scale
        length, width, height = (spec['measurements']['overall.' + k]['value'] * factor
                                 for k in ('length', 'width', 'height'))
        origin = (3.0, -2.0, 4.0)  # canonical origin in world BU

        def tag(obj):
            caller = sys._getframe(1)
            try:
                obj['aiball3d_source_script'] = 'tests/blender_reference_assertions.py'
                obj['aiball3d_source_function'] = caller.f_code.co_qualname
                obj['aiball3d_source_line'] = caller.f_lineno
            finally:
                del caller
            return obj

        def make_box(name, x, y, z, location):
            mesh = bpy.data.meshes.new(name + 'Mesh')
            mesh.from_pydata([(0, 0, 0), (x, 0, 0), (x, -y, 0), (0, -y, 0),
                              (0, 0, z), (x, 0, z), (x, -y, z), (0, -y, z)], [],
                             [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
                              (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])
            mesh.update()
            obj = bpy.data.objects.new(name, mesh)
            bpy.context.collection.objects.link(obj)
            obj.location = location
            return obj

        with guard('synthetic-reference-build', checkpoint='none') as g:
            slab_line = sys._getframe().f_lineno + 1
            slab = tag(make_box('SyntheticSlab', length, width, height / 5, (origin[0], origin[1], origin[2] + height * 4 / 5)))
            support_line = sys._getframe().f_lineno + 1
            support = tag(make_box('SyntheticSupport', length / 8, width, height * 4 / 5, origin))
        guard_report = json.loads(g.report())
        self.assertTrue(guard_report['ok'])
        self.assertTrue(guard_report['observation_complete'])
        self.assertTrue(guard_report['truncated']['output_complete'])
        for obj, line in ((slab, slab_line), (support, support_line)):
            self.assertEqual(obj['aiball3d_source_script'], 'tests/blender_reference_assertions.py')
            self.assertTrue(obj['aiball3d_source_function'].endswith('test_guarded_multi_mesh_reference_build_and_distortion'))
            self.assertEqual(obj['aiball3d_source_line'], line)
        bpy.context.view_layer.update()
        objects = [slab, support]  # explicit complete intended set; no scene discovery
        tolerance = {'absolute_normalized': 0.01, 'relative': 0}
        landmarks = {'landmarks.front.x': (slab, 1)}
        good = assert_reference(spec, objects, origin_world_bu=origin, tolerance=tolerance, landmarks=landmarks)
        for target in ('overall.length', 'overall.width', 'overall.height', 'landmarks.front.x'):
            self.assertEqual(good[target]['status'], 'PASS')
        for target in ('landmarks.tip.z', 'features.fastener.width'):
            self.assertEqual(good[target]['status'], 'UNKNOWN')
            self.assertIsNone(good[target]['actual'])
        self.assertEqual(good['overall.length']['provenance']['objects'], [obj.name for obj in objects])
        # Independently inspect the scene's transformed vertices in physical metres.
        coords = [obj.matrix_world @ v.co for obj in objects for v in obj.data.vertices]
        measured_m = [(max(v[i] for v in coords) - min(v[i] for v in coords)) * unit_scale for i in range(3)]
        for measured, expected in zip(measured_m, (1.6, 0.64, 0.48)):
            self.assertAlmostEqual(measured, expected, places=5)
        for invalid in ([], [slab, slab]):
            with self.assertRaises(ValueError):
                assert_reference(spec, invalid, origin_world_bu=origin, tolerance=tolerance)
        slab.scale.x = 1.25  # wrong actual geometry; spec and expected values unchanged
        wrong = assert_reference(spec, objects, origin_world_bu=origin, tolerance=tolerance, landmarks=landmarks)
        self.assertEqual(wrong['overall.length']['status'], 'FAIL')
        self.assertEqual(wrong['landmarks.front.x']['status'], 'FAIL')
        self.assertAlmostEqual(wrong['overall.length']['actual'], 1250, places=2)
        self.assertEqual(wrong['features.fastener.width']['status'], 'UNKNOWN')

    def test_mapped_marker_positions_on_multiple_parts(self):
        # Two independent marker endpoints lie inside the bounds of a mounting plate.
        data = fixture()
        data['owner_length_m'] = {'value': 1.0, 'evidence': ['synthetic overall length']}
        data['observations'] = [
            observation('length', 'overall.length', 1000, unit='normalized'),
            observation('width', 'overall.width', 400, unit='normalized'),
            observation('height', 'overall.height', 200, unit='normalized'),
            observation('first_x', 'landmarks.first.x', 200, unit='normalized'),
            observation('first_y', 'landmarks.first.y', 100, unit='normalized'),
            observation('second_x', 'landmarks.second.x', 700, unit='normalized'),
            observation('second_y', 'landmarks.second.y', 300, unit='normalized'),
            observation('unmapped', 'landmarks.other.x', 500, unit='normalized'),
            observation('ambiguous', 'landmarks.ambiguous.z', None, unit='normalized',
                        status='unresolved', confidence=0),
            observation('spacing', 'features.marker_spacing.width', 500, unit='normalized'),
        ]
        spec = build_spec(data)
        scene = bpy.context.scene
        scene.unit_settings.scale_length = 0.1
        origin = (3.0, -2.0, 4.0)
        self.obj.location = (8, -4, 5)
        self.obj.scale = (10, 4, 2)

        def marker(name, location):
            mesh = bpy.data.meshes.new(name + 'Mesh')
            mesh.from_pydata([(0, 0, 0), (1, 0, 0)], [(0, 1)], [])
            mesh.update()
            obj = bpy.data.objects.new(name, mesh)
            bpy.context.collection.objects.link(obj)
            obj.location = location
            return obj

        first = marker('FirstMarker', (5, -3.5, 5))
        first.rotation_euler.z = math.pi / 2
        first.scale = (0.5, 1, 1)
        second = marker('SecondMarker', (10, -5, 5))
        objects = [self.obj, first, second]
        mappings = {'landmarks.first.x': (first, 1), 'landmarks.first.y': (first, 1),
                    'landmarks.second.x': (second, 0), 'landmarks.second.y': (second, 0)}

        def check(mapping=mappings):
            return assert_reference(spec, objects, origin_world_bu=origin,
                                    tolerance=self.tol, landmarks=mapping)

        bpy.context.view_layer.update()
        point_a = first.matrix_world @ first.data.vertices[1].co
        point_b = second.matrix_world @ second.data.vertices[0].co
        self.assertAlmostEqual(point_a.x, 5, places=5)
        self.assertAlmostEqual(point_a.y, -3, places=5)
        self.assertAlmostEqual(point_b.x, 10, places=5)
        self.assertAlmostEqual(point_b.y, -5, places=5)
        self.assertAlmostEqual((point_b.x - point_a.x) * scene.unit_settings.scale_length, 0.5, places=5)
        good = check()
        for target in ('overall.length', 'overall.width', 'overall.height',
                       'landmarks.first.x', 'landmarks.first.y', 'landmarks.second.x', 'landmarks.second.y'):
            self.assertEqual(good[target]['status'], 'PASS', target)
        for target in ('landmarks.other.x', 'landmarks.ambiguous.z', 'features.marker_spacing.width'):
            self.assertEqual(good[target]['status'], 'UNKNOWN', target)
            self.assertIsNone(good[target]['actual'])
        self.assertIn('base mesh', good['landmarks.first.x']['provenance']['geometry'])

        second.location.x += 0.5
        bad = check()
        shifted = second.matrix_world @ second.data.vertices[0].co
        self.assertAlmostEqual((shifted.x - point_a.x) * scene.unit_settings.scale_length, 0.55, places=5)
        self.assertEqual(bad['landmarks.second.x']['status'], 'FAIL')
        self.assertAlmostEqual(bad['landmarks.second.x']['actual'], 750, places=3)
        for target in ('overall.length', 'overall.width', 'overall.height', 'landmarks.first.x', 'landmarks.second.y'):
            self.assertEqual(bad[target]['status'], 'PASS', target)
        self.assertEqual(bad['features.marker_spacing.width']['status'], 'UNKNOWN')

        # Index 1 existed when mapped, but no longer exists after the mesh changes.
        first.data.clear_geometry()
        first.data.from_pydata([(0, 0, 0)], [], [])
        first.data.update()
        stale = check()
        self.assertEqual(stale['landmarks.first.x']['status'], 'UNKNOWN')
        self.assertIn('unavailable', stale['landmarks.first.x']['reason'])
        outsider = marker('UnprovidedMarker', (0, 0, 0))
        with self.assertRaises(ValueError):
            check({'landmarks.first.x': (outsider, 0)})

    def test_rotated_curved_assembly_world_measurements(self):
        # Independently authored world-axis bounds in metres: 0.4 x 0.3 x 0.2.
        data = fixture()
        data['reference']['id'] = 'synthetic-curved-assembly'
        data['owner_length_m'] = {'value': 0.4, 'evidence': ['synthetic overall length']}
        data['observations'] = [
            observation('length', 'overall.length', 1000, unit='normalized'),
            observation('width', 'overall.width', 750, unit='normalized'),
            observation('height', 'overall.height', 500, unit='normalized'),
            observation('front', 'landmarks.front.x', 1000, unit='normalized'),
            observation('side', 'landmarks.side.y', 750, unit='normalized'),
            observation('tip', 'landmarks.tip.z', None, unit='normalized', status='unresolved'),
            observation('detail', 'features.detail.width', 50, unit='normalized'),
        ]
        spec = build_spec(data)
        bpy.context.scene.unit_settings.scale_length = 0.1
        origin = (2.5, -1.5, 4.0)
        tolerance = {'absolute_normalized': 0.01, 'relative': 0}
        with guard('curved-assembly', checkpoint='none') as build_guard:
            bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=1, depth=2, location=(4, -3, 5))
            curved = bpy.context.object
            curved.scale = (2, 1, 1)
            curved.rotation_euler.z = math.pi / 4
            bpy.ops.mesh.primitive_cube_add(size=1, location=(6, -3, 5))
            end = bpy.context.object
            end.scale = (0.5, 1, 0.5)
            end.rotation_euler.z = math.pi / 2
        report = json.loads(build_guard.report())
        self.assertTrue(report['ok'])
        self.assertTrue(report['observation_complete'])
        self.assertTrue(report['truncated']['output_complete'])
        bpy.context.view_layer.update()
        objects = [curved, end]
        coords = [obj.matrix_world @ vertex.co for obj in objects for vertex in obj.data.vertices]
        for axis, expected in enumerate((0.4, 0.3, 0.2)):
            actual = (max(v[axis] for v in coords) - min(v[axis] for v in coords)) * 0.1
            self.assertAlmostEqual(actual, expected, places=6)
        front = max(end.data.vertices, key=lambda v: (end.matrix_world @ v.co).x).index
        side = min(curved.data.vertices, key=lambda v: (curved.matrix_world @ v.co).y).index
        self.assertAlmostEqual((end.matrix_world @ end.data.vertices[front].co).x, 6.5, places=6)
        self.assertAlmostEqual((curved.matrix_world @ curved.data.vertices[side].co).y, -4.5, places=6)
        landmarks = {'landmarks.front.x': (end, front), 'landmarks.side.y': (curved, side)}

        def check(selected, origin_bu=origin):
            return assert_reference(spec, selected, origin_world_bu=origin_bu,
                                    tolerance=tolerance, landmarks=landmarks if end in selected else None)

        good = check(objects)
        for target in ('overall.length', 'overall.width', 'overall.height',
                       'landmarks.front.x', 'landmarks.side.y'):
            self.assertEqual(good[target]['status'], 'PASS', target)
        for target in ('landmarks.tip.z', 'features.detail.width'):
            self.assertEqual(good[target]['status'], 'UNKNOWN')
            self.assertIsNone(good[target]['actual'])
        self.assertEqual(good['overall.length']['provenance']['objects'], [obj.name for obj in objects])
        self.assertEqual(check([curved])['overall.length']['status'], 'FAIL')
        wrong_origin = check(objects, (0, 0, 0))
        self.assertEqual(wrong_origin['overall.length']['status'], 'PASS')
        self.assertEqual(wrong_origin['landmarks.side.y']['status'], 'FAIL')
        end.location.x += 0.5
        wrong = check(objects)
        bpy.context.view_layer.update()
        distorted = [obj.matrix_world @ vertex.co for obj in objects for vertex in obj.data.vertices]
        self.assertAlmostEqual((max(v.x for v in distorted) - min(v.x for v in distorted)) * 0.1,
                               0.45, places=6)
        self.assertEqual(wrong['overall.length']['status'], 'FAIL')
        self.assertEqual(wrong['landmarks.front.x']['status'], 'FAIL')
        self.assertEqual(wrong['landmarks.side.y']['status'], 'PASS')
        self.assertEqual(wrong['landmarks.tip.z']['status'], 'UNKNOWN')

    def test_owner_scale_s7_build_and_independent_scene_checks(self):
        # The same spec and declared properties accompany correct and wrong builds.
        # Only world-space geometry can distinguish them.
        for owner_length in (1.2, 1.237):
            for scene_scale in (1.0, 0.1):
                for mistake in ('none', 'omitted', 'double'):
                    with self.subTest(owner_length=owner_length, scene_scale=scene_scale, mistake=mistake):
                        bpy.ops.wm.read_factory_settings(use_empty=True)
                        bpy.context.scene.unit_settings.scale_length = scene_scale
                        data = fixture()
                        data['owner_length_m'] = {'value': owner_length, 'evidence': ['owner supplied exact length']}
                        data['observations'] += [
                            observation('owner_length', 'overall.length', owner_length, view=None, unit='m'),
                            observation('width_alternative', 'overall.width', 400, view='plan'),
                            observation('height_unknown', 'overall.height', None, unit='normalized', status='unresolved'),
                            observation('side', 'landmarks.side.y', 250, unit='normalized'),
                            observation('tip_unknown', 'landmarks.tip.z', None, unit='normalized', status='unresolved'),
                        ]
                        data['choices'] = {'overall.width': {'observation': 'width', 'rationale': 'provisional view'}}
                        spec = build_spec(data)
                        self.assertEqual(spec['physical_scale']['owner_length_m'], data['owner_length_m'])
                        self.assertAlmostEqual(spec['physical_scale']['metres_per_normalized_unit'], owner_length / 1000)
                        self.assertEqual(spec['measurements']['overall.length']['value'], 1000)
                        origin = (3, -2, 4)
                        meters_per_normalized = spec['physical_scale']['metres_per_normalized_unit']
                        # Deliberately emulate two faulty scripts while leaving the spec intact.
                        if mistake == 'omitted':
                            factor = 1 / scene_scale
                        elif mistake == 'double':
                            factor = meters_per_normalized * owner_length / scene_scale
                        else:
                            factor = meters_per_normalized / scene_scale
                        dims = [spec['measurements']['overall.' + k]['value'] * factor for k in ('length', 'width', 'height')]
                        with guard('reference-scale', checkpoint='none') as build_guard:
                            bpy.ops.mesh.primitive_cube_add(size=1, location=(origin[0] + dims[0] / 2,
                                origin[1] - dims[1] / 2, origin[2] + dims[2] / 2))
                            obj = bpy.context.object
                            obj.scale = dims
                            obj['declared_owner_length_m'] = owner_length
                        self.assertTrue(json.loads(build_guard.report())['ok'])
                        bpy.context.view_layer.update()
                        vertices = [obj.matrix_world @ v.co for v in obj.data.vertices]
                        measured_m = (max(v.x for v in vertices) - min(v.x for v in vertices)) * bpy.context.scene.unit_settings.scale_length
                        front = next(v.index for v in obj.data.vertices if v.co.x > 0)
                        side = next(v.index for v in obj.data.vertices if v.co.y < 0)
                        results = assert_reference(spec, [obj], origin_world_bu=origin,
                            tolerance={'absolute_normalized': 0.01, 'relative': 0},
                            landmarks={'landmarks.front.x': (obj, front), 'landmarks.side.y': (obj, side)})
                        length = results['overall.length']
                        self.assertEqual(length['provenance']['reference'], data['reference']['id'])
                        self.assertEqual(set(length['provenance']['observations']), {'length', 'owner_length'})
                        self.assertEqual(obj['declared_owner_length_m'], owner_length)
                        if mistake == 'none':
                            self.assertAlmostEqual(measured_m, owner_length, places=5)
                            self.assertEqual(length['status'], 'PASS')
                            self.assertEqual(results['landmarks.front.x']['status'], 'PASS')
                            self.assertEqual(results['landmarks.side.y']['status'], 'PASS')
                            wrong_origin = assert_reference(spec, [obj], origin_world_bu=(0, 0, 0),
                                tolerance={'absolute_normalized': 0.01, 'relative': 0},
                                landmarks={'landmarks.front.x': (obj, front)})
                            self.assertEqual(wrong_origin['landmarks.front.x']['status'], 'FAIL')
                        else:
                            self.assertNotAlmostEqual(measured_m, owner_length, places=3)
                            self.assertEqual(length['status'], 'FAIL')
                            self.assertGreater(length['absolute_error'], length['tolerance']['absolute_normalized'])
                        self.assertEqual(results['overall.width']['status'], 'UNKNOWN')
                        self.assertEqual(results['overall.height']['status'], 'UNKNOWN')
                        self.assertEqual(results['landmarks.tip.z']['status'], 'UNKNOWN')
                        self.assertTrue(spec['measurements']['overall.width']['provisional'])
                        self.assertIsNone(next(o for o in spec['observations'] if o['id'] == 'height_unknown')['value'])

    def test_edit_mode_rejected(self):
        bpy.ops.object.mode_set(mode='EDIT')
        try:
            with self.assertRaises(ValueError): self.check()
        finally:
            bpy.ops.object.mode_set(mode='OBJECT')

    def test_malformed_or_unsupported_specs(self):
        for mutate in (lambda s: s.update(version=True),
                       lambda s: s.update(schema='other'),
                       lambda s: s['physical_scale'].update(metres_per_normalized_unit=0.5),
                       lambda s: s['measurements']['overall.length'].update(provisional=1),
                       lambda s: s['tolerance'].update(relative=float('nan'))):
            spec = deepcopy(self.spec)
            mutate(spec)
            with self.assertRaises(ValueError):
                assert_reference(spec, [self.obj], origin_world_bu=(0, 0, 0), tolerance=self.tol)

    def test_feature_mappings_bound_landmarks_and_aliases(self):
        data = fixture()
        data['observations'] += [
            observation('leg_rear', 'landmarks.front_leg_rear.x', 360),
            observation('leg_front', 'landmarks.front_leg_front.x', 400),
            observation('leg_w', 'features.leg.width', 40),
            observation('top_under', 'landmarks.top_underside.z', 60),
            observation('door_w', 'features.door.width', 80),
            observation('side_max', 'landmarks.starboard.y', 100, view='plan'),
        ]
        data['target_semantics'] = {
            'features.leg.width': {
                'kind': 'span', 'axis': 'X',
                'description': 'Fore-aft leg thickness',
                'aliases': ['features.front_leg.length'],
                'endpoints': ['landmarks.front_leg_rear.x', 'landmarks.front_leg_front.x'],
            },
            'landmarks.top_underside.z': {
                'kind': 'coordinate', 'axis': 'Z',
                'description': 'Underside of top slab',
                'aliases': ['landmarks.underside.z'],
            },
            'features.door.width': {
                'kind': 'span', 'axis': 'X',
                'description': 'Door opening width along X',
                'aliases': ['features.door.length'],
            },
        }
        spec = build_spec(data)
        # Create a front leg object spanning canonical X=900..1000 (8.1..9.0 m) and a top slab Z=1.35..1.80 m
        bpy.ops.mesh.primitive_cube_add(size=1, location=(8.55, 0.0, 0.675))
        leg = bpy.context.object
        leg.name = 'FrontLeg'
        leg.scale = (0.9, 0.45, 1.35)
        bpy.ops.mesh.primitive_cube_add(size=1, location=(4.5, 0.0, 1.575))
        top = bpy.context.object
        top.name = 'TableTop'
        top.scale = (9.0, 2.25, 0.45)
        bpy.context.view_layer.update()
        v_min_x = next(v.index for v in top.data.vertices if v.co.x < 0 and v.co.y < 0 and v.co.z < 0)
        v_max_x = next(v.index for v in top.data.vertices if v.co.x > 0 and v.co.y < 0 and v.co.z < 0)
        results = assert_reference(
            spec, [top, leg], origin_world_bu=(0, 0, 0), tolerance=self.tol,
            landmarks={
                'landmarks.front.x': {'object': top, 'bound': 'max'},
                'landmarks.front_leg_rear.x': {'object': leg, 'bound': 'min'},
                'landmarks.front_leg_front.x': {'object': leg, 'bound': 'max'},
                'landmarks.underside.z': {'object': top, 'bound': 'min'},
                'landmarks.starboard.y': {'objects': [top, leg], 'bound': 'max'},
            },
            features={
                'features.front_leg.length': {'object': leg, 'axis': 'X'},
                'features.door.length': {'vertices': [(top, v_min_x), (top, v_max_x)], 'axis': 'X'},
            },
        )
        for target in ('overall.length', 'overall.width', 'overall.height',
                       'landmarks.front.x', 'landmarks.front_leg_rear.x',
                       'landmarks.front_leg_front.x', 'landmarks.top_underside.z',
                       'landmarks.starboard.y', 'features.leg.width'):
            self.assertEqual(results[target]['status'], 'PASS', target)
        # Vertex span across entire 9 m top is 1000 normalized units vs expected 200 for door.width -> FAIL
        self.assertEqual(results['features.door.width']['status'], 'FAIL')
        self.assertAlmostEqual(results['features.door.width']['actual'], 1000.0, places=3)
        self.assertEqual(results['features.leg.width']['provenance']['feature_mapping']['kind'], 'object_span')
        self.assertEqual(results['features.leg.width']['provenance']['target_semantics']['axis'], 'X')
        summary = summarize_reference_verification(spec, results, include_aliases=True)
        self.assertEqual(summary['coverage']['unmapped_targets'], [])
        self.assertAlmostEqual(summary['measurements_normalized']['landmarks.underside.z'], 150.0, places=3)
        self.assertAlmostEqual(summary['measurements_normalized']['features.front_leg.length'], 100.0, places=3)

        # Invalid landmark/feature mappings raise ValueError.
        for bad_kw in (
            {'landmarks': {'landmarks.front.x': {'object': top, 'bound': 'middle'}}},
            {'landmarks': {'overall.length': {'object': top, 'bound': 'max'}}},
            {'features': {'overall.length': {'object': top, 'axis': 'X'}}},
            {'features': {'features.leg.width': {'object': leg, 'axis': 'W'}}},
            {'features': {'features.leg.width': {'vertices': [(leg, 0)], 'axis': 'X'}}},
        ):
            with self.subTest(bad_kw=str(bad_kw)), self.assertRaises(ValueError):
                assert_reference(spec, [top, leg], origin_world_bu=(0, 0, 0), tolerance=self.tol, **bad_kw)

    def test_s2_hidden_wheel_topology_alternatives_and_interpenetration(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        data = {
            'schema': 'aiball3d.reference_observations', 'version': 1, 'object_class': 'vehicle',
            'reference': {'id': 's2-car-fixture', 'layout': 'profile, plan and front views'},
            'views': [
                {'id': 'profile', 'kind': 'PROFILE', 'projection': 'orthographic',
                 'location': 'top-left', 'orientation': 'right +X, up +Z',
                 'length_source': 400, 'evidence': ['rear x=0, front x=400 px']},
                {'id': 'plan', 'kind': 'PLAN', 'projection': 'orthographic',
                 'location': 'bottom-left', 'orientation': 'right +X, down +Y',
                 'length_source': 400, 'evidence': ['rear x=0, front x=400 px']},
                {'id': 'front', 'kind': 'FRONT', 'projection': 'orthographic',
                 'location': 'top-right', 'orientation': 'left +Y, up +Z',
                 'length_source': 400, 'evidence': ['shared 180 px width in plan and front']},
            ],
            'owner_length_m': {'value': 4.0, 'evidence': ['owner 4.0 m vehicle length']},
            'tolerance': {'absolute_normalized': 5, 'relative': 0.02},
            'target_semantics': {
                'features.wheel.width': {
                    'kind': 'span', 'axis': 'Y',
                    'description': 'Transverse wheel span in front view',
                    'aliases': ['features.wheel.thickness'],
                }
            },
            'hidden_topology': [
                {
                    'id': 'wheel_topology',
                    'feature': 'underbody_wheels',
                    'status': 'ambiguous',
                    'targets': ['features.wheel.width'],
                    'selected_option': None,
                    'rationale': None,
                    'options': [
                        {'id': 'four_split_outer_wheels', 'status': 'inferred', 'confidence': 0.55,
                         'description': 'Four split outer wheels with open centre underbody',
                         'evidence': ['outer wheel faces at |y|=225; inner gap assumed from vehicle class']},
                        {'id': 'full_width_axle_blocks', 'status': 'ambiguous', 'confidence': 0.45,
                         'description': 'Continuous full-width axle blocks across y=-225..225',
                         'evidence': ['front lower silhouette filled across y=-225..225 below body']},
                    ],
                }
            ],
            'observations': [
                observation('len', 'overall.length', 400),
                observation('wid', 'overall.width', 180, view='plan'),
                observation('hgt', 'overall.height', 120),
                observation('body_bot', 'landmarks.body_bottom.z', 30),
                observation('wheel_w', 'features.wheel.width', 20, view='front',
                            status='inferred', confidence=0.55),
            ],
        }
        unresolved_spec = build_spec(data)
        # Build body (z=0.3..1.2 m, y=-0.7..0.7 m) and split outer wheel (y=0.7..0.9 m -> Blender y=-0.9..-0.7 m)
        bpy.ops.mesh.primitive_cube_add(size=1, location=(2.0, 0.0, 0.75))
        body = bpy.context.object
        body.name = 'CarBody'
        body.scale = (4.0, 1.4, 0.9)
        bpy.ops.mesh.primitive_cube_add(size=1, location=(0.8, -0.8, 0.25))
        wheel_r = bpy.context.object
        wheel_r.name = 'Wheel_FR'
        wheel_r.scale = (0.8, 0.2, 0.5)
        bpy.ops.mesh.primitive_cube_add(size=1, location=(0.8, 0.8, 0.25))
        wheel_l = bpy.context.object
        wheel_l.name = 'Wheel_FL'
        wheel_l.scale = (0.8, 0.2, 0.5)
        bpy.context.view_layer.update()

        # 1. With selected_option=None, assertion returns UNKNOWN
        unresolved_res = assert_reference(
            unresolved_spec, [body, wheel_r, wheel_l], origin_world_bu=(0, 0, 0), tolerance=self.tol,
            landmarks={'landmarks.body_bottom.z': {'object': body, 'bound': 'min'}},
            features={'features.wheel.width': {'object': wheel_r, 'axis': 'Y'}},
        )
        self.assertEqual(unresolved_res['features.wheel.width']['status'], 'UNKNOWN')
        self.assertEqual(unresolved_res['features.wheel.width']['reason'],
                         'reference unresolved, conflicting, provisional or affected by an issue')
        self.assertIsNone(unresolved_res['features.wheel.width']['actual'])

        # 2. Selecting four_split_outer_wheels verifies the split wheel and records hidden_topology provenance
        data['hidden_topology'][0]['status'] = 'inferred'
        data['hidden_topology'][0]['selected_option'] = 'four_split_outer_wheels'
        data['hidden_topology'][0]['rationale'] = 'Provisional split outer wheel build'
        selected_spec = build_spec(data)
        selected_res = assert_reference(
            selected_spec, [body, wheel_r, wheel_l], origin_world_bu=(0, 0, 0), tolerance=self.tol,
            landmarks={'landmarks.body_bottom.z': {'object': body, 'bound': 'min'}},
            features={'features.wheel.width': {'object': wheel_r, 'axis': 'Y'}},
        )
        self.assertEqual(selected_res['features.wheel.width']['status'], 'PASS')
        self.assertEqual(
            selected_res['features.wheel.width']['provenance']['hidden_topology'],
            ['wheel_topology'],
        )
        # Non-overlapping split wheels have no surface intersections when separated by a small clearance
        wheel_r.location.y = -0.81
        wheel_l.location.y = 0.81
        bpy.context.view_layer.update()
        clean_audit = json.loads(mesh_audit([body, wheel_r, wheel_l], evaluated=False, checks=('interpenetration',)))
        self.assertTrue(clean_audit['ok'])
        self.assertEqual(clean_audit['summary']['status'], 'no_issues_found')

        # 3. Full-width axle block (y=-0.9..0.9 m, z=0..0.55 m) intersecting body (z=0.3..1.2 m) is caught by T2 and assertion
        wheel_r.location.y = 0.0
        wheel_r.scale.y = 1.8
        bpy.context.view_layer.update()
        overlap_audit = json.loads(mesh_audit([body, wheel_r], evaluated=False, checks=('interpenetration',)))
        self.assertTrue(overlap_audit['ok'])
        self.assertIn('surface_intersection', json.dumps(overlap_audit['data']['objects']))
        block_res = assert_reference(
            selected_spec, [body, wheel_r], origin_world_bu=(0, 0, 0), tolerance=self.tol,
            landmarks={'landmarks.body_bottom.z': {'object': body, 'bound': 'min'}},
            features={'features.wheel.width': {'object': wheel_r, 'axis': 'Y'}},
        )
        self.assertEqual(block_res['features.wheel.width']['status'], 'FAIL')
        self.assertAlmostEqual(block_res['features.wheel.width']['actual'], 450.0, places=3)

    def test_t8_section_features_and_independent_reference_sections(self):
        from tests.test_lines_scan import synthetic_section_loft
        from tests.blender_spatial_adapter import mesh_object
        from aiball3d.reference_assertions import compare_reference_sections

        verts, faces, _xs, _widths = synthetic_section_loft()
        boat = mesh_object('BoatHullRef', verts, faces)
        bpy.context.view_layer.update()

        data = fixture()
        data['object_class'] = 'prop'
        data['owner_length_m'] = {'value': 5.0, 'evidence': ['5 m synthetic loft']}
        data['views'][0]['length_source'] = 500
        data['views'][1]['length_source'] = 500
        data['tolerance'] = {'absolute_normalized': 4.0, 'relative': 0.004}
        data['observations'] = [
            observation('len', 'overall.length', 500.0, view='plan'),
            observation('wid', 'overall.width', 225.0, view='plan'),
            observation('hei', 'overall.height', 100.0, view='profile'),
            observation('s0_x', 'landmarks.s0.x', 0.0, view='profile'),
            observation('s1_x', 'landmarks.s1.x', 250.0, view='profile'),
            observation('s2_x', 'landmarks.s2.x', 450.0, view='profile'),
            observation('s3_x', 'landmarks.s3.x', 500.0, view='profile'),
            observation('s0_w', 'features.s0.width', 100.0, view='plan'),
            observation('s1_w', 'features.s1.width', 225.0, view='plan'),
            observation('s2_w', 'features.s2.width', 125.0, view='plan'),
            observation('s3_w', 'features.s3.width', 50.0, view='plan'),
            observation('x1_x', 'landmarks.x1.x', 100.0, view='profile'),
            observation('x1_w', 'features.x1.width', 150.0, view='plan'),
        ]
        spec = build_spec(data)

        landmarks_map = {
            'landmarks.s0.x': {'object': boat, 'bound': 'min'},
            'landmarks.s1.x': (boat, 5),
            'landmarks.s2.x': (boat, 10),
            'landmarks.s3.x': {'object': boat, 'bound': 'max'},
            'landmarks.x1.x': {'object': boat, 'bound': 'min'},
        }
        features_map = {
            'features.s0.width': {'object': boat, 'vertices': (2, 3), 'axis': 'Y'},
            'features.s1.width': {'object': boat, 'vertices': (7, 8), 'axis': 'Y'},
            'features.s2.width': {'object': boat, 'vertices': (12, 13), 'axis': 'Y'},
            'features.s3.width': {'object': boat, 'vertices': (17, 18), 'axis': 'Y'},
            'features.x1.width': {
                'kind': 'section',
                'object': boat,
                'station_target': 'landmarks.x1.x',
                'axis': 'X',
                'width_axis': 'Y',
            },
        }
        res_base = assert_reference(
            spec, [boat], origin_world_bu=(0, 0, 0), tolerance=spec['tolerance'],
            landmarks=landmarks_map, features=features_map,
        )
        self.assertEqual(res_base['features.x1.width']['status'], 'PASS', res_base['features.x1.width'])
        self.assertEqual(res_base['features.x1.width']['provenance']['measurement'], 'lines_scan_section_span')
        self.assertEqual(
            res_base['features.x1.width']['provenance']['section_diagnostic']['category'],
            'valid_concave_section',
        )

        # Cached vs refreshed evaluated geometry for section features.
        mod = boat.modifiers.new('Stretch', 'SIMPLE_DEFORM')
        mod.deform_method = 'STRETCH'
        mod.factor = 0.0
        bpy.context.view_layer.update()
        features_cached = dict(features_map, **{
            'features.x1.width': dict(features_map['features.x1.width'], evaluated=True, refresh=False),
        })
        res_cached = assert_reference(
            spec, [boat], origin_world_bu=(0, 0, 0), tolerance=spec['tolerance'],
            landmarks=landmarks_map, features=features_cached,
        )
        self.assertEqual(res_cached['features.x1.width']['status'], 'UNKNOWN')
        self.assertEqual(
            res_cached['features.x1.width']['reason'],
            'evaluated geometry freshness unverified; use refresh=True',
        )
        self.assertIsNotNone(res_cached['features.x1.width']['actual'])

        features_refreshed = dict(features_map, **{
            'features.x1.width': dict(features_map['features.x1.width'], evaluated=True, refresh=True),
        })
        res_refreshed = assert_reference(
            spec, [boat], origin_world_bu=(0, 0, 0), tolerance=spec['tolerance'],
            landmarks=landmarks_map, features=features_refreshed,
        )
        self.assertEqual(res_refreshed['features.x1.width']['status'], 'PASS')

        # Four-station synthetic section comparison via compare_reference_sections.
        sec_report = compare_reference_sections(
            spec,
            boat,
            [
                {'position': 1.0, 'interpolate': {
                    'from_target': 'features.s0.width', 'to_target': 'features.s1.width',
                    'from_station_target': 'landmarks.s0.x', 'to_station_target': 'landmarks.s1.x',
                }},
                {'position': 2.0, 'interpolate': {
                    'from_target': 'features.s0.width', 'to_target': 'features.s1.width',
                    'from_station_target': 'landmarks.s0.x', 'to_station_target': 'landmarks.s1.x',
                }},
                {'position': 3.0, 'interpolate': {
                    'from_target': 'features.s1.width', 'to_target': 'features.s2.width',
                    'from_station_target': 'landmarks.s1.x', 'to_station_target': 'landmarks.s2.x',
                }},
                {'position': 4.0, 'interpolate': {
                    'from_target': 'features.s1.width', 'to_target': 'features.s2.width',
                    'from_station_target': 'landmarks.s1.x', 'to_station_target': 'landmarks.s2.x',
                }},
            ],
            axis='X',
            width_axis='Y',
            space='WORLD',
            evaluated=False,
        )
        self.assertEqual(sec_report['summary']['passed_sections'], 4, sec_report)
        self.assertEqual(sec_report['summary']['unknown_sections'], 0)
        summary = summarize_reference_verification(spec, res_base, section_comparisons=sec_report)
        self.assertEqual(summary['section_comparisons']['summary']['passed_sections'], 4)
        self.assertFalse(summary['section_comparisons']['summary']['whole_shape_certified'])


if __name__ == '__main__':
    unittest.main()


