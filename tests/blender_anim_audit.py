# SPDX-License-Identifier: GPL-3.0-or-later
"""Disposable static audit fixtures. Run under the network-denial launcher."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy
from aiball3d import anim_audit as module
from aiball3d._compat import is_supported_runtime


def object_new(name='Subject', data=None):
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def action_new(owner):
    action = bpy.data.actions.new('Fixture')
    slot = action.slots.new(id_type=owner.id_type, name=owner.name)
    strip = action.layers.new('Layer').strips.new(type='KEYFRAME')
    bag = strip.channelbags.new(slot)
    ad = owner.animation_data_create()
    ad.action, ad.action_slot = action, slot
    return action, slot, bag


def snapshot(objects):
    """Independent full fixture snapshot; never uses the production audit reader."""
    actions = []
    for action in bpy.data.actions:
        layers = []
        for layer in action.layers:
            strips = []
            for strip in layer.strips:
                bags = []
                for bag in strip.channelbags:
                    curves = []
                    for fc in bag.fcurves:
                        curves.append((fc.data_path, fc.array_index, fc.mute, fc.lock,
                            tuple((tuple(k.co), k.interpolation, k.handle_left_type, k.handle_right_type,
                                   tuple(k.handle_left), tuple(k.handle_right)) for k in fc.keyframe_points),
                            tuple(tuple(p.co) for p in fc.sampled_points),
                            tuple((m.type, m.mute) for m in fc.modifiers)))
                    bags.append((bag.slot_handle, curves))
                strips.append(bags)
            layers.append(strips)
        actions.append((action.session_uid, action.name, action.users,
                        tuple((s.handle, s.identifier, s.target_id_type) for s in action.slots), layers))
    def constraints(values):
        return tuple((c.name, c.type, c.mute, c.influence, c.is_valid,
                      getattr(c, 'target', None), getattr(c, 'subtarget', None),
                      c.owner_space, c.target_space) for c in values)
    owners = []
    for obj in objects:
        ad = obj.animation_data
        owners.append((obj.session_uid, tuple(obj.location) if isinstance(obj, bpy.types.Object) else obj.lens,
            None if not ad else (ad.action, ad.action_slot_handle, ad.use_nla, ad.use_tweak_mode,
                ad.action_blend_type, ad.action_extrapolation, ad.action_influence,
                tuple((t.name, t.mute, t.is_solo, tuple((s.name, s.action, s.action_slot_handle,
                    s.frame_start, s.frame_end, s.action_frame_start, s.action_frame_end, s.scale,
                    s.repeat, s.mute, s.blend_type, s.extrapolation, s.influence,
                    s.use_animated_time, s.use_animated_influence) for s in t.strips)) for t in ad.nla_tracks),
                tuple((d.data_path, d.array_index, d.driver.type, d.driver.expression,
                       tuple((v.name, v.type, tuple((t.id, t.data_path, t.bone_target) for t in v.targets))
                             for v in d.driver.variables)) for d in ad.drivers)),
            constraints(obj.constraints) if isinstance(obj, bpy.types.Object) else (),
            tuple((p.name, tuple(p.location), tuple(p.rotation_quaternion), p.rotation_mode, constraints(p.constraints))
                  for p in obj.pose.bones) if getattr(obj, 'pose', None) else (),
            tuple((b.name, tuple(b.head_local), tuple(b.tail_local), b.use_deform, b.parent,
                   tuple(tuple(row) for row in b.matrix_local), b.use_connect, b.inherit_scale)
                  for b in obj.data.bones) if getattr(obj, 'type', None) == 'ARMATURE' else ()))
    return actions, owners


class AnimAuditBlenderTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.obj = object_new()

    def report(self, objects=None, **kw):
        report = json.loads(module.anim_audit(objects or [self.obj], budget_s=2, **kw))
        self.assertTrue(report['ok'], report)
        return report

    def rows(self, **kw):
        return self.report(**kw)['data']['items']

    def test_real_runtime(self):
        self.assertTrue(is_supported_runtime(bpy.app.version, sys.version_info),
                        (bpy.app.version, sys.version_info[:2]))

    def test_object_key_insertion_and_edit(self):
        self.obj.keyframe_insert('location', index=0, frame=1)
        self.obj.location.x = 4
        self.obj.keyframe_insert('location', index=0, frame=11)
        action = self.obj.animation_data.action
        bag = action.layers[0].strips[0].channelbags[0]
        fc = bag.fcurves[0]
        fc.keyframe_points[0].interpolation = 'LINEAR'
        fc.update()
        rows = self.rows(checks=('curves',))
        curve = next(r for r in rows if r['code'] == 'CURVE')['observed']
        self.assertEqual(curve['keys'], 2)
        self.assertEqual(curve['action_time_range'], [1, 11])
        self.assertIn('LINEAR', curve['interpolation'])

    def test_two_owners_two_slots_all_layers(self):
        action, slot, bag = action_new(self.obj)
        other = object_new('Other')
        second = action.slots.new(id_type='OBJECT', name='Other')
        ad = other.animation_data_create()
        ad.action, ad.action_slot = action, second
        bag.fcurves.new('location', index=0).keyframe_points.insert(1, 7)
        second_bag = action.layers[0].strips[0].channelbags.new(second)
        second_bag.fcurves.new('location', index=1).keyframe_points.insert(2, 14)
        # 5.2 LTS and 5.3 allow one layer/strip; reader traverses collections, not first-bag helper.
        for obj, index in ((self.obj, 0), (other, 1)):
            curves = [r for r in self.rows(objects=[obj], checks=('curves',)) if r['code'] == 'CURVE']
            self.assertEqual([r['observed']['index'] for r in curves], [index])
        result = self.report(objects=[self.obj, other], checks=('bindings',), max_items=0)
        self.assertEqual(result['summary']['verdict_counts']['PASS'], 2)

    def test_unbound_empty_and_incompatible_slot(self):
        action, slot, bag = action_new(self.obj)
        self.assertIn('EMPTY_CHANNELBAG', [r['code'] for r in self.rows(checks=('bindings',))])
        self.obj.animation_data.action_slot = None
        self.assertIn('MISSING_SLOT', [r['code'] for r in self.rows(checks=('bindings',))])
        # RNA prevents an incompatible binding; directly test the same reader predicate.
        camera_slot = action.slots.new(id_type='CAMERA', name='Lens')
        reader = module._Reader(2, bpy.context.scene, 64)
        reader.binding(self.obj, action, camera_slot, 'test', ('bindings',))
        self.assertEqual(reader.rows[0]['code'], 'SLOT_TYPE_MISMATCH')

    def test_nla_only_remapping(self):
        action, slot, bag = action_new(self.obj)
        fc = bag.fcurves.new('location', index=0)
        for frame, value in ((1, 2), (11, 12)):
            fc.keyframe_points.insert(frame, value).interpolation = 'LINEAR'
        fc.update()
        ad = self.obj.animation_data
        ad.action = None
        strip = ad.nla_tracks.new().strips.new('Clip', 101, action)
        strip.action_slot = slot
        strip.scale = 2
        rows = self.rows(checks=('nla', 'bindings'))
        nla = next(r for r in rows if r['code'] == 'NLA')['observed']
        self.assertEqual(nla['scene_range'], [101, 121])
        self.assertEqual(nla['action_range'], [1, 11])
        self.assertTrue(any(r['code'] == 'BINDING' for r in rows))
        bpy.context.scene.frame_set(111)  # Test evaluates; production audit never does.
        self.assertAlmostEqual(self.obj.location.x, 7)
        bpy.context.scene.frame_end = 5
        rows = self.rows(checks=('curves',))
        self.assertTrue(any(r['code'] == 'KEYS_OUTSIDE_SCENE_RANGE' and r['verdict'] == 'WARN' for r in rows))

    def test_samples_modifiers_and_unknown_path(self):
        _, _, bag = action_new(self.obj)
        fc = bag.fcurves.new('location', index=0)
        fc.keyframe_points.insert(1, 0)
        fc.keyframe_points.insert(3, 1)
        fc.convert_to_samples(1, 3)
        fc.modifiers.new('NOISE')
        bag.fcurves.new('unhandled["literal"]', index=0).keyframe_points.insert(1, 1)
        rows = self.rows(checks=('curves',))
        observed = next(r['observed'] for r in rows if r['code'] == 'CURVE')
        self.assertEqual(observed['samples'], 2)
        self.assertEqual(observed['modifiers'][0]['type'], 'NOISE')
        self.assertEqual(observed['keys'], 0)
        self.assertFalse(any(r['verdict'] == 'FAIL' for r in rows))

    def test_drivers_are_metadata_only(self):
        fc = self.obj.driver_add('location', 0)
        fc.driver.expression = '1/0'
        var = fc.driver.variables.new()
        var.type = 'SINGLE_PROP'
        var.targets[0].id = self.obj
        var.targets[0].data_path = '["untrusted"]'
        rows = self.rows(checks=('drivers',))
        row = next(r for r in rows if r['code'] == 'DRIVER')
        self.assertEqual(row['verdict'], 'WARN')
        self.assertNotIn('expression', row['observed'])
        self.assertEqual(row['observed']['variables'][0]['targets'][0]['id']['uid'], self.obj.session_uid)

    def test_constraint_required_inactive_and_unsupported(self):
        con = self.obj.constraints.new('COPY_LOCATION')
        self.assertIn('MISSING_TARGET', [r['code'] for r in self.rows(checks=('constraints',))])
        con.mute = True
        self.assertFalse(any(r['verdict'] == 'FAIL' for r in self.rows(checks=('constraints',))))
        con.mute, con.influence = False, 0
        self.assertFalse(any(r['verdict'] == 'FAIL' for r in self.rows(checks=('constraints',))))
        self.obj.constraints.new('LIMIT_LOCATION')
        self.assertTrue(any(r['reason'] == 'unsupported_constraint_targets' for r in self.rows(checks=('constraints',))))

    def test_armature_bindings_and_subtarget(self):
        self.obj = object_new('Mesh', bpy.data.meshes.new('MeshData'))
        mod = self.obj.modifiers.new('Skin', 'ARMATURE')
        self.assertTrue(any(r['code'] == 'ARMATURE_BINDING' and r['verdict'] == 'FAIL' for r in self.rows(checks=('constraints',))))
        rig = object_new('Rig', bpy.data.armatures.new('RigData'))
        mod.object = rig
        con = self.obj.constraints.new('COPY_ROTATION')
        con.target, con.subtarget = rig, 'MissingBone'
        rows = self.rows(checks=('constraints',))
        self.assertTrue(any(r['code'] == 'ARMATURE_BINDING' and r['verdict'] == 'PASS' for r in rows))
        self.assertTrue(any(r['code'] == 'MISSING_TARGET' for r in rows))

    def test_pose_and_camera_owners(self):
        rig = object_new('Rig', bpy.data.armatures.new('Arm'))
        bpy.context.view_layer.objects.active = rig
        rig.select_set(True)
        bpy.ops.object.mode_set(mode='EDIT')
        bone = rig.data.edit_bones.new('Control')
        bone.head, bone.tail = (0, 0, 0), (0, 0, 1)
        bpy.ops.object.mode_set(mode='OBJECT')
        rig.pose.bones['Control'].keyframe_insert('location', index=0, frame=1)
        rows = self.rows(objects=[rig], checks=('curves',))
        self.assertIn('pose.bones["Control"].location', json.dumps(rows).replace('\\"', '"'))
        self.assertIsNone(rig.data.animation_data)
        camera = object_new('Camera', bpy.data.cameras.new('Lens'))
        camera.data.keyframe_insert('lens', frame=1)
        rows = self.rows(objects=[camera], checks=('curves',))
        self.assertTrue(any(r['subject']['id_type'] == 'CAMERA' and r['code'] == 'CURVE' for r in rows))
        self.assertIsNone(camera.animation_data)
        rig.pose.bones[0].constraints.new('LIMIT_ROTATION')
        bpy.context.scene.frame_set(7, subframe=.25)
        calls = []
        def sentinel(*args):
            calls.append(1)
        lists = [bpy.app.handlers.frame_change_pre, bpy.app.handlers.frame_change_post,
                 bpy.app.handlers.depsgraph_update_pre, bpy.app.handlers.depsgraph_update_post]
        try:
            for values in lists:
                values.append(sentinel)
            rig.pose.bones[0].location.x = 7
            camera.data.lens = 60
            before = snapshot([rig, camera, camera.data])
            self.report(objects=[rig, camera], max_items=0)
            self.assertEqual(calls, [])
            self.assertEqual(snapshot([rig, camera, camera.data]), before)
            self.assertEqual((bpy.context.scene.frame_current, bpy.context.scene.frame_subframe), (7, .25))
        finally:
            for values in lists:
                values.remove(sentinel)

    def test_no_evaluation_or_mutation_with_pending_changes(self):
        self.obj.keyframe_insert('location', frame=1)
        self.obj.constraints.new('COPY_LOCATION').mute = True
        self.obj.driver_add('rotation_euler', 0).driver.expression = '2'
        bpy.context.scene.frame_set(7, subframe=.25)
        self.obj.select_set(True)
        before = snapshot([self.obj])
        context = (bpy.context.scene.frame_current, bpy.context.scene.frame_subframe,
                   tuple(bpy.context.selected_objects), bpy.context.mode, bpy.context.view_layer.objects.active)
        calls = []
        def sentinel(*args):
            calls.append(1)
        lists = [bpy.app.handlers.frame_change_pre, bpy.app.handlers.frame_change_post,
                 bpy.app.handlers.depsgraph_update_pre, bpy.app.handlers.depsgraph_update_post]
        original = [tuple(values) for values in lists]
        try:
            for values in lists:
                values.append(sentinel)
            self.obj.location.x = 27  # Leave a pending change.
            before = snapshot([self.obj])
            self.report(max_items=0)
            self.assertEqual(calls, [])
            self.assertEqual(snapshot([self.obj]), before)
            self.assertEqual(context, (bpy.context.scene.frame_current, bpy.context.scene.frame_subframe,
                tuple(bpy.context.selected_objects), bpy.context.mode, bpy.context.view_layer.objects.active))
            for values, prior in zip(lists, original):
                self.assertEqual(tuple(values), (*prior, sentinel))
        finally:
            for values in lists:
                values.remove(sentinel)

    def test_identity_mode_and_limits(self):
        for objects, code in (([self.obj, self.obj], 'duplicate_object'), ([self.obj.name], 'invalid_object')):
            report = json.loads(module.anim_audit(objects))
            self.assertEqual(report['error']['type'], code)
        stale = object_new('Deleted')
        bpy.data.objects.remove(stale, do_unlink=True)
        self.assertEqual(json.loads(module.anim_audit([stale]))['error']['type'], 'stale_object')
        outside = bpy.data.objects.new('Outside', None)
        self.assertEqual(json.loads(module.anim_audit([outside]))['error']['type'], 'object_not_in_view_layer')
        self.obj.keyframe_insert('location', index=0, frame=1)
        zero = json.loads(module.anim_audit([self.obj], budget_s=0))
        self.assertTrue(zero['ok'])
        self.assertIn('budget', zero['truncated']['reasons'])
        with patch.object(module, 'MAX_RECORDS', 2):
            limited = self.report()
        self.assertIn('scan_limit', limited['truncated']['reasons'])
        self.assertIsNone(limited['truncated']['total'])

    def test_edit_mode_rejected_without_changing_mode(self):
        mesh = object_new('EditMesh', bpy.data.meshes.new('EditData'))
        mesh.select_set(True)
        bpy.context.view_layer.objects.active = mesh
        bpy.ops.object.mode_set(mode='EDIT')
        result = json.loads(module.anim_audit([mesh]))
        self.assertEqual(result['error']['type'], 'edit_mode')
        self.assertEqual(bpy.context.mode, 'EDIT_MESH')
        bpy.ops.object.mode_set(mode='OBJECT')

    def test_real_key_scan_limit_and_stable_byte_output(self):
        _, _, bag = action_new(self.obj)
        fc = bag.fcurves.new('location', index=0)
        fc.keyframe_points.add(4200)
        fc.keyframe_points.foreach_set('co', [value for i in range(4200) for value in (i, i % 3)])
        result = self.report(checks=('curves',))
        self.assertIn('scan_limit', result['truncated']['reasons'])
        self.assertIsNone(result['truncated']['total'])
        self.assertTrue(result['summary']['counts_are_lower_bounds'])
        fc.keyframe_points.clear()
        fc.keyframe_points.insert(1, 0)
        self.obj.name = '雪\n\x01🎥'
        first = module.anim_audit([self.obj], checks=('curves',), budget_s=2)
        second = module.anim_audit([self.obj], checks=('curves',), budget_s=2)
        self.assertEqual(first, second)
        self.assertLessEqual(len(first.encode()), 3072)
        self.assertEqual(json.loads(first)['data']['items'][0]['subject']['name'], self.obj.name)

    def test_mesh_vertex_group_subtarget_is_valid_structurally(self):
        target = object_new('TargetMesh', bpy.data.meshes.new('TargetData'))
        target.vertex_groups.new(name='Anchor')
        con = self.obj.constraints.new('COPY_LOCATION')
        con.target, con.subtarget = target, 'Anchor'
        rows = self.rows(checks=('constraints',))
        self.assertFalse(any(r['code'] == 'MISSING_TARGET' for r in rows))

    def test_registered_handlers_are_facts_not_cause(self):
        # Unkeyed targets can move through parents; absence is never FAIL.
        child = object_new('Child')
        child.parent = self.obj
        self.obj.keyframe_insert('location', frame=1)
        report = self.report(objects=[child])
        self.assertEqual(report['summary']['verdict_counts']['FAIL'], 0)


if __name__ == '__main__':
    unittest.main()
