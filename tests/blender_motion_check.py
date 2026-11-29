# SPDX-License-Identifier: GPL-3.0-or-later
"""Tiny disposable Blender 5.2 LTS / 5.3 motion fixtures; no renders or network access."""
import json
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy
from aiball3d import motion_check as module
from aiball3d._compat import is_supported_runtime
from aiball3d import _animation_sampling as sampling
from tests.blender_anim_audit import object_new, snapshot


def probe(obj, *, bone=None, point='origin', local=None):
    return dict(object=obj, bone=bone, point=point, local=local)


def linear(obj, path, index, beats):
    for f, value in beats:
        getattr(obj, path)[index] = value
        obj.keyframe_insert(path, index=index, frame=f)
    # Fixtures own their newly created Action.
    owner = obj.id_data
    for fc in owner.animation_data.action.layers[0].strips[0].channelbags[0].fcurves:
        for key in fc.keyframe_points:
            key.interpolation = 'LINEAR'
        fc.update()


def rig_new():
    rig = object_new('Rig', bpy.data.armatures.new('RigData'))
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    bone = rig.data.edit_bones.new('literal"bone\\name')
    bone.head, bone.tail = (0, 0, 0), (0, 0, 2)
    name = bone.name
    bpy.ops.object.mode_set(mode='OBJECT')
    return rig, name


