# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from unittest.mock import patch
from aiball3d import isolated_capture as t3
from aiball3d.perspective_projection import PerspectiveProjection

V = [(-1,0,-1), (1,0,-1), (1,0,1), (-1,0,1)]
F = [(0,1,2,3)]
K = dict(coordinate_system='WORLD_BU', width=100, height=80, target=(0,0,0),
         camera_position=(0,-10,0), camera_direction=None, margin=None, timeout_s=30)

class PerspectiveTests(unittest.TestCase):
    def test_analytic_projection_and_depth(self):
        p = PerspectiveProjection((0,-10,0),(1,0,0),(0,0,1),(0,1,0),.36,100,80)
        self.assertEqual(p.world_to_pixel((0,0,0)), (50,40))
        self.assertAlmostEqual(p.world_to_pixel((1,0,1))[0], 50+100/7.2)
        self.assertAlmostEqual(p.world_to_pixel((1,-5,1))[0], 50+100/3.6)
        with self.assertRaises(ValueError): p.world_to_pixel((0,-10,0))
        with self.assertRaises(ValueError): p.world_to_pixel((0,-11,0))

    def test_projection_denominator_underflow_rejected(self):
        for tan_half_x, depth in ((1e-200, 1e-200), (5e-324, .25)):
            with self.subTest(tan_half_x=tan_half_x, depth=depth):
                p = PerspectiveProjection((0,0,0),(1,0,0),(0,0,1),(0,1,0),
                                          tan_half_x,100,80)
                self.assertGreater(tan_half_x, 0)
                self.assertGreater(depth, 0)
                self.assertEqual(2 * tan_half_x * depth, 0)
                with self.assertRaises(ValueError):
                    p.world_to_pixel((0,depth,0))

    def test_nonfinite_projection_denominator_rejected(self):
        p = PerspectiveProjection((0,0,0),(1,0,0),(0,0,1),(0,1,0),1,100,80)
        with self.assertRaises(ValueError):
            p.world_to_pixel((1,1e308,1))

    def test_nonfinite_projection_scale_rejected(self):
        p = PerspectiveProjection((0,0,0),(1,0,0),(0,0,1),(0,1,0),1e-200,100,80)
        with self.assertRaises(ValueError):
            p.world_to_pixel((0,1e-110,0))

    def test_nonfinite_pixel_coordinates_rejected(self):
        p = PerspectiveProjection((0,0,0),(1,0,0),(0,0,1),(0,1,0),.1,100,80)
        for point in ((1e308,1,0), (-1e308,1,0), (0,1,1e308), (0,1,-1e308)):
            with self.subTest(point=point), self.assertRaises(ValueError):
                p.world_to_pixel(point)

    def test_representable_projection_with_tiny_denominator(self):
        p = PerspectiveProjection((0,0,0),(1,0,0),(0,0,1),(0,1,0),1e-154,1,1)
        x, y = p.world_to_pixel((1e-308,1e-154,0))
        self.assertAlmostEqual(x, 1)
        self.assertEqual(y, .5)

    def test_fit_aspect_and_margin(self):
        for w,h in ((100,80),(80,100)):
            req,_ = t3._perspective_request(V,F,**(K | dict(width=w,height=h,camera_position=None,camera_direction=(0,-1,0),margin=.2)))
            p = PerspectiveProjection(**req['calibration'])
            for v in V:
                x,y=p.world_to_pixel(v)
                self.assertTrue(0 < x < w and 0 < y < h)

    def test_invalid_precedes_worker(self):
        bad = [dict(camera_position=None), dict(camera_direction=(1,0,0)),
               dict(camera_position=(0,0,0)), dict(camera_position=(0,0,10)),
               dict(camera_position=(0,-.05,0)), dict(camera_position=(0,-1,0)),
               dict(width=True), dict(margin=.1), dict(target=(float('nan'),0,0))]
        with patch.object(t3, '_run_worker', side_effect=AssertionError('worker launched')):
            for change in bad:
                with self.subTest(change=change), self.assertRaises(t3.CaptureError):
                    with t3.capture_perspective(V,F,python_executable='/bin/false',temp_dir='/tmp',
                                                **{k:v for k,v in (K | change).items() if k != 'timeout_s'}): pass
            with self.assertRaises(t3.CaptureError):
                with t3.capture_perspective([(0,0,0)]*3,[(0,1,2)],python_executable='/bin/false',temp_dir='/tmp',**K): pass
            with self.assertRaises(t3.CaptureError):
                with t3.capture_perspective(V + [(0,0,0)]*3,F + [(4,5,6)],python_executable='/bin/false',temp_dir='/tmp',**K): pass

    def test_nonorthogonal_calibration_rejected(self):
        with self.assertRaises(ValueError):
            PerspectiveProjection((0,0,0),(1,0,0),(1,0,0),(0,1,0),.36,64,64)
