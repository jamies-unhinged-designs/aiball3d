# SPDX-License-Identifier: GPL-3.0-or-later
import math
import unittest
from aiball3d.ortho_projection import OrthoProjection


class OrthoProjectionTests(unittest.TestCase):
    def make(self, **kwargs):
        options = dict(centre=(10,20,30), right=(1,0,0), up=(0,0,1),
                       span_x=4, span_y=2, width=80, height=20)
        options.update(kwargs)
        return OrthoProjection(**options)

    def test_known_corners_and_depth(self):
        p = self.make()
        self.assertEqual(p.world_to_pixel((8,99,31)), (0,0))
        self.assertEqual(p.world_to_pixel((12,-99,29)), (80,20))
        self.assertEqual(p.world_to_pixel((10,20,30)), (40,10))
        self.assertEqual(p.pixel_to_world(0,0), (8,20,31))
        self.assertEqual(p.pixel_to_world(80,20,depth=3), (12,17,29))

    def test_pixel_centres_and_unclipped_points(self):
        p = self.make()
        self.assertEqual(p.pixel_to_world(.5,.5), (8.025,20,30.95))
        self.assertEqual(p.world_to_pixel((14,20,30)), (120,10))

    def test_oblique_plane_round_trip(self):
        s=math.sqrt(.5)
        p=self.make(right=(s,s,0),up=(0,0,1))
        for point in ((8,21,31),(12,19,29),(10,20,30)):
            depth=sum((a-b)*n for a,b,n in zip(point,p.centre,p.normal))
            restored=p.pixel_to_world(*p.world_to_pixel(point),depth=depth)
            for actual,expected in zip(restored,point):
                self.assertAlmostEqual(actual,expected,places=12)

    def test_world_to_pixel_rejects_dot_product_overflow(self):
        s = math.sqrt(.5)
        p = self.make(centre=(0,0,0), right=(s,s,0))
        for sign in (-1, 1):
            with self.subTest(sign=sign), self.assertRaises(ValueError):
                p.world_to_pixel((sign*1.5e308, sign*1.5e308, 0))

    def test_pixel_to_world_rejects_reconstruction_overflow(self):
        for sign, x in ((-1, -40), (1, 120)):
            p = self.make(centre=(sign*1e308,20,30), span_x=1e308)
            with self.subTest(sign=sign), self.assertRaises(ValueError):
                p.pixel_to_world(x, 10)

    def test_reject_invalid_calibration(self):
        for change in (dict(right=(2,0,0)),dict(up=(1,0,0)),dict(centre=(1,2)),
                       dict(span_x=0),dict(span_y=-1),dict(width=True),
                       dict(height=1.5),dict(width=16385),dict(centre=(0,math.nan,0)),
                       dict(span_x=math.inf),dict(span_x='4'),dict(span_x=10**1000)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.make(**change)

    def test_reject_invalid_queries(self):
        p=self.make()
        for point in ((1,2), (1,2,math.inf),(False,0,0)):
            with self.assertRaises(ValueError): p.world_to_pixel(point)
        for x,y,d in ((math.nan,0,0),(0,math.inf,0),(0,0,'1')):
            with self.assertRaises(ValueError): p.pixel_to_world(x,y,depth=d)

    def test_copies_mutable_inputs(self):
        centre=[10,20,30]
        p=self.make(centre=centre)
        centre[0]=100
        self.assertEqual(p.centre,(10,20,30))
