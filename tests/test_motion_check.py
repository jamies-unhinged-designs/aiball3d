# SPDX-License-Identifier: GPL-3.0-or-later
import json
import math
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from aiball3d import motion_check as module
from aiball3d import _animation_sampling as sampling


P = dict(object=None, bone=None, point='origin', local=None)
C = dict(probe=0, start=1, end=2, height_tolerance=.01, slide_tolerance=.01)


class MotionCheckTests(unittest.TestCase):
    def report(self, **kw):
        args = dict(probes=[P], frames=[1, 2], allow_evaluation=True)
        args.update(kw)
        return json.loads(module.motion_check(**args))

    def test_lazy_import(self):
        subprocess.run([sys.executable, '-S', '-B', '-c',
            'import sys; from aiball3d.motion_check import motion_check; assert "bpy" not in sys.modules'], check=True)

    def test_explicit_permission_precedes_import(self):
        for flag in (False, None, 1, 'yes'):
            with patch.dict(sys.modules, {'bpy': None}):
                r = self.report(allow_evaluation=flag)
            self.assertEqual(r['error']['type'], 'evaluation_not_authorized')
            self.assertNotIn('sampling', r['data'])

    def test_invalid_inputs(self):
        cases = [dict(probes=[]), dict(probes=[P]*9), dict(probes='Object'),
            dict(frames=[]), dict(frames=[1]*2), dict(frames=list(range(33))),
            dict(frames=[True]), dict(frames=[float('nan')]), dict(frames=[10**500]),
            dict(tolerance=-1), dict(tolerance=True), dict(tolerance=float('inf')),
            dict(budget_s=2.1), dict(budget_s=-1), dict(budget_s=float('nan')),
            dict(floor_z=float('inf')), dict(max_speed=0), dict(max_angular_speed=-1),
            dict(contacts=[C]*9), dict(contacts=[dict(C, probe=True)]),
            dict(contacts=[dict(C, start=1.5)]), dict(contacts=[dict(C, end=1)]),
            dict(contacts=[dict(C, slide_tolerance=-1)]),
            dict(probes=[dict(P, point='tail')]), dict(probes=[dict(P, bone='a')]),
            dict(probes=[dict(P, point='local', local=[1, 2, False])]),
            dict(probes=[dict(P, surprise=1)]), dict(probes=[dict(P, point=['origin'])])]
        for kw in cases:
            with self.subTest(kw=kw), patch.dict(sys.modules, {'bpy': None}):
                self.assertIn(self.report(**kw)['error']['type'],
                              ('invalid_input', 'invalid_probe', 'invalid_contact'))

    def test_environment_and_thread(self):
        with patch.dict(sys.modules, {'bpy': None}):
            self.assertEqual(self.report()['error']['type'], 'blender_unavailable')
        for bad_ver in ((5, 1, 0), (5, 4, 0)):
            with self.subTest(bad_ver=bad_ver):
                with patch.dict(sys.modules, {'bpy': NS(app=NS(version=bad_ver))}):
                    self.assertEqual(self.report()['error']['type'], 'unsupported_blender')
        for ok_ver, vstr in (((5, 2, 4), '5.2.4'), ((5, 3, 0), '5.3.0')):
            with self.subTest(ok_ver=ok_ver):
                with patch.dict(sys.modules, {'bpy': NS(app=NS(version=ok_ver, version_string=vstr))}):
                    self.assertEqual(self.report()['error']['type'], 'backend_error')
        results = []
        t = threading.Thread(target=lambda: results.append(self.report()))
        t.start()
        t.join()
        self.assertEqual(results[0]['error']['type'], 'main_thread_required')

    def test_fractional_negative_sorted_validation(self):
        self.assertEqual(sampling.validate([P], [2, -1.25, .5], (), None, None, None, 0, 2), [-1.25, .5, 2])

    def test_sign_invariant_normalized_angle(self):
        self.assertEqual(sampling.angle((2, 0, 0, 0), (-3, 0, 0, 0)), 0)
        self.assertAlmostEqual(sampling.angle((1, 0, 0, 0), (0, 0, 0, 1)), math.pi)
        self.assertIsNone(sampling.angle((0, 0, 0, 0), (1, 0, 0, 0)))

    def metrics(self, frames, values, **kw):
        args = dict(contacts=(), floor_z=None, max_speed=None, max_angular_speed=None,
                    tolerance=.001, seconds_per_frame=.5)
        args.update(kw)
        probes = [dict(subject=dict(uid=1, name='Probe', id_type='OBJECT'))]
        samples = [(f, [(p, q, None)]) for f, p, q in values]
        return module._metrics(probes, frames, samples, **args)

    def test_actual_intervals_and_thresholds(self):
        rows, reasons = self.metrics([1, 3], [(1, (0, 0, 0), (1, 0, 0, 0)),
            (3, (2, 0, -.1), (0, 0, 0, 1))], floor_z=0, max_speed=1, max_angular_speed=3)
        self.assertFalse(reasons)
        self.assertEqual([r['verdict'] for r in rows], ['UNKNOWN', 'FAIL', 'FAIL', 'FAIL'])
        self.assertAlmostEqual(rows[0]['observed']['max_angular_speed'], math.pi)

    def test_partial_cannot_pass_but_witness_can_fail(self):
        values = [(1, (0, 0, -.1), (1, 0, 0, 0))]
        rows, _ = self.metrics([1, 2], values, floor_z=0, max_speed=5)
        self.assertEqual([r['verdict'] for r in rows], ['UNKNOWN', 'FAIL', 'UNKNOWN'])
        rows, _ = self.metrics([1, 2], [(1, (0, 0, 0), None)], floor_z=0)
        self.assertEqual(rows[1]['verdict'], 'UNKNOWN')

    def test_contacts_do_not_bridge_episodes(self):
        frames = [1, 2, 5, 6]
        values = [(f, (x, 0, z), (1, 0, 0, 0)) for f, x, z in
                  [(1, 0, 0), (2, .005, .02), (5, 10, 0), (6, 10.005, 0)]]
        rows, _ = self.metrics(frames, values, contacts=[C, dict(C, start=5, end=6)], floor_z=0)
        self.assertEqual([r['verdict'] for r in rows if r['code'].startswith('CONTACT')], ['PASS', 'FAIL', 'PASS', 'PASS'])
        self.assertAlmostEqual(rows[2]['observed']['max'], .005)

    def test_missing_contact_start_is_unknown(self):
        rows, _ = self.metrics([1, 2], [(2, (0, 0, 0), (1, 0, 0, 0))], contacts=[C])
        self.assertTrue(all(r['verdict'] == 'UNKNOWN' for r in rows))

    def test_numeric_overflow_is_unknown(self):
        rows, reasons = self.metrics([1, 2], [(1, (-1e308, 0, 0), (1, 0, 0, 0)),
            (2, (1e308, 0, 0), (1, 0, 0, 0))], max_speed=1)
        self.assertIn('unmeasurable_velocity', reasons)
        self.assertEqual(rows[-1]['verdict'], 'UNKNOWN')
        module._json(rows)

    def test_bytes_escape_whole_rows_and_totals(self):
        r = module._envelope()
        subject = dict(uid=123, name=sampling.text('雪\n\x01🎥'*100))
        rows = [dict(code='ISSUE', verdict='FAIL', subject=subject, observed=i,
                     expected=0, reason='sample') for i in range(40)]
        first = module._finish(r, rows, set())
        parsed = json.loads(first)
        self.assertLessEqual(len(first.encode()), 3072)
        self.assertTrue(parsed['summary']['observation_complete'])
        self.assertFalse(parsed['summary']['output_complete'])
        self.assertEqual(parsed['summary']['verdict_counts']['FAIL'], 40)
        self.assertEqual(parsed['truncated']['total'], 40)
        self.assertIn('text_limit', parsed['truncated']['reasons'])
        self.assertEqual(first, module._json(parsed))
        for row in parsed['data']['items']:
            self.assertEqual(row['subject']['uid'], 123)
            self.assertTrue(row['subject']['name']['truncated'])

    def test_partial_unknown_totals(self):
        r = json.loads(module._finish(module._envelope(), [], {'budget'}))
        self.assertIsNone(r['truncated']['total'])
        self.assertTrue(r['summary']['counts_are_lower_bounds'])
        self.assertFalse(r['truncated']['complete'])

    def sample(self, *, reader=None, fail_restore=False, budget=2, mismatch=False):
        class Scene:
            session_uid = 1
            render = NS(fps=20, fps_base=1)
            frame_start, frame_end = -20, 150
            frame_current, frame_subframe = 7, .25
            calls = []
            def frame_set(self, frame, subframe=0):
                self.calls.append((frame, subframe))
                if frame == 7 and fail_restore:
                    raise RuntimeError('secret traceback')
                self.frame_current = frame if not mismatch else 9
                self.frame_subframe = subframe
        scene = Scene()
        view = NS(as_pointer=lambda: 2)
        bpy = NS(app=NS(handlers=NS(**{name: [object()] for name in sampling.HANDLERS})))
        with patch.object(sampling, '_read_frame', side_effect=reader or (lambda *a: [])):
            result = sampling.sample(bpy, scene, view, [], [-1.25, 2.5], budget)
        return result, scene.calls

    def test_sampler_negative_frame_and_restore(self):
        (samples, state, reasons, error), calls = self.sample()
        self.assertEqual(calls, [(-2, .75), (2, .5), (7, .25)])
        self.assertEqual(len(samples), 2)
        self.assertTrue(state['restoration_succeeded'])
        self.assertEqual(state['scene_side_effects'], 'possible_not_rolled_back')
        self.assertEqual(state['handlers']['frame_change_pre'], 1)
        self.assertFalse(reasons)
        self.assertIsNone(error)

    def test_original_error_survives_restoration_failure(self):
        (_, state, reasons, error), calls = self.sample(
            reader=sampling.SamplingError('identity_changed'), fail_restore=True)
        self.assertEqual(error, 'identity_changed')
        self.assertEqual(state['restoration_error'], 'restoration_failed')
        self.assertIn('restoration_failed', reasons)
        self.assertEqual(len(calls), 2)

    def test_evaluation_error_sanitized(self):
        (_, state, _, error), _ = self.sample(reader=RuntimeError('secret traceback'))
        self.assertEqual(error, 'evaluation_error')
        self.assertTrue(state['restoration_succeeded'])

    def test_budget_still_restores(self):
        (samples, state, reasons, _), calls = self.sample(budget=0)
        self.assertFalse(samples)
        self.assertEqual(calls, [(7, .25)])
        self.assertTrue(state['restoration_attempted'])
        self.assertTrue(state['evaluation_occurred'])
        self.assertIn('budget', reasons)

    def test_restoration_mismatch(self):
        (_, state, _, error), _ = self.sample(mismatch=True)
        self.assertFalse(state['restoration_succeeded'])
        self.assertEqual(error, 'restoration_mismatch')


if __name__ == '__main__':
    unittest.main()
