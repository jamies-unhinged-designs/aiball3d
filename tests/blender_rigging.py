# SPDX-License-Identifier: GPL-3.0-or-later
"""Disposable Blender 5.2 LTS / 5.3 rigging skill, Rigify workflow, and limit tests."""
from importlib.metadata import version
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy
from aiball3d._compat import is_supported_runtime
from aiball3d.anim_audit import anim_audit
from aiball3d.isolated_capture import _decode_png
from aiball3d.motion_check import motion_check
from aiball3d.run_guard import guard
from examples import rig_test_character as rtc
from tests.blender_s8 import full_snapshot


class BlenderRiggingTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.tmp = tempfile.TemporaryDirectory(prefix='aiball-rig-test-')
        self.addCleanup(self.tmp.cleanup)

    def test_official_runtime(self):
        self.assertTrue(is_supported_runtime(bpy.app.version, sys.version_info),
                        (bpy.app.version, sys.version_info[:2]))
        self.assertEqual(version('bpy'), '.'.join(map(str, bpy.app.version)))

    def test_detect_rigging_environment_and_disabled_rigify_gate(self):
        env = rtc.detect_rigging_environment()
        self.assertTrue(env['rigify_present'])
        self.assertFalse(env['rigify_enabled'])
        self.assertFalse(env['mpfb_present'])
        self.assertFalse(env['mpfb_enabled'])
        self.assertEqual(env['existing_armatures'], [])

        arm_data = bpy.data.armatures.new('ForeignArmatureData')
        arm = bpy.data.objects.new('ForeignArmature', arm_data)
        bpy.context.scene.collection.objects.link(arm)
        bpy.context.view_layer.objects.active = arm
        arm.select_set(True)
        bpy.ops.object.mode_set(mode='EDIT')
        bone = arm_data.edit_bones.new('Spine')
        bone.head, bone.tail = (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)
        bpy.ops.object.mode_set(mode='OBJECT')

        env2 = rtc.detect_rigging_environment()
        self.assertEqual(len(env2['existing_armatures']), 1)
        self.assertEqual(env2['existing_armatures'][0]['name'], 'ForeignArmature')
        self.assertEqual(env2['existing_armatures'][0]['uid'], str(arm.session_uid))
        self.assertEqual(env2['existing_armatures'][0]['bones'], 1)

        coll = rtc._ensure_owned_collection(bpy)
        src = rtc.build_procedural_humanoid(coll, remesh=False)
        with self.assertRaisesRegex(RuntimeError, 'rigify_not_enabled'):
            rtc.rig_character(src, coll, metarig_kind='basic', enable_rigify=False)

    def test_humanoid_rigify_example_workflow_and_checks(self):
        foreign_mesh = bpy.data.meshes.new('ForeignMesh')
        foreign_mesh.from_pydata([(4, 4, 0), (5, 4, 0), (5, 5, 0), (4, 5, 0)], [], [(0, 1, 2, 3)])
        foreign = bpy.data.objects.new('ForeignProp', foreign_mesh)
        bpy.context.scene.collection.objects.link(foreign)
        foreign_action = bpy.data.actions.new('ForeignAction')
        foreign_slot = foreign_action.slots.new(id_type='OBJECT', name='ForeignProp')
        foreign_strip = foreign_action.layers.new('User').strips.new(type='KEYFRAME')
        foreign_bag = foreign_strip.channelbags.new(foreign_slot)
        foreign_bag.fcurves.new('location', index=2).keyframe_points.insert(1, 0.5)
        fad = foreign.animation_data_create()
        fad.action, fad.action_slot = foreign_action, foreign_slot

        bpy.ops.object.select_all(action='DESELECT')
        foreign.select_set(True)
        bpy.context.view_layer.objects.active = foreign
        bpy.context.scene.frame_set(9, subframe=0.25)
        bpy.context.scene.camera = None

        res = rtc.demonstration(enable_rigify=True, allow_evaluation=True, out_dir=self.tmp.name)
        manifest = res['manifest']
        verification = res['verification']

        self.assertTrue(res['guard']['ok'], res['guard'])
        self.assertTrue(res['guard']['observation_complete'])
        self.assertFalse(manifest['used_proxy'])
        self.assertGreater(manifest['total_vertices'], 500)
        self.assertEqual(manifest['weighted_vertices'], manifest['total_vertices'])

        # Source unrigged mesh stays preserved and unrigged.
        src = manifest['source']
        self.assertIsNone(src.parent)
        self.assertFalse(any(m.type == 'ARMATURE' for m in src.modifiers))
        self.assertEqual(len(src.vertex_groups), 0)
        self.assertTrue(src.hide_viewport)

        # T5 tags point to exact creation tag() lines in examples/rig_test_character.py.
        source_lines = Path(rtc.__file__).read_text(encoding='utf-8').splitlines()
        for key in ('source', 'character', 'metarig', 'rig', 'aim', 'camera'):
            obj = manifest[key]
            self.assertEqual(obj['aiball3d_source_script'], rtc.SOURCE)
            line_no = obj['aiball3d_source_line']
            self.assertIn('tag(', source_lines[line_no - 1])

        self.assertTrue(verification['mesh_audit']['ok'])
        self.assertTrue(verification['mesh_audit']['summary']['observation_complete'])
        self.assertEqual(verification['mesh_audit']['summary']['severity_counts']['error'], 0)
        self.assertTrue(verification['eval_mesh_audit']['ok'])
        self.assertEqual(verification['eval_mesh_audit']['summary']['geometry'], 'evaluated_refreshed')
        self.assertEqual(verification['eval_mesh_audit']['summary']['severity_counts']['error'], 0)

        # Documented T2 rule: evaluated=False refuses rig-parented meshes with animation/drivers.
        from aiball3d.mesh_audit import mesh_audit
        rigged_base = json.loads(mesh_audit([manifest['character']], evaluated=False, allow_boundary=False))
        self.assertFalse(rigged_base['ok'])
        self.assertEqual(rigged_base['error']['type'], 'base_transform_unavailable')

        aa = verification['anim_audit']
        self.assertTrue(aa['ok'], aa)
        binding_items = [i for i in aa['data']['items'] if i['code'] == 'BINDING']
        self.assertEqual(len(binding_items), 1)
        self.assertEqual(binding_items[0]['verdict'], 'PASS')
        self.assertEqual(aa['summary']['verdict_counts']['FAIL'], 0)
        self.assertEqual(len(manifest['bag'].fcurves), 16)

        # Documented limitation: Rigify rigs exceed _animation_sampling's 256-record limit.
        mc = verification['motion_check']
        self.assertTrue(mc['ok'], mc)
        self.assertFalse(mc['summary']['observation_complete'])
        self.assertIn('dependency_limit', mc['truncated']['reasons'])
        self.assertEqual([i['verdict'] for i in mc['data']['items']], ['UNKNOWN', 'UNKNOWN', 'UNKNOWN'])
        self.assertEqual([i['observed']['samples'] for i in mc['data']['items']], [0, 0, 0])

        # Contact sheet renders Workbench tiles showing genuine pose differences.
        cs = verification['contact_sheet']
        self.assertTrue(cs['ok'], cs)
        self.assertTrue(cs['data']['saved'])
        self.assertEqual(cs['data']['completed_frames'], 4)
        out_path = Path(cs['data']['output_path'])
        self.assertTrue(out_path.is_file())
        sw, sh = cs['data']['sheet_dimensions']
        tw, th = cs['data']['tile_dimensions']
        rows = _decode_png(out_path.read_bytes(), sw, sh)
        scale = max(1, min(3, tw // 120))
        header_h = 5 * scale + 6
        pad = 2
        y_start = pad + header_h
        tiles = [
            b''.join(
                rows[y_start + dy][(pad + idx * (tw + pad)) * 4:(pad + idx * (tw + pad) + tw) * 4]
                for dy in range(th)
            )
            for idx in range(4)
        ]
        self.assertNotEqual(tiles[0], tiles[1])  # Rest vs ArmRaise
        self.assertNotEqual(tiles[0], tiles[2])  # Rest vs KneeBend
        self.assertNotEqual(tiles[0], tiles[3])  # Rest vs HeadTurn

        # Direct evaluated bone and skinned-vertex landmarks verify all 3 poses.
        lm = verification['deformed_landmarks']
        self.assertGreater(lm[10]['arm_tail_z'], lm[1]['arm_tail_z'] + 0.4)
        self.assertGreater(lm[10]['mesh_max_z'], lm[1]['mesh_max_z'] + 0.1)
        self.assertGreater(lm[20]['shin_tail_z'], lm[1]['shin_tail_z'] + 0.15)
        self.assertLess(lm[20]['mesh_min_y'], lm[1]['mesh_min_y'] - 0.1)
        self.assertGreater(lm[30]['head_axis_x'][1], 0.6)
        self.assertGreater(lm[30]['head_max_x'], lm[1]['head_max_x'] + 0.02)

        # Foreign user object, Action, camera and context preserved.
        self.assertEqual((bpy.context.scene.frame_current, bpy.context.scene.frame_subframe), (9, 0.25))
        self.assertIsNone(bpy.context.scene.camera)
        self.assertEqual(bpy.context.view_layer.objects.active, foreign)
        self.assertEqual(tuple(bpy.context.selected_objects), (foreign,))
        self.assertEqual(foreign.animation_data.action, foreign_action)
        self.assertEqual(foreign.animation_data.action_slot, foreign_slot)

    def test_remeshed_proxy_weight_transfer_fallback_binds_and_deforms(self):
        coll = rtc._ensure_owned_collection(bpy)
        src = rtc.build_procedural_humanoid(coll, remesh=False)
        info = rtc.rig_character(src, coll, metarig_kind='basic', enable_rigify=True, use_proxy_fallback=True)
        self.assertTrue(info['used_proxy'])
        self.assertTrue(info['proxy_audit']['ok'])
        self.assertEqual(info['weighted_vertices'], info['total_vertices'])
        self.assertIsNone(bpy.data.objects.get(info['character'].name + '_WeightProxy'))

        rtc.key_test_action(info['rig'])
        lm = rtc._sample_deformed_landmarks(bpy, info['rig'], info['character'])
        self.assertGreater(lm[10]['mesh_max_z'], lm[1]['mesh_max_z'] + 0.1)
        self.assertLess(lm[20]['mesh_min_y'], lm[1]['mesh_min_y'] - 0.1)
        self.assertGreater(lm[30]['head_max_x'], lm[1]['head_max_x'] + 0.02)

    def test_non_humanoid_simple_armature_motion_check_completes(self):
        import bmesh

        bm = bmesh.new()
        try:
            bmesh.ops.create_cube(bm, size=0.25)
            mesh = bpy.data.meshes.new('PropMesh')
            bm.to_mesh(mesh)
            mesh.update()
        finally:
            bm.free()

        prop = bpy.data.objects.new('MechLimb', mesh)
        prop.location = (0.0, 0.0, 0.6)
        bpy.context.scene.collection.objects.link(prop)

        arm_data = bpy.data.armatures.new('SimpleRigData')
        arm = bpy.data.objects.new('SimpleRig', arm_data)
        bpy.context.scene.collection.objects.link(arm)
        bpy.context.view_layer.objects.active = arm
        arm.select_set(True)
        bpy.ops.object.mode_set(mode='EDIT')
        root = arm_data.edit_bones.new('Root')
        root.head, root.tail = (0.0, 0.0, 0.0), (0.0, 0.0, 0.4)
        arm_bone = arm_data.edit_bones.new('Arm')
        arm_bone.head, arm_bone.tail = (0.0, 0.0, 0.4), (0.0, 0.0, 1.0)
        arm_bone.parent = root
        bpy.ops.object.mode_set(mode='OBJECT')

        bpy.ops.object.select_all(action='DESELECT')
        prop.select_set(True)
        arm.select_set(True)
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.parent_set(type='ARMATURE_AUTO')

        action = bpy.data.actions.new('SimpleRigAction')
        slot = action.slots.new(id_type='OBJECT', name=arm.name)
        bag = action.layers.new('Main').strips.new(type='KEYFRAME').channelbags.new(slot)
        ad = arm.animation_data_create()
        ad.action, ad.action_slot = action, slot
        path = arm.pose.bones['Arm'].path_from_id('rotation_quaternion')
        for idx, vals in enumerate(((1.0, 0.70710678), (0.0, 0.70710678), (0.0, 0.0), (0.0, 0.0))):
            fc = bag.fcurves.new(data_path=path, index=idx)
            fc.keyframe_points.insert(1, vals[0])
            fc.keyframe_points.insert(15, vals[1])
            fc.update()

        aa = json.loads(anim_audit([arm]))
        self.assertTrue(aa['ok'], aa)
        binding_items = [i for i in aa['data']['items'] if i['code'] == 'BINDING']
        self.assertEqual(len(binding_items), 1)
        self.assertEqual(binding_items[0]['verdict'], 'PASS')
        self.assertEqual(aa['summary']['verdict_counts']['FAIL'], 0)

        mc = json.loads(motion_check(
            [{'object': arm, 'bone': 'Arm', 'point': 'tail', 'local': None}],
            frames=[1, 8, 15],
            floor_z=0.0,
            allow_evaluation=True,
        ))
        self.assertTrue(mc['ok'], mc)
        self.assertTrue(mc['summary']['observation_complete'])
        motion_item = next(i for i in mc['data']['items'] if i['code'] == 'MOTION')
        floor_item = next(i for i in mc['data']['items'] if i['code'] == 'FLOOR')
        self.assertEqual(floor_item['verdict'], 'PASS')
        self.assertEqual(motion_item['observed']['samples'], 3)
        spans = motion_item['observed']['spans']
        self.assertGreater(spans[1][1] - spans[1][0], 0.4)
        self.assertGreater(spans[2][1] - spans[2][0], 0.4)
        self.assertGreater(motion_item['observed']['max_speed'], 0.5)

    def test_preserves_foreign_rig_and_refuses_conflicts(self):
        coll = rtc._ensure_owned_collection(bpy)
        src = rtc.build_procedural_humanoid(coll, remesh=False)
        info = rtc.rig_character(src, coll, metarig_kind='basic', enable_rigify=True, use_proxy_fallback=True)
        rig = info['rig']

        # Double-rigging refusal leaves scene unchanged.
        before = full_snapshot()
        with self.assertRaisesRegex(ValueError, 'source_already_rigged'):
            rtc.rig_character(info['character'], coll, metarig_kind='basic', enable_rigify=True)
        self.assertEqual(full_snapshot(), before)

        # Foreign Action conflict leaves scene unchanged.
        rig.animation_data.action = bpy.data.actions.new('ForeignRigAction')
        before = full_snapshot()
        with self.assertRaisesRegex(ValueError, 'existing animation conflict'):
            rtc.key_test_action(rig)
        self.assertEqual(full_snapshot(), before)
        rig.animation_data.action = None

        # Driver on controlled FK bone is refused without mutation.
        drv = rig.animation_data.drivers.new('pose.bones["upper_arm_fk.L"].rotation_quaternion', index=0)
        drv.driver.expression = '0.5'
        before = full_snapshot()
        with self.assertRaisesRegex(ValueError, 'existing animation conflict'):
            rtc.key_test_action(rig)
        self.assertEqual(full_snapshot(), before)

        # Re-running without cleanup refuses collision before mutating.
        before = full_snapshot()
        try:
            with guard('collision') as g:
                rtc.demonstration(enable_rigify=True, metarig_kind='basic')
        except ValueError:
            pass
        else:
            self.fail('collision should fail')
        self.assertFalse(json.loads(g.report())['ok'])
        self.assertEqual(full_snapshot(), before)

    def test_collinear_limb_error_and_fbx_mixamo_roundtrip(self):
        bpy.ops.preferences.addon_enable(module='rigify')
        bpy.ops.object.armature_basic_human_metarig_add()
        metarig = bpy.context.active_object
        bpy.ops.object.mode_set(mode='EDIT')
        eb = metarig.data.edit_bones
        for side, sign in (('L', 1.0), ('R', -1.0)):
            eb[f'upper_arm.{side}'].head = (sign * 0.15, 0.0, 1.40)
            eb[f'upper_arm.{side}'].tail = (sign * 0.42, 0.0, 1.40)
            eb[f'forearm.{side}'].head = (sign * 0.42, 0.0, 1.40)
            eb[f'forearm.{side}'].tail = (sign * 0.68, 0.0, 1.40)
        bpy.ops.object.mode_set(mode='OBJECT')
        with self.assertRaisesRegex(RuntimeError, 'zero length vectors'):
            bpy.ops.pose.rigify_generate()

        # Verify Mixamo manual-web FBX export/reimport operators work headlessly outside repo.
        bpy.ops.wm.read_factory_settings(use_empty=True)
        coll = rtc._ensure_owned_collection(bpy)
        src = rtc.build_procedural_humanoid(coll, remesh=False)
        expected_polys = len(src.data.polygons)
        fbx_path = Path(self.tmp.name) / 'mixamo_prep.fbx'
        bpy.ops.object.select_all(action='DESELECT')
        src.select_set(True)
        bpy.context.view_layer.objects.active = src
        bpy.ops.export_scene.fbx(filepath=str(fbx_path), use_selection=True, apply_scale_options='FBX_SCALE_ALL')
        self.assertTrue(fbx_path.is_file())
        self.assertGreater(fbx_path.stat().st_size, 100)

        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.fbx(filepath=str(fbx_path), automatic_bone_orientation=True)
        imported = [o for o in bpy.context.scene.objects if o.type == 'MESH']
        self.assertEqual(len(imported), 1)
        self.assertEqual(len(imported[0].data.polygons), expected_polys)


if __name__ == '__main__':
    unittest.main()
