# SPDX-License-Identifier: GPL-3.0-or-later
"""Run standalone under blender_no_network.py with AIBALL_TEST_PYTHON set."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aiball3d import isolated_capture as t3
from tests.test_perspective_capture import V, F

class RenderTests(unittest.TestCase):
    def test_analytic_square_and_reproducibility(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as root:
            hashes=[]
            for _ in range(2):
                with t3.capture_perspective(V,F,coordinate_system='WORLD_BU',python_executable=os.environ['AIBALL_TEST_PYTHON'],temp_dir=root,width=72,height=72,target=(0,0,0),camera_position=(0,-10,0)) as c:
                    p=c.calibration
                    self.assertAlmostEqual(p.world_to_pixel((1,0,1))[0],46,places=4)
                    self.assertAlmostEqual(p.world_to_pixel((1,0,1))[1],26,places=4)
                    rows=t3._decode_png(c.png_path.read_bytes(),72,72)
                    mask={(x,y) for y,row in enumerate(rows) for x in range(72) if row[x*4+3]>127}
                    self.assertEqual(mask,{(x,y) for x in range(26,46) for y in range(26,46)})
                    self.assertNotIn('world_to_pixel_2x4',c.metadata)
                    hashes.append(hashlib.sha256(c.png_path.read_bytes()).hexdigest())
                    print('PERSPECTIVE_RENDER',c.metadata['render_s'],c.metadata['peak_rss_kib'],len(mask),flush=True)
                self.assertEqual(os.listdir(root),[])
            self.assertEqual(hashes[0],hashes[1])

    def test_cube_depth_calibration(self):
        from tests.test_isolated_capture import VERTICES, FACES
        with tempfile.TemporaryDirectory(dir='/tmp') as root:
            with t3.capture_perspective(VERTICES,FACES,coordinate_system='WORLD_BU',python_executable=os.environ['AIBALL_TEST_PYTHON'],temp_dir=root,width=96,height=64,target=(0,0,0),camera_position=(0,-10,0)) as c:
                p=c.calibration
                for x,y,z in VERTICES:
                    expected=(48 + 96*x/(.72*(y+10)), 32 - 96*z/(.72*(y+10)))
                    for actual, theory in zip(p.world_to_pixel((x,y,z)),expected):
                        self.assertLess(abs(actual-theory),1e-4)
                self.assertEqual(c.metadata['render_handlers'],0)
            self.assertEqual(os.listdir(root),[])

    def test_auto_fit_and_worker_failure_cleanup(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as root:
            kw=dict(coordinate_system='WORLD_BU',python_executable=os.environ['AIBALL_TEST_PYTHON'],temp_dir=root,width=96,height=64,target=(0,0,0),camera_direction=(1,-2,1))
            with t3.capture_perspective(V,F,**kw) as c:
                self.assertEqual(c.metadata['projection'],'perspective')
                for v in V:
                    x,y=c.calibration.world_to_pixel(v)
                    self.assertTrue(0<x<96 and 0<y<64)
            with self.assertRaises(t3.CaptureError) as error:
                with t3.capture_perspective(V,F,**(kw | dict(python_executable='/bin/false'))): pass
            self.assertEqual(error.exception.code,'worker_failed')
            with self.assertRaises(t3.CaptureError) as error:
                with t3.capture_perspective(V,F,**(kw | dict(timeout_s=.1))): pass
            self.assertEqual(error.exception.code,'worker_timeout')
            self.assertEqual(os.listdir(root),[])

if __name__ == '__main__': unittest.main()
