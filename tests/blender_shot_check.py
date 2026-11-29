# SPDX-License-Identifier: GPL-3.0-or-later
import json, math, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy
from bpy_extras.object_utils import world_to_camera_view
from aiball3d.shot_check import shot_check

class ShotTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.scene = bpy.context.scene
        self.scene.frame_end = 30
        self.camera = bpy.data.objects.new('cam', bpy.data.cameras.new('camdata'))
        self.scene.collection.objects.link(self.camera)
        self.subject = bpy.data.objects.new('subject', None)
        self.scene.collection.objects.link(self.subject)
        self.subject.location = (0, 0, -5)
        self.probes = [dict(object=self.subject, bone=None, point='origin', local=None)]
    def check(self, **kw):
        result = shot_check(self.camera, self.probes, frames=kw.pop('frames', [1]), allow_evaluation=True, **kw)
        self.assertLessEqual(len(result.encode()), 3072)
        return json.loads(result)
    def test_projection_matches_blender(self):
        for mode in ('PERSP', 'ORTHO'):
            for fit in ('AUTO', 'HORIZONTAL', 'VERTICAL'):
                self.camera.data.type = mode
                self.camera.data.sensor_fit = fit
                self.camera.data.shift_x = .2
                self.scene.render.resolution_x = 900
                self.scene.render.resolution_y = 600
                self.scene.render.pixel_aspect_x = 1.3
                r = self.check()
                self.assertTrue(r['ok'], r)
                point = r['data']['items'][0]['observed']
                expected = world_to_camera_view(self.scene, self.camera, self.subject.location)
                self.assertAlmostEqual(point['position'][0], expected.x, places=5)
                self.assertAlmostEqual(point['position'][1], expected.y, places=5)
    def test_clip_and_safe_frame(self):
        for loc, verdict in [((0,0,-5),'PASS'), ((100,0,-5),'FAIL'), ((0,0,2),'FAIL'), ((0,0,-.001),'FAIL'), ((0,0,-2000),'FAIL')]:
            self.subject.location = loc
            self.assertEqual(self.check()['data']['items'][0]['verdict'], verdict)
    def test_roll_and_cut_and_marker(self):
        self.camera.rotation_euler.z = 0
        self.camera.keyframe_insert(data_path='rotation_euler', frame=1)
        self.camera.rotation_euler.z = math.pi/2
        self.camera.keyframe_insert(data_path='rotation_euler', frame=2)
        self.scene.timeline_markers.new('cut', frame=2)
        r = self.check(frames=[1,2], max_angular_speed=1)
        self.assertTrue(any(x['code']=='CAMERA_ANGULAR_SPEED' and x['verdict']=='FAIL' for x in r['data']['items']), r)
        r = self.check(frames=[1,2], cuts=[2], max_angular_speed=1)
        self.assertFalse(any(x['code']=='CAMERA_ANGULAR_SPEED' and x['verdict']=='FAIL' for x in r['data']['items']))
    def test_restoration_and_denial(self):
        self.scene.frame_set(7, subframe=.25)
        r = self.check(frames=[1,2])
        self.assertEqual([self.scene.frame_current, self.scene.frame_subframe], [7,.25])
        self.assertTrue(r['data']['sampling']['restoration_succeeded'])
        r = json.loads(shot_check(self.camera, self.probes, frames=[1]))
        self.assertEqual(r['error']['type'], 'evaluation_not_authorized')
    def test_unsupported_and_occlusion(self):
        self.camera.data.type = 'PANO'
        r = self.check()
        self.assertEqual(r['data']['items'][0]['verdict'], 'UNKNOWN')
        self.assertEqual(r['data']['occlusion'], 'not_checked')

    def test_parented_subject_and_constrained_camera(self):
        parent = bpy.data.objects.new('parent', None)
        self.scene.collection.objects.link(parent)
        parent.location = (1, 0, 0)
        self.subject.parent = parent
        target = bpy.data.objects.new('aim', None)
        self.scene.collection.objects.link(target)
        target.location = (1, 0, -5)
        con = self.camera.constraints.new('TRACK_TO')
        con.target, con.track_axis, con.up_axis = target, 'TRACK_NEGATIVE_Z', 'UP_Y'
        r = self.check()
        self.assertEqual(r['data']['items'][0]['verdict'], 'PASS')
    def test_border_scale_cut_and_invalid(self):
        self.scene.render.use_border = True
        self.assertEqual(self.check()['data']['items'][0]['verdict'], 'UNKNOWN')
        self.scene.render.use_border = False
        self.camera.scale = (2, 2, 2)
        self.assertEqual(self.check()['data']['items'][0]['verdict'], 'UNKNOWN')
        self.camera.scale = (1, 1, 1)
        r = self.check(frames=[1, 3], cuts=[2])
        self.assertIn('cut_coverage_limited', r['truncated']['reasons'])
        self.assertEqual(json.loads(shot_check(None, self.probes, frames=[1], allow_evaluation=True))['error']['type'], 'invalid_camera')
    def test_occluder_does_not_change_point_result(self):
        mesh = bpy.data.meshes.new('wall')
        mesh.from_pydata([(-10,-10,-2),(10,-10,-2),(10,10,-2),(-10,10,-2)], [], [(0,1,2,3)])
        wall = bpy.data.objects.new('wall', mesh)
        self.scene.collection.objects.link(wall)
        r = self.check()
        self.assertEqual(r['data']['items'][0]['verdict'], 'PASS')
        self.assertEqual(r['data']['occlusion'], 'not_checked')
    def test_example_and_rerun(self):
        from examples.animate_camera_shots import build, verify
        self.scene.frame_end = 100
        manifest = build()
        self.assertIs(build(manifest), manifest)
        reports = verify(manifest, allow_evaluation=True)
        self.assertTrue(all(json.loads(report)['ok'] for report in reports.values()))
        self.scene.frame_set(81)
        self.assertAlmostEqual(manifest['Shot_DollyCamera'].evaluated_get(bpy.context.evaluated_depsgraph_get()).location.y, -4)
        self.scene.frame_set(97)
        self.assertAlmostEqual(manifest['Shot_DollyCamera'].evaluated_get(bpy.context.evaluated_depsgraph_get()).location.y, -4)

    def test_speed_fps_base_and_moving_subject(self):
        self.scene.render.fps = 24
        self.scene.render.fps_base = 1.2
        for f, x in [(1, 0), (11, 2)]:
            self.camera.location.x = x
            self.camera.keyframe_insert(data_path='location', frame=f)
            self.subject.location.x = x
            self.subject.keyframe_insert(data_path='location', frame=f)
        r = self.check(frames=[1, 11], max_speed=3)
        speed = next(x for x in r['data']['items'] if x['code']=='CAMERA_SPEED')
        self.assertEqual(speed['verdict'], 'FAIL')
        self.assertAlmostEqual(speed['observed']['max'], 4, places=4)
    def test_bounded_many_samples(self):
        subjects = []
        for i in range(8):
            obj = bpy.data.objects.new('é' * 90 + str(i), None)
            self.scene.collection.objects.link(obj)
            obj.location.z = -5
            subjects.append(dict(object=obj, bone=None, point='origin', local=None))
        self.scene.frame_end = 32
        raw = shot_check(self.camera, subjects, frames=list(range(1,33)), allow_evaluation=True)
        self.assertLessEqual(len(raw.encode()), 3072)
        r = json.loads(raw)
        self.assertFalse(r['summary']['output_complete'])
        self.assertEqual(r['data']['completed_samples'], 32)
        self.assertGreater(r['summary']['observed_rows'], r['truncated']['shown'])

    def _linear_keys(self, obj, path, index, keys):
        for frame, val in keys:
            getattr(obj, path)[index] = val
            obj.keyframe_insert(data_path=path, index=index, frame=frame)
        bag = obj.animation_data.action.layers[0].strips[0].channelbags[0]
        for fc in bag.fcurves:
            for k in fc.keyframe_points:
                k.interpolation = 'LINEAR'
            fc.update()

    def test_phase_pacing_beats_cuts_and_fps(self):
        # 25 fps, fps_base=1.0 -> spf = 0.04 s; phase 1 (1..11): x=0..4 BU (0.4 s -> 10 BU/s)
        # phase 2 (11..21): x=4..6 BU (0.4 s -> 5 BU/s), then cut at 22 to x=26 (no continuous spike!)
        # phase 3 (22..27): hold at x=26 (0 BU/s)
        self.scene.render.fps = 25
        self.scene.render.fps_base = 1.0
        self.scene.frame_end = 30
        self._linear_keys(self.camera, 'location', 0, [(1, 0), (11, 4), (21, 6), (22, 26), (27, 26)])
        phases = [
            dict(name='FastApproach', start=1, end=11, max_avg_speed=12.0),
            dict(name='EaseSettle', start=11, end=21),
            dict(name='CutAndHold', start=21, end=27, max_peak_speed=1.0),
        ]
        beats = [dict(frame=11, name='Arrive'), dict(frame=22, name='PostCut')]
        r = self.check(
            frames=[1, 6, 11, 16, 21, 22, 27],
            cuts=[22],
            phases=phases,
            beats=beats,
        )
        items = r['data']['items']
        p_fast = next(x for x in items if x['code'] == 'PHASE_PACING' and x['subject']['phase'] == 'FastApproach')
        p_ease = next(x for x in items if x['code'] == 'PHASE_PACING' and x['subject']['phase'] == 'EaseSettle')
        p_hold = next(x for x in items if x['code'] == 'PHASE_PACING' and x['subject']['phase'] == 'CutAndHold')
        self.assertEqual(p_fast['verdict'], 'PASS')
        self.assertAlmostEqual(p_fast['observed']['avg_speed'], 10.0, places=4)
        self.assertAlmostEqual(p_fast['observed']['peak_speed'], 10.0, places=4)
        self.assertEqual(p_ease['verdict'], 'UNKNOWN')  # Objective only; no threshold supplied.
        self.assertAlmostEqual(p_ease['observed']['avg_speed'], 5.0, places=4)
        self.assertEqual(p_hold['verdict'], 'PASS')
        self.assertEqual(p_hold['observed']['cuts'], 1)
        self.assertAlmostEqual(p_hold['observed']['peak_speed'], 0.0, places=4)

        b_arrive = next(x for x in items if x['code'] == 'BEAT_PACING' and x['subject']['frame'] == 11)
        self.assertAlmostEqual(b_arrive['observed']['approach_speed'], 10.0, places=4)
        self.assertAlmostEqual(b_arrive['observed']['leave_speed'], 5.0, places=4)
        self.assertAlmostEqual(b_arrive['observed']['speed_delta'], -5.0, places=4)

        b_cut = next(x for x in items if x['code'] == 'BEAT_PACING' and x['subject']['frame'] == 22)
        self.assertTrue(b_cut['observed']['cuts'][0])
        self.assertIsNone(b_cut['observed']['approach_speed'])
        self.assertAlmostEqual(b_cut['observed']['leave_speed'], 0.0, places=4)

        # Changing FPS halves speeds when fps drops from 25 to 12 (25->12.5 equiv via fps_base=2).
        self.scene.render.fps_base = 2.0
        r2 = self.check(frames=[1, 6, 11], phases=[dict(name='FastApproach', start=1, end=11)])
        p2 = next(x for x in r2['data']['items'] if x['code'] == 'PHASE_PACING')
        self.assertAlmostEqual(p2['observed']['avg_speed'], 5.0, places=4)

    def test_mesh_subject_distance_projected_size_and_rate(self):
        bpy.ops.mesh.primitive_cube_add(size=2.0, location=(0, 0, -10))
        cube = bpy.context.object
        self.scene.render.fps = 24
        self.scene.render.fps_base = 1.0
        # Dolly camera closer from z=0 to z=-5 across frames 1..25 (1 second):
        # distance goes from 10 BU to 5 BU -> projected size doubles!
        self._linear_keys(self.camera, 'location', 2, [(1, 0.0), (25, -5.0), (49, -5.0)])
        self.scene.frame_end = 49
        raw = shot_check(
            self.camera,
            [dict(object=cube, bone=None, point='origin', local=None)],
            frames=[1, 13, 25, 37, 49],
            phases=[dict(name='Dolly', start=1, end=25), dict(name='Hold', start=25, end=49)],
            measure_subject_framing=True,
            allow_evaluation=True,
        )
        r = json.loads(raw)
        self.assertTrue(r['summary']['observation_complete'], r)
        framing = next(x for x in r['data']['items'] if x['code'] == 'SUBJECT_FRAMING')
        self.assertAlmostEqual(framing['observed']['dist_range'][0], 5.0, places=4)
        self.assertAlmostEqual(framing['observed']['dist_range'][1], 10.0, places=4)
        self.assertGreater(framing['observed']['cov_range'][1], framing['observed']['cov_range'][0])
        self.assertGreater(framing['observed']['max_size_rate'], 0.05)
        self.assertAlmostEqual(framing['observed']['size_rate_range'][0], 0.0, places=5)

    def test_unavailable_projected_bounds_reported_honestly(self):
        # Empty subject: distance measurable, projected size unavailable.
        r_empty = self.check(frames=[1, 5], measure_subject_framing=True)
        self.assertFalse(r_empty['summary']['observation_complete'])
        self.assertIn('projected_size_unavailable', r_empty['truncated']['reasons'])
        framing = next(x for x in r_empty['data']['items'] if x['code'] == 'SUBJECT_FRAMING')
        self.assertIsNotNone(framing['observed']['dist_range'])
        self.assertEqual(framing['observed']['unavail_reasons'], ['non_mesh_subject'])

        # Mesh behind camera at frame 1, straddling or in front later.
        bpy.ops.mesh.primitive_cube_add(size=2.0, location=(0, 0, 5))
        behind = bpy.context.object
        r_behind = json.loads(shot_check(
            self.camera,
            [dict(object=behind, bone=None, point='origin', local=None)],
            frames=[1, 2],
            measure_subject_framing=True,
            allow_evaluation=True,
        ))
        self.assertIn('projected_size_unavailable', r_behind['truncated']['reasons'])
        f_behind = next(x for x in r_behind['data']['items'] if x['code'] == 'SUBJECT_FRAMING')
        self.assertEqual(f_behind['observed']['unavail_reasons'], ['behind_camera'])

        # Missing phase boundary and out-of-range phase validation.
        r_partial = self.check(frames=[5, 10], phases=[dict(name='Full', start=1, end=20)])
        self.assertIn('phase_coverage_limited', r_partial['truncated']['reasons'])
        r_oob = json.loads(shot_check(
            self.camera, self.probes, frames=[1, 2],
            phases=[dict(name='Bad', start=1, end=999)], allow_evaluation=True,
        ))
        self.assertEqual(r_oob['error']['type'], 'invalid_input')


if __name__ == '__main__': unittest.main()