class BlenderMotionTests(unittest.TestCase):
    def setUp(self):
        if bpy.context.object and bpy.context.object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        # Disposable fixture only; production inspection never resets scenes.
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        self.obj = object_new()
        self.scene = bpy.context.scene
        self.scene.frame_start, self.scene.frame_end = -20, 150
        self.scene.render.fps, self.scene.render.fps_base = 20, 1
        self.scene.unit_settings.system = 'NONE'
        self.scene.unit_settings.scale_length = 1
        self.scene.frame_set(7, subframe=.25)
        self.owned_handlers = []

    def tearDown(self):
        for collection, fn in self.owned_handlers:
            if fn in collection:
                collection.remove(fn)

    def handler(self, name, fn):
        collection = getattr(bpy.app.handlers, name)
        collection.append(fn)
        self.owned_handlers.append((collection, fn))

    def report(self, probes=None, frames=(1, 11), **kw):
        raw = module.motion_check(probes or [probe(self.obj)], frames=frames,
                                  allow_evaluation=True, **kw)
        self.assertLessEqual(len(raw.encode()), 3072)
        result = json.loads(raw)
        self.assertTrue(result['ok'], result)
        return result

    def row(self, report, code='MOTION'):
        return next(r for r in report['data']['items'] if r['code'] == code)

    def test_official_runtime(self):
        from importlib.metadata import version
        self.assertTrue(is_supported_runtime(bpy.app.version, sys.version_info),
                        (bpy.app.version, sys.version_info[:2]))
        self.assertEqual(version('bpy'), '.'.join(map(str, bpy.app.version)))

    def test_constant_speed_in_bu_and_fps_base(self):
        linear(self.obj, 'location', 0, [(1, 0), (11, 2)])
        self.scene.unit_settings.system = 'METRIC'
        self.scene.unit_settings.scale_length = .01
        self.scene.render.fps_base = 1.25
        r = self.report(max_speed=3)
        self.assertAlmostEqual(self.row(r)['observed']['max_speed'], 3.2)
        self.assertEqual(self.row(r, 'SPEED')['verdict'], 'FAIL')
        self.assertAlmostEqual(r['data']['time']['seconds_per_frame'], .0625)
        self.assertEqual(r['data']['units']['speed'], 'BU/s')
        self.assertTrue(r['summary']['observation_complete'])

    def test_parented_object(self):
        parent = object_new('Parent')
        self.obj.parent = parent
        self.obj.location = (3, 0, 0)
        linear(parent, 'location', 0, [(1, 0), (11, 2)])
        r = self.report()
        self.assertEqual(self.row(r)['observed']['spans'][0], [3, 5])
        self.assertAlmostEqual(self.row(r)['observed']['max_speed'], 4)

    def test_constrained_object(self):
        target = object_new('Target')
        linear(target, 'location', 1, [(1, 0), (11, 3)])
        con = self.obj.constraints.new('COPY_LOCATION')
        con.target = target
        r = self.report()
        self.assertAlmostEqual(self.row(r)['observed']['max_speed'], 6)

    def test_object_local_point_uses_evaluated_matrix(self):
        self.obj.rotation_euler.z = math.pi / 2
        self.obj.location = (2, 3, 4)
        r = self.report([probe(self.obj, point='local', local=[1, 0, 0])], frames=[1])
        spans = self.row(r)['observed']['spans']
        for expected, span in zip((2, 4, 4), spans):
            self.assertAlmostEqual(span[0], expected, places=5)

    def test_fk_bone_in_transformed_rig(self):
        rig, name = rig_new()
        rig.location = (5, 0, 6)
        rig.rotation_euler.z = math.pi / 2
        bone = rig.pose.bones[name]
        linear(bone, 'location', 0, [(1, 0), (11, 2)])
        r = self.report([probe(rig, bone=name, point='tail')])
        spans = self.row(r)['observed']['spans']
        self.assertAlmostEqual(spans[0][0], 5, places=5)
        self.assertAlmostEqual(spans[1][1], 2, places=5)
        self.assertAlmostEqual(spans[2][0], 8, places=5)
        self.assertAlmostEqual(self.row(r)['observed']['max_speed'], 4, places=5)

    def test_ik_tail_in_transformed_rig(self):
        rig, name = rig_new()
        rig.location = (5, 0, 6)
        target = object_new('IK target')
        target.location = (5, 2, 6)
        linear(target, 'location', 0, [(1, 5), (11, 7)])
        con = rig.pose.bones[name].constraints.new('IK')
        con.target, con.chain_count, con.use_stretch = target, 1, False
        r = self.report([probe(rig, bone=name, point='tail')], frames=[1, 6, 11])
        observed = self.row(r)['observed']
        # Tail follows the target direction at fixed bone length, in world space.
        self.assertAlmostEqual(observed['spans'][0][0], 5, places=4)
        self.assertAlmostEqual(observed['spans'][0][1], 5 + math.sqrt(2), places=4)
        self.assertAlmostEqual(observed['min_z'], 6, places=4)
        self.assertGreater(observed['max_speed'], 0)
        self.assertFalse(any(r['code'].startswith('IK') for r in r['data']['items']))

    def test_negative_fractional_frames(self):
        linear(self.obj, 'location', 0, [(-4, -4), (4, 4)])
        r = self.report(frames=[2.5, .5])
        self.assertAlmostEqual(self.row(r)['observed']['spans'][0][0], .5)
        self.assertAlmostEqual(self.row(r)['observed']['max_speed'], 20)
        self.assertEqual(self.row(r)['observed']['speed_frames'], [.5, 2.5])
        # Blender 5.2.4 and 5.3.0 clamp Scene.frame_start to zero, although frame_set
        # supports negatives. Exercise the private stepping math on real bpy;
        # the public tool correctly refuses negatives outside the scene range.
        scene, view, prepared = sampling.prepare(bpy, [probe(self.obj)], [.5, 2.5])
        samples, state, reasons, error = sampling.sample(bpy, scene, view, prepared, [-1.25, .5], 2)
        self.assertIsNone(error)
        self.assertFalse(reasons)
        self.assertAlmostEqual(samples[0][1][0][0][0], -1.25)
        denied = json.loads(module.motion_check([probe(self.obj)], frames=[-1.25], allow_evaluation=True))
        self.assertEqual(denied['error']['type'], 'frame_out_of_range')
        self.assertEqual(r['data']['sampling']['after'], [7, .25])

    def test_restores_original_negative_fractional_time(self):
        self.scene.frame_set(-4, subframe=.25)
        before = [self.scene.frame_current, self.scene.frame_subframe]
        self.assertEqual(before, [-3, -.75])
        r = self.report()
        self.assertEqual(r['data']['sampling']['before'], before)
        self.assertEqual(r['data']['sampling']['after'], before)
        self.assertTrue(r['data']['sampling']['restoration_succeeded'])

    def test_rotation_speed_includes_roll(self):
        linear(self.obj, 'rotation_euler', 2, [(1, 0), (11, math.pi / 2)])
        r = self.report(max_angular_speed=3)
        self.assertAlmostEqual(self.row(r)['observed']['max_angular_speed'], math.pi, places=5)
        self.assertEqual(self.row(r, 'ANGULAR_SPEED')['verdict'], 'FAIL')

    def test_full_spin_alias_is_descriptive(self):
        linear(self.obj, 'rotation_euler', 2, [(1, 0), (11, math.tau)])
        r = self.report()
        self.assertLess(self.row(r)['observed']['max_angular_speed'], .001)
        self.assertEqual(self.row(r)['verdict'], 'UNKNOWN')
        self.assertIn('alias', self.row(r)['reason'])
        dense = self.report(frames=[1, 3.5, 6, 8.5, 11])
        self.assertAlmostEqual(self.row(dense)['observed']['max_angular_speed'], 4 * math.pi, places=4)

    def test_floor_declared_point_and_tolerance(self):
        self.obj.location.z = -.002
        r = self.report(floor_z=0)
        self.assertEqual(self.row(r, 'FLOOR')['verdict'], 'FAIL')
        r = self.report(floor_z=0, tolerance=.003)
        self.assertEqual(self.row(r, 'FLOOR')['verdict'], 'PASS')

    def test_sparse_sampling_misses_event_without_global_pass(self):
        linear(self.obj, 'location', 2, [(1, 0), (6, -1), (11, 0)])
        r = self.report(floor_z=0)
        self.assertEqual(self.row(r, 'FLOOR')['verdict'], 'PASS')
        self.assertIn('no_between_sample', r['data']['coverage'])
        r = self.report(frames=[1, 6, 11], floor_z=0)
        self.assertEqual(self.row(r, 'FLOOR')['verdict'], 'FAIL')
        self.assertEqual(self.row(r, 'FLOOR')['observed']['frame'], 6)

    def test_contact_slide_and_height(self):
        linear(self.obj, 'location', 0, [(1, 0), (11, .1)])
        linear(self.obj, 'location', 2, [(1, .02), (11, .03)])
        contact = dict(probe=0, start=1, end=11, height_tolerance=.01, slide_tolerance=.05)
        r = self.report(contacts=[contact], floor_z=0)
        self.assertEqual(r['summary']['verdict_counts']['FAIL'], 2)
        self.assertAlmostEqual(self.row(r, 'CONTACT_SLIDE')['observed']['max'], .1, places=6)
        self.assertEqual(self.row(r, 'CONTACT_HEIGHT')['verdict'], 'FAIL')

    def test_contact_without_floor_uses_start_height(self):
        self.obj.location.z = 20
        c = dict(probe=0, start=1, end=11, height_tolerance=0, slide_tolerance=0)
        r = self.report(contacts=[c])
        self.assertEqual(self.row(r, 'CONTACT_HEIGHT')['verdict'], 'PASS')
        self.assertEqual(self.row(r, 'CONTACT_HEIGHT')['observed']['reference'], 'start_z')

    def test_nonuniform_shear_and_degenerate_rotation_unknown(self):
        for scale in ((1, 2, 1), (0, 0, 0), (-1, 1, 1)):
            self.obj.scale = scale
            r = self.report(max_angular_speed=1, floor_z=0)
            self.assertIn('rotation_ambiguous', r['truncated']['reasons'])
            self.assertFalse(r['summary']['observation_complete'])
            self.assertEqual(self.row(r, 'FLOOR')['verdict'], 'PASS')
            self.assertEqual(self.row(r, 'ANGULAR_SPEED')['verdict'], 'UNKNOWN')
        from mathutils import Matrix
        matrix = Matrix.Identity(4)
        matrix[0][1] = .2
        self.assertIsNone(sampling.rotation(matrix))

    def test_unsupported_simulation_and_nodes(self):
        mesh = object_new('Mesh', bpy.data.meshes.new('Data'))
        mesh.modifiers.new('Unknown node dependency', 'NODES')
        r = self.report([probe(mesh)], floor_z=0)
        self.assertIn('history_dependent_simulation', r['truncated']['reasons'])
        self.assertEqual(self.row(r, 'FLOOR')['verdict'], 'UNKNOWN')
        self.assertFalse(r['summary']['observation_complete'])

    def test_unauthorized_and_invalid_calls_trigger_zero_handlers(self):
        calls = []
        for name in sampling.HANDLERS:
            self.handler(name, lambda *args: calls.append(1))
        self.obj.location.x = 1  # Pending update must not be flushed on denial.
        invalids = [dict(allow_evaluation=False), dict(frames=[151]),
            dict(probes=[probe(self.obj), probe(self.obj)]),
            dict(probes=[probe(self.obj, bone='missing', point='tail')])]
        for kw in invalids:
            args = dict(probes=[probe(self.obj)], frames=[1, 11], allow_evaluation=True)
            args.update(kw)
            r = json.loads(module.motion_check(**args))
            self.assertFalse(r['ok'])
            self.assertFalse(calls)

    def test_wrong_scene_stale_and_edit_mode(self):
        wrong = bpy.data.objects.new('Unlinked', None)
        stale = object_new('Stale')
        bpy.data.objects.remove(stale, do_unlink=True)
        for obj in (wrong, stale, 'Subject'):
            r = json.loads(module.motion_check([probe(obj)], frames=[1], allow_evaluation=True))
            self.assertFalse(r['ok'])
            self.assertNotIn('sampling', r['data'])
        rig, _ = rig_new()
        bpy.ops.object.mode_set(mode='EDIT')
        r = json.loads(module.motion_check([probe(rig)], frames=[1], allow_evaluation=True))
        self.assertEqual(r['error']['type'], 'edit_mode')
        bpy.ops.object.mode_set(mode='OBJECT')

    def test_handler_mutation_survives_restore_and_order_preserved(self):
        calls = []
        def first(scene, *args):
            calls.append('a')
            scene['p2_counter'] = scene.get('p2_counter', 0) + 1
        def second(*args):
            calls.append('b')
        self.scene['p2_counter'] = 0
        self.handler('frame_change_pre', first)
        self.handler('frame_change_pre', second)
        before = {n: tuple(getattr(bpy.app.handlers, n)) for n in sampling.HANDLERS}
        r = self.report()
        self.assertEqual(calls, ['a', 'b'] * 3)
        self.assertEqual(self.scene['p2_counter'], 3)
        self.assertEqual(r['data']['sampling']['after'], [7, .25])
        self.assertEqual(r['data']['sampling']['scene_side_effects'], 'possible_not_rolled_back')
        for name in sampling.HANDLERS:
            self.assertEqual(tuple(getattr(bpy.app.handlers, name)), before[name])

    def test_exception_restores_and_retains_partial_samples(self):
        actual = sampling._read_frame
        def read(*args):
            if self.scene.frame_current == 11:
                raise RuntimeError('do not expose this')
            return actual(*args)
        with patch.object(sampling, '_read_frame', side_effect=read):
            r = json.loads(module.motion_check([probe(self.obj)], frames=[1, 11],
                allow_evaluation=True, max_speed=1))
        self.assertFalse(r['ok'])
        self.assertEqual(r['error']['type'], 'evaluation_error')
        self.assertEqual(r['data']['completed_samples'], 1)
        self.assertTrue(r['data']['sampling']['restoration_succeeded'])
        self.assertEqual(self.row(r, 'SPEED')['verdict'], 'UNKNOWN')
        self.assertNotIn('do not expose', json.dumps(r))

    def test_deleted_and_replaced_identity_stops(self):
        old = self.obj
        def replace(scene, *args):
            if scene.frame_current == 11:
                name = old.name
                bpy.data.objects.remove(old, do_unlink=True)
                object_new(name)
        self.handler('frame_change_pre', replace)
        r = json.loads(module.motion_check([probe(old)], frames=[1, 11], allow_evaluation=True))
        self.assertFalse(r['ok'])
        self.assertEqual(r['error']['type'], 'identity_changed')
        self.assertEqual(r['data']['completed_samples'], 1)
        self.assertTrue(r['data']['sampling']['restoration_succeeded'])

    def test_budget_zero_partial_no_pass_and_restore_evaluates(self):
        calls = []
        self.handler('frame_change_pre', lambda *args: calls.append(1))
        r = self.report(budget_s=0, floor_z=0)
        self.assertEqual(r['data']['completed_samples'], 0)
        self.assertIn('budget', r['truncated']['reasons'])
        self.assertEqual(r['summary']['verdict_counts']['PASS'], 0)
        self.assertEqual(calls, [1])
        self.assertTrue(r['data']['sampling']['evaluation_occurred'])

    def test_budget_after_one_evaluation_does_not_preempt(self):
        clock = [0.0]
        def slow(*args):
            clock[0] += 3
        self.handler('frame_change_pre', slow)
        with patch.object(sampling.time, 'monotonic', side_effect=lambda: clock[0]):
            r = self.report(budget_s=1, floor_z=0)
        self.assertEqual(r['data']['completed_samples'], 1)
        self.assertFalse(r['summary']['observation_complete'])
        self.assertEqual(self.row(r, 'FLOOR')['verdict'], 'UNKNOWN')
        self.assertTrue(r['data']['sampling']['restoration_succeeded'])

    def test_restoration_handler_time_change_is_reported(self):
        def move_time(scene, *args):
            if scene.frame_current == 7:
                scene.frame_current = 8
        self.handler('frame_change_post', move_time)
        r = json.loads(module.motion_check([probe(self.obj)], frames=[1], allow_evaluation=True))
        self.assertFalse(r['ok'])
        self.assertEqual(r['error']['type'], 'restoration_mismatch')
        self.assertFalse(r['data']['sampling']['restoration_succeeded'])
        self.assertEqual(r['data']['sampling']['after'][0], 8)

    def test_animation_selection_mode_unchanged_without_mutating_handlers(self):
        linear(self.obj, 'location', 0, [(1, 0), (11, 2)])
        rig, name = rig_new()
        linear(rig.pose.bones[name], 'rotation_euler', 2, [(1, 0), (11, .2)])
        self.scene.frame_set(7, subframe=.25)
        bpy.ops.object.mode_set(mode='POSE')
        before = snapshot([self.obj, rig])
        selection = tuple(o.session_uid for o in bpy.context.selected_objects)
        self.report([probe(rig, bone=name, point='head')])
        self.assertEqual(snapshot([self.obj, rig]), before)
        self.assertEqual(tuple(o.session_uid for o in bpy.context.selected_objects), selection)
        self.assertEqual(bpy.context.mode, 'POSE')
        self.assertEqual((self.scene.frame_current, self.scene.frame_subframe), (7, .25))

    def test_multi_probe_byte_bound_keeps_known_fail_count(self):
        self.obj.location.z = -1
        probes = [probe(self.obj, point='local', local=[i, 0, 0]) for i in range(8)]
        r = self.report(probes, frames=list(range(1, 33)), floor_z=0, max_speed=1, max_angular_speed=1)
        self.assertTrue(r['summary']['observation_complete'])
        self.assertFalse(r['summary']['output_complete'])
        self.assertEqual(r['summary']['verdict_counts']['FAIL'], 8)
        self.assertEqual(r['truncated']['total'], 32)
        self.assertIn('bytes', r['truncated']['reasons'])

    def test_separate_contact_intervals_on_real_motion(self):
        linear(self.obj, 'location', 0, [(1, 0), (2, .005), (5, 10), (6, 10.005)])
        contacts = [dict(probe=0, start=a, end=b, height_tolerance=.01, slide_tolerance=.01)
                    for a, b in ((1, 2), (5, 6))]
        r = self.report(frames=[1, 2, 5, 6], contacts=contacts)
        self.assertEqual(r['summary']['verdict_counts']['FAIL'], 0)
        self.assertEqual(r['summary']['verdict_counts']['PASS'], 4)

    def test_deleted_bone_stops_sampling(self):
        rig, name = rig_new()
        def remove_bone(scene, *args):
            if scene.frame_current == 11:
                bpy.context.view_layer.objects.active = rig
                bpy.ops.object.mode_set(mode='EDIT')
                rig.data.edit_bones.remove(rig.data.edit_bones[name])
                bpy.ops.object.mode_set(mode='OBJECT')
        self.handler('frame_change_pre', remove_bone)
        r = json.loads(module.motion_check([probe(rig, bone=name, point='tail')],
                       frames=[1, 11], allow_evaluation=True))
        self.assertFalse(r['ok'])
        self.assertEqual(r['error']['type'], 'identity_changed')
        self.assertEqual(r['data']['completed_samples'], 1)
        self.assertTrue(r['data']['sampling']['restoration_succeeded'])

    def test_parent_simulation_dependency_is_unknown(self):
        parent = object_new('Mesh', bpy.data.meshes.new('Data'))
        parent.modifiers.new('Cloth', 'CLOTH')
        self.obj.parent = parent
        r = self.report(floor_z=0)
        self.assertIn('history_dependent_simulation', r['truncated']['reasons'])
        self.assertEqual(self.row(r, 'FLOOR')['verdict'], 'UNKNOWN')

    def test_view_layer_exclusion_refused(self):
        collection = bpy.data.collections.new('Excluded')
        self.scene.collection.children.link(collection)
        obj = bpy.data.objects.new('OutsideView', None)
        collection.objects.link(obj)
        bpy.context.view_layer.layer_collection.children[collection.name].exclude = True
        r = json.loads(module.motion_check([probe(obj)], frames=[1], allow_evaluation=True))
        self.assertEqual(r['error']['type'], 'object_not_in_view_layer')
        self.assertNotIn('sampling', r['data'])

    def test_optional_workshop_verification_requires_permission(self):
        from examples.animate_workshop import demonstration, verify_motion
        r = demonstration()
        calls = []
        self.handler('frame_change_pre', lambda *args: calls.append(1))
        denied = json.loads(verify_motion(r['manifest']))
        self.assertEqual(denied['error']['type'], 'evaluation_not_authorized')
        self.assertFalse(calls)
        before = snapshot(list(r['manifest']['objects'].values()))
        report = json.loads(verify_motion(r['manifest'], allow_evaluation=True))
        self.assertTrue(report['ok'], report)
        self.assertEqual(report['data']['completed_samples'], 7)
        self.assertEqual(len(calls), 8)  # Seven samples plus restoration.
        self.assertEqual(snapshot(list(r['manifest']['objects'].values())), before)
        self.assertLessEqual(len(json.dumps(report, separators=(',', ':')).encode()), 3072)

    def test_handlers_changing_timing_do_not_mislabel_samples(self):
        def change_fps(scene, *args):
            scene.render.fps = 30
        self.handler('frame_change_pre', change_fps)
        r = json.loads(module.motion_check([probe(self.obj)], frames=[1], allow_evaluation=True))
        self.assertEqual(r['error']['type'], 'time_settings_changed')
        self.assertEqual(r['data']['completed_samples'], 0)
        self.assertTrue(r['data']['sampling']['restoration_succeeded'])
        self.assertEqual(self.scene.render.fps, 30)  # Not rolled back.

    def test_handlers_changing_sample_frame_are_reported(self):
        def change_frame(scene, *args):
            if scene.frame_current == 1:
                scene.frame_current = 2
        self.handler('frame_change_post', change_frame)
        r = json.loads(module.motion_check([probe(self.obj)], frames=[1], allow_evaluation=True))
        self.assertEqual(r['error']['type'], 'sample_time_changed')
        self.assertEqual(r['data']['completed_samples'], 0)
        self.assertTrue(r['data']['sampling']['restoration_succeeded'])

    def test_unicode_control_names_stable(self):
        self.obj.name = '雪\n\x01🎥'
        a = self.report()
        b = self.report()
        self.assertEqual(a, b)
        self.assertEqual(self.row(a)['subject']['name'], self.obj.name)


if __name__ == '__main__':
    unittest.main()
