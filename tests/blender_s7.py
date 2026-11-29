# SPDX-License-Identifier: GPL-3.0-or-later
"""Disposable Blender 5.2 LTS / 5.3 S7 integration tests."""
import ast
import inspect
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy
from examples import build_desk_lamp as lamp
from examples import reference_assertion_demo as reference_demo
from aiball3d.api_probe import api_probe
from aiball3d.run_guard import guard
from aiball3d.scene_digest import scene_digest
from aiball3d.mesh_audit import mesh_audit
from aiball3d.in_session_capture import capture_scene_views


class S7Tests(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def test_build_rerun_and_inspection(self):
        self.assertTrue(json.loads(api_probe('bpy.types.BevelModifier.width'))['ok'])
        with guard('lamp') as g:
            collection = lamp.build()
        self.assertTrue(json.loads(g.report())['ok'])
        self.assertEqual({o.name for o in collection.objects},
                         {'Lamp_Base', 'Lamp_Support', 'Lamp_Arm', 'Lamp_Head'})
        base = bpy.data.objects['Lamp_Base']
        for actual, expected in zip(base.dimensions, (0.4, 0.3, 0.06)):
            self.assertAlmostEqual(actual, expected, places=5)
        digest = json.loads(scene_digest(root='Lamp_Base', depth=0, fields=('name', 'source')))
        self.assertIn('unverified', json.dumps(digest))
        self.assertIn('examples/build_desk_lamp.py', json.dumps(digest))
        audit = json.loads(mesh_audit(objects=[base], evaluated=False, checks=['dimensions']))
        self.assertTrue(audit['ok'])
        self.assertIn('dimensions', json.dumps(audit))
        bpy.context.view_layer.update()
        evaluated = base.evaluated_get(bpy.context.view_layer.depsgraph).to_mesh()
        try:
            self.assertGreater(len(evaluated.vertices), len(base.data.vertices))
        finally:
            base.evaluated_get(bpy.context.view_layer.depsgraph).to_mesh_clear()
        with tempfile.TemporaryDirectory() as out:
            capture = json.loads(capture_scene_views([base], out_dir=out, views=('top',), size=64))
            self.assertTrue(Path(capture['views']['top']['path']).is_file())
            self.assertIn('calibration', capture['views']['top'])
        lamp.build()
        self.assertEqual(len(bpy.data.collections[lamp.COLLECTION].objects), 4)
        self.assertEqual(len(bpy.data.objects), 4)
        self.assertEqual(len(bpy.data.meshes), 4)

    def test_source_tags_identify_each_creation_line(self):
        collection = lamp.build()
        source = Path(lamp.__file__).read_text()
        calls = [n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Name) and n.func.id == 'tag']
        expected = {n.args[0].args[1].value: n.lineno for n in calls}
        self.assertEqual(len(expected), 4)
        self.assertEqual(len(set(expected.values())), 4)
        for obj in collection.objects:
            self.assertEqual(obj['aiball3d_source_script'], lamp.SOURCE)
            self.assertEqual(obj['aiball3d_source_function'], 'build')
            self.assertEqual(obj['aiball3d_source_line'], expected[obj.name])
            self.assertIn('tag(make_box', source.splitlines()[expected[obj.name] - 1])

    def test_tag_captures_immediate_qualified_caller(self):
        obj = bpy.data.objects.new('Tagged', None)
        line = inspect.currentframe().f_lineno + 1
        self.assertIs(lamp.tag(obj), obj)
        self.assertEqual(obj['aiball3d_source_line'], line)
        self.assertEqual(obj['aiball3d_source_function'],
                         'S7Tests.test_tag_captures_immediate_qualified_caller')

    def test_reference_assertion_example_checks_geometry_and_cleans_up(self):
        foreign = bpy.data.objects.new('Unrelated', None)
        bpy.context.scene.collection.objects.link(foreign)
        result = reference_demo.demonstration()
        self.assertTrue(result['build_guard']['observation_complete'])
        for label, expected in (('matching', 'PASS'), ('altered', 'FAIL')):
            report = result[label]
            self.assertEqual(report['overall.length']['status'], expected)
            self.assertEqual(report['landmarks.tip.z']['status'], 'UNKNOWN')
            self.assertEqual(report['features.part.width']['status'], 'UNKNOWN')
            self.assertEqual(report['overall.length']['provenance']['reference'], 'synthetic-demo')
            self.assertEqual(report['overall.length']['provenance']['observations'], ['length'])
            self.assertIsNotNone(report['overall.length']['actual'])
        self.assertAlmostEqual(result['matching']['overall.length']['actual'], 1000, places=3)
        self.assertAlmostEqual(result['altered']['overall.length']['actual'], 1250, places=3)
        self.assertEqual(list(bpy.context.scene.objects), [foreign])

    def test_reference_example_refuses_modifier_and_shape_keys(self):
        obj = lamp.build().objects['Lamp_Base']  # the lamp has a bevel modifier
        with self.assertRaisesRegex(ValueError, 'without modifiers or shape keys'):
            reference_demo.check_base_mesh(None, [obj], origin_world_bu=(0, 0, 0), tolerance={})
        obj.modifiers.clear()
        obj.shape_key_add(name='Basis')
        with self.assertRaisesRegex(ValueError, 'without modifiers or shape keys'):
            reference_demo.check_base_mesh(None, [obj], origin_world_bu=(0, 0, 0), tolerance={})

    def test_s2_orthographic_demonstration_verifies_multipart_cart_and_cleans_up(self):
        foreign = bpy.data.objects.new('Unrelated', None)
        bpy.context.scene.collection.objects.link(foreign)
        result = reference_demo.s2_orthographic_demonstration()
        self.assertTrue(result['build_guard']['ok'])
        self.assertTrue(result['build_guard']['observation_complete'])
        self.assertTrue(result['mesh_audit_ok'])
        self.assertTrue(result['digest_ok'])
        summary = result['summary']
        self.assertEqual(len(summary['coverage']['passed_targets']), 8)
        self.assertEqual(summary['coverage']['failed_targets'], [])
        self.assertEqual(summary['coverage']['unknown_targets'], [])
        self.assertEqual(summary['coverage']['measured_non_scale_count'], 7)
        self.assertEqual(summary['coverage']['non_scale_targets'], 7)
        self.assertEqual(summary['coverage']['unmapped_targets'], [])
        self.assertAlmostEqual(summary['measurements_normalized']['features.cabin.width'], 400.0, places=3)
        self.assertAlmostEqual(summary['measurements_normalized']['landmarks.underside.z'], 100.0, places=3)
        self.assertEqual(
            result['assertions']['features.wheel.width']['provenance']['hidden_topology'],
            ['wheel_assembly'],
        )
        self.assertEqual(list(bpy.context.scene.objects), [foreign])

    def test_conflict_fails_before_mutation(self):
        lamp.build()
        foreign = bpy.data.objects.new('Foreign', None)
        bpy.data.collections[lamp.COLLECTION].objects.link(foreign)
        before = set(bpy.data.objects.keys())
        try:
            with guard('conflict') as g:
                lamp.build()
        except RuntimeError:
            pass
        else:
            self.fail('conflict should fail')
        self.assertFalse(json.loads(g.report())['ok'])
        self.assertEqual(before, set(bpy.data.objects.keys()))


if __name__ == '__main__':
    unittest.main()

