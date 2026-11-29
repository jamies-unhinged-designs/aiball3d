# SPDX-License-Identifier: GPL-3.0-or-later
import json
import math
import sys
import unittest
from unittest.mock import patch

from aiball3d import _shot_math as m
from aiball3d.shot_check import shot_check


class ShotMathTests(unittest.TestCase):
    def test_point_and_clipping(self):
        a = m.point_result(.5, .5, 2, 1, 3, .05)
        self.assertTrue(a['inside_safe_frame'] and a['inside_clip'])
        self.assertFalse(m.point_result(.01, .5, 2, 1, 3, .05)['inside_safe_frame'])
        for z in (-1, .5, 4):
            self.assertFalse(m.point_result(.5, .5, z, 1, 3, 0)['inside_clip'])

    def test_cut(self):
        self.assertTrue(m.crosses_cut(1, 2, [2]))
        self.assertFalse(m.crosses_cut(2, 3, [2]))

    def test_denial(self):
        r = json.loads(shot_check(None, [], frames=[]))
        self.assertEqual(r['error']['type'], 'evaluation_not_authorized')
        self.assertLessEqual(len(json.dumps(r).encode()), 3072)

    def test_validation_before_import(self):
        r = json.loads(shot_check(None, [], frames=[], allow_evaluation=True))
        self.assertEqual(r['error']['type'], 'invalid_input')

    def test_pacing_input_validation_before_import(self):
        probe = dict(object=None, bone=None, point='origin', local=None)
        cases = [
            dict(phases='bad'),
            dict(phases=[dict(name='A', start=5, end=5)]),
            dict(phases=[dict(name='A', start=1, end=5), dict(name='A', start=6, end=10)]),
            dict(phases=[dict(name='A', start=1, end=5, min_avg_speed=5, max_avg_speed=2)]),
            dict(phases=[dict(name='', start=1, end=5)]),
            dict(beats='bad'),
            dict(beats=[1, 1]),
            dict(beats=[dict(frame=1, max_speed_change=-1)]),
            dict(measure_subject_framing='yes'),
            dict(max_phase_avg_speed=0),
            dict(max_phase_peak_speed=-2),
            dict(max_projected_size_rate=float('nan')),
        ]
        for kw in cases:
            with self.subTest(kw=kw), patch.dict(sys.modules, {'bpy': None}):
                r = json.loads(shot_check(None, [probe], frames=[1, 2], allow_evaluation=True, **kw))
                self.assertEqual(r['error']['type'], 'invalid_input')

    def test_projected_bounds_math(self):
        corners = [
            (0.25, 0.25, 4.0), (0.75, 0.25, 4.0), (0.25, 0.75, 4.0), (0.75, 0.75, 4.0),
            (0.25, 0.25, 6.0), (0.75, 0.25, 6.0), (0.25, 0.75, 6.0), (0.75, 0.75, 6.0),
        ]
        res, err = m.projected_bounds_result(corners, 0.1, 100.0, is_persp=True)
        self.assertIsNone(err)
        self.assertAlmostEqual(res['projected_width'], 0.5)
        self.assertAlmostEqual(res['projected_height'], 0.5)
        self.assertAlmostEqual(res['screen_coverage'], 0.25)

        behind = [(0.5, 0.5, -1.0)] * 8
        res, err = m.projected_bounds_result(behind, 0.1, 100.0, is_persp=True)
        self.assertIsNone(res)
        self.assertEqual(err, 'behind_camera')

        straddle = [(0.5, 0.5, -1.0)] * 4 + [(0.5, 0.5, 2.0)] * 4
        res, err = m.projected_bounds_result(straddle, 0.1, 100.0, is_persp=True)
        self.assertIsNone(res)
        self.assertEqual(err, 'straddles_camera_plane')

        out_clip = [(0.2, 0.2, 200.0)] * 4 + [(0.8, 0.8, 205.0)] * 4
        res, err = m.projected_bounds_result(out_clip, 0.1, 100.0, is_persp=True)
        self.assertIsNone(err)
        self.assertFalse(res['in_clip'])
        self.assertEqual(res['screen_coverage'], 0.0)

    def test_phase_pacing_time_weighted_and_cuts(self):
        # Unequal intervals: (1->3: dt=1s, dist=2 -> speed=2), (3->11: dt=4s, dist=20 -> speed=5)
        # Time-weighted avg = 22 / 5 = 4.4 (not unweighted 3.5).
        intervals = [
            dict(f0=1, f1=3, dt=1.0, crossed_cut=False, distance=2.0, speed=2.0, angle=0.0, angular_speed=0.0),
            dict(f0=3, f1=11, dt=4.0, crossed_cut=False, distance=20.0, speed=5.0, angle=0.0, angular_speed=0.0),
            dict(f0=11, f1=12, dt=0.5, crossed_cut=True, distance=100.0, speed=200.0, angle=1.0, angular_speed=2.0),
        ]
        phase = dict(name='Approach', start=1, end=12)
        obs, exp, verdict, _, complete = m.phase_pacing(phase, intervals, [1, 3, 11, 12], [1, 3, 11, 12])
        self.assertTrue(complete)
        self.assertEqual(verdict, 'UNKNOWN')
        self.assertIsNone(exp)
        self.assertAlmostEqual(obs['avg_speed'], 4.4)
        self.assertAlmostEqual(obs['peak_speed'], 5.0)
        self.assertEqual(obs['cuts'], 1)

        _, _, pass_v, _, _ = m.phase_pacing(dict(phase, max_avg_speed=5.0), intervals, [1, 3, 11, 12], [1, 3, 11, 12])
        self.assertEqual(pass_v, 'PASS')
        _, _, fail_v, _, _ = m.phase_pacing(dict(phase, max_avg_speed=4.0), intervals, [1, 3, 11, 12], [1, 3, 11, 12])
        self.assertEqual(fail_v, 'FAIL')

    def test_beat_pacing_and_cut_boundary(self):
        intervals = [
            dict(f0=1, f1=10, dt=1.0, crossed_cut=False, distance=4.0, speed=4.0, angle=0.0, angular_speed=0.0),
            dict(f0=10, f1=20, dt=1.0, crossed_cut=False, distance=1.0, speed=1.0, angle=0.0, angular_speed=0.0),
            dict(f0=20, f1=21, dt=0.1, crossed_cut=True, distance=50.0, speed=500.0, angle=0.0, angular_speed=0.0),
            dict(f0=21, f1=30, dt=1.0, crossed_cut=False, distance=2.0, speed=2.0, angle=0.0, angular_speed=0.0),
        ]
        obs, _, verdict, _, complete = m.beat_pacing(dict(frame=10, max_speed_change=2.0), intervals, [1, 10, 20, 21, 30])
        self.assertTrue(complete)
        self.assertAlmostEqual(obs['approach_speed'], 4.0)
        self.assertAlmostEqual(obs['leave_speed'], 1.0)
        self.assertAlmostEqual(obs['speed_delta'], -3.0)
        self.assertEqual(verdict, 'FAIL')

        cut_obs, _, cut_v, cut_r, cut_complete = m.beat_pacing(dict(frame=21), intervals, [1, 10, 20, 21, 30])
        self.assertFalse(cut_complete)
        self.assertIsNone(cut_obs['approach_speed'])
        self.assertAlmostEqual(cut_obs['leave_speed'], 2.0)
        self.assertTrue(cut_obs['cuts'][0])
        self.assertEqual(cut_v, 'UNKNOWN')
        self.assertEqual(cut_r, 'beat_cut_boundary')

    def test_environment_version_gate(self):
        from types import SimpleNamespace as NS
        probe = dict(object=None, bone=None, point='origin', local=None)
        with patch.dict(sys.modules, {'bpy': None}):
            r = json.loads(shot_check(None, [probe], frames=[1, 2], allow_evaluation=True))
        self.assertEqual(r['error']['type'], 'blender_unavailable')
        for bad_ver in ((5, 1, 0), (5, 4, 0)):
            with self.subTest(bad_ver=bad_ver):
                with patch.dict(sys.modules, {'bpy': NS(app=NS(version=bad_ver))}):
                    r = json.loads(shot_check(None, [probe], frames=[1, 2], allow_evaluation=True))
                self.assertEqual(r['error']['type'], 'unsupported_blender')
        extras = NS(object_utils=NS(world_to_camera_view=None))
        for ok_ver, vstr in (((5, 2, 4), '5.2.4'), ((5, 3, 0), '5.3.0')):
            with self.subTest(ok_ver=ok_ver):
                with patch.dict(sys.modules, {
                    'bpy': NS(app=NS(version=ok_ver, version_string=vstr)),
                    'bpy_extras': extras,
                    'bpy_extras.object_utils': extras.object_utils,
                    'mathutils': NS(Vector=None),
                }):
                    r = json.loads(shot_check(None, [probe], frames=[1, 2], allow_evaluation=True))
                self.assertEqual(r['error']['type'], 'backend_error')


if __name__ == '__main__':
    unittest.main()
