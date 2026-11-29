# SPDX-License-Identifier: GPL-3.0-or-later
"""Rerun, persistence and refusal tests in disposable Blender fixtures."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy
from examples import animate_workshop as workshop
from tests.blender_anim_audit import action_new, object_new, snapshot


def full_snapshot():
    objects = list(bpy.data.objects)
    cameras = list(bpy.data.cameras)
    return (snapshot(objects + cameras),
        tuple((o.session_uid, o.type, o.parent, tuple(o.location), tuple(o.rotation_euler),
               o.rotation_mode, tuple(o.scale), o.data, tuple(o.items()),
               tuple((m.name, m.type) for m in o.modifiers),
               tuple((g.name, tuple((v.index, tuple((x.group, x.weight) for x in v.groups))
                                     for v in o.data.vertices)) for g in o.vertex_groups)
               if o.type == 'MESH' else ()) for o in objects),
        tuple((m.session_uid, tuple(tuple(v.co) for v in m.vertices),
               tuple(tuple(p.vertices) for p in m.polygons)) for m in bpy.data.meshes),
        (bpy.context.scene.frame_start, bpy.context.scene.frame_end, bpy.context.scene.frame_current,
         bpy.context.scene.frame_subframe, bpy.context.scene.render.fps, bpy.context.scene.render.fps_base,
         bpy.context.scene.camera, tuple(bpy.context.selected_objects), bpy.context.mode))


def make_rig():
    rig = object_new('ExistingRig', bpy.data.armatures.new('ExistingRigData'))
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    bone = rig.data.edit_bones.new('Control"\\literal')
    bone.head, bone.tail = (0, 0, 0), (0, 0, 1)
    bpy.ops.object.mode_set(mode='OBJECT')
    rig.pose.bones[0].constraints.new('LIMIT_LOCATION')
    return rig


class S8Tests(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def refused_unchanged(self, operation):
        before = full_snapshot()
        with self.assertRaises((ValueError, ReferenceError, TypeError)):
            operation()
        self.assertEqual(full_snapshot(), before)

    def test_guard_probe_audit_and_rerun(self):
        first = workshop.demonstration()
        self.assertTrue(json.loads(first['guard'])['ok'])
        self.assertTrue(json.loads(first['audit'])['ok'])
        before = full_snapshot()
        second = workshop.demonstration(first['manifest'])
        self.assertTrue(json.loads(second['guard'])['ok'])
        self.assertEqual(full_snapshot(), before)
        self.assertEqual(len(bpy.data.objects), 4)
        for obj in bpy.data.objects:
            self.assertEqual(obj['aiball3d_source_script'], workshop.SOURCE)
            line = obj['aiball3d_source_line']
            self.assertIn('tag(bpy.data.objects.new', Path(workshop.__file__).read_text().splitlines()[line - 1])
        self.assertEqual(bpy.data.objects['Workshop_Camera'].constraints[0].up_axis, 'UP_Y')

    def test_preserves_foreign_ids_slots_channels_and_context(self):
        foreign = object_new('Foreign')
        action, slot, bag = action_new(foreign)
        action.slots.new(id_type='CAMERA', name='UnusedForeignSlot')
        bag.fcurves.new('scale', index=0).keyframe_points.insert(1, 2)
        foreign.constraints.new('LIMIT_ROTATION')
        foreign.select_set(True)
        bpy.context.view_layer.objects.active = foreign
        bpy.context.scene.frame_set(7, subframe=.25)
        before = snapshot([foreign])
        manifest = workshop.build()
        own_bag = manifest['animations']['hinge']['action'].layers[0].strips[0].channelbags[0]
        own_bag.fcurves.new('scale', index=2).keyframe_points.insert(3, 1.5)
        complete = full_snapshot()
        workshop.build(manifest)
        self.assertEqual(full_snapshot(), complete)
        after = snapshot([foreign])
        self.assertEqual([a for a in after[0] if a[0] == action.session_uid], before[0])
        self.assertEqual(after[1], before[1])
        self.assertEqual((bpy.context.scene.frame_current, bpy.context.scene.frame_subframe), (7, .25))
        self.assertEqual(tuple(bpy.context.selected_objects), (foreign,))

    def test_name_collision_without_manifest_refused(self):
        object_new('Workshop_Hinge')
        self.refused_unchanged(workshop.build)

    def test_marker_alone_is_not_authority(self):
        workshop.build()
        self.refused_unchanged(workshop.build)

    def test_conflicts_preflight_all_before_mutation(self):
        manifest = workshop.build()
        camera = manifest['objects']['camera']
        # Conflict on last owner must be detected before altering hinge curves.
        camera.data.keyframe_insert('clip_start', frame=1)
        camera.data.animation_data.drivers.new('clip_start')
        self.refused_unchanged(lambda: workshop.build(manifest))

    def test_foreign_action_refused(self):
        manifest = workshop.build()
        hinge = manifest['objects']['hinge']
        hinge.animation_data.action = bpy.data.actions.new('Foreign')
        self.refused_unchanged(lambda: workshop.build(manifest))

    def test_shared_action_refused(self):
        manifest = workshop.build()
        entry = manifest['animations']['hinge']
        other = object_new('Other')
        ad = other.animation_data_create()
        ad.action, ad.action_slot = entry['action'], entry['slot']
        self.refused_unchanged(lambda: workshop.build(manifest))

    def test_foreign_slot_refused(self):
        manifest = workshop.build()
        manifest['animations']['hinge']['action'].slots.new(id_type='OBJECT', name='ForeignSlot')
        self.refused_unchanged(lambda: workshop.build(manifest))

    def test_shared_data_refused(self):
        manifest = workshop.build()
        object_new('OtherCamera', manifest['objects']['camera'].data)
        self.refused_unchanged(lambda: workshop.build(manifest))

    def test_foreign_constraint_refused(self):
        manifest = workshop.build()
        manifest['objects']['camera'].constraints.new('COPY_LOCATION')
        self.refused_unchanged(lambda: workshop.build(manifest))

    def test_coincident_target_in_parent_space_refused(self):
        manifest = workshop.build()
        manifest['objects']['orbit'].location.x = 10
        manifest['objects']['aim'].location = (15, -7, 4)
        self.refused_unchanged(lambda: workshop.build(manifest))

    def test_nla_conflict_refused(self):
        manifest = workshop.build()
        manifest['objects']['hinge'].animation_data.nla_tracks.new()
        self.refused_unchanged(lambda: workshop.build(manifest))

    def test_owned_curve_modifier_refused(self):
        manifest = workshop.build()
        manifest['animations']['hinge']['action'].layers[0].strips[0].channelbags[0].fcurves[0].modifiers.new('NOISE')
        self.refused_unchanged(lambda: workshop.build(manifest))

    def test_range_conflict_refused(self):
        bpy.context.scene.frame_end = 40
        self.refused_unchanged(workshop.build)

    def test_rig_control_keying_preserves_rig_and_unrelated_channels(self):
        rig = make_rig()
        bone = rig.pose.bones[0]
        mode = bone.rotation_mode
        mesh = bpy.data.meshes.new('SkinData')
        mesh.from_pydata([(0, 0, 0)], [], [])
        skin = object_new('Skin', mesh)
        skin.modifiers.new('Armature', 'ARMATURE').object = rig
        group = skin.vertex_groups.new(name=bone.name)
        group.add([0], .75, 'REPLACE')
        constraints = tuple((c.name, c.type, c.mute, c.influence) for c in bone.constraints)
        rest = tuple((b.name, tuple(b.head_local), tuple(b.tail_local), b.use_deform) for b in rig.data.bones)
        entry = workshop.key_control_bone(rig, bone.name)
        bag = entry['action'].layers[0].strips[0].channelbags[0]
        bag.fcurves.new('scale', index=1).keyframe_points.insert(1, 3)
        before = full_snapshot()
        workshop.key_control_bone(rig, bone.name, manifest=entry)
        self.assertEqual(full_snapshot(), before)
        self.assertEqual(bone.rotation_mode, mode)
        self.assertEqual(tuple((c.name, c.type, c.mute, c.influence) for c in bone.constraints), constraints)
        self.assertEqual(tuple((b.name, tuple(b.head_local), tuple(b.tail_local), b.use_deform) for b in rig.data.bones), rest)
        self.refused_unchanged(lambda: workshop.key_control_bone(rig, bone.name))
        self.refused_unchanged(lambda: workshop.key_control_bone(rig, 'Missing'))

    def test_existing_rig_foreign_animation_and_locked_control_refused(self):
        rig = make_rig()
        bone = rig.pose.bones[0]
        bone.lock_location[0] = True
        self.refused_unchanged(lambda: workshop.key_control_bone(rig, bone.name))
        bone.lock_location[0] = False
        bone.keyframe_insert('location', frame=1)
        self.refused_unchanged(lambda: workshop.key_control_bone(rig, bone.name))

    def test_save_reload_persists_keys_constraints_and_slots(self):
        workshop.build()
        with tempfile.TemporaryDirectory(prefix='aiball-s8-') as directory:
            path = str(Path(directory) / 'workshop.blend')
            bpy.ops.wm.save_as_mainfile(filepath=path)
            bpy.ops.wm.open_mainfile(filepath=path, use_scripts=False)
        hinge = bpy.data.objects['Workshop_Hinge']
        camera = bpy.data.objects['Workshop_Camera']
        self.assertEqual(hinge.animation_data.action_slot.target_id_type, 'OBJECT')
        self.assertEqual(camera.data.animation_data.action_slot.target_id_type, 'CAMERA')
        self.assertEqual(camera.constraints[0].target, bpy.data.objects['Workshop_Aim'])
        bpy.context.scene.frame_set(33)
        self.assertAlmostEqual(hinge.rotation_euler.y, -1)
        self.assertAlmostEqual(camera.data.lens, 45)
        self.assertEqual(len(bpy.app.handlers.frame_change_pre), 0)
        # Reload invalidates references. Reacquire and explicitly authorize IDs.
        obs = {role: bpy.data.objects[name] for role, name in workshop.NAMES.items()}
        animations = {}
        for role, channels in workshop.CHANNELS.items():
            owner = camera.data if role == 'lens' else obs[role]
            animations[role] = dict(owner=owner, action=owner.animation_data.action,
                                    slot=owner.animation_data.action_slot, channels=channels)
        workshop.build(dict(objects=obs, animations=animations))

    def test_linked_data_refused_and_audit_reports_library(self):
        from aiball3d.anim_audit import anim_audit
        obj = object_new('LinkedFixture', bpy.data.meshes.new('LinkedMesh'))
        obj[workshop.MARKER] = workshop.OWNER
        with tempfile.TemporaryDirectory(prefix='aiball-linked-') as directory:
            path = str(Path(directory) / 'linked.blend')
            bpy.data.libraries.write(path, {obj})
            bpy.data.objects.remove(obj, do_unlink=True)
            with bpy.data.libraries.load(path, link=True) as (source, target):
                target.objects = ['LinkedFixture']
            linked = target.objects[0]
            bpy.context.scene.collection.objects.link(linked)
            self.refused_unchanged(lambda: workshop._animation_preflight(linked, None, []))
            report = json.loads(anim_audit([linked], checks=('bindings',), budget_s=2))
            self.assertTrue(report['ok'], report)
            row = report['data']['items'][0]
            self.assertIsNotNone(row['observed']['library'])
            self.assertIsNotNone(linked.library)


if __name__ == '__main__':
    unittest.main()
