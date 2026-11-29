# SPDX-License-Identifier: GPL-3.0-or-later
"""Standalone T3 integration; no bpy in this client. Set AIBALL_TEST_PYTHON.

Run with blender_no_network.py and external resource limits. Every worker is
fresh. Retained evidence is optional via AIBALL_TEST_EVIDENCE (temporary only).
"""
import hashlib
import itertools
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aiball3d import isolated_capture as t3
from tests.test_isolated_capture import VERTICES, FACES

PYTHON = os.environ.get('AIBALL_TEST_PYTHON', sys.executable)
EVIDENCE = os.environ.get('AIBALL_TEST_EVIDENCE')


class IsolatedCaptureIntegration(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.kw = dict(coordinate_system='WORLD_BU', python_executable=PYTHON,
                       temp_dir=self.root, view='top', centre=(0, 0, 0),
                       span_x=4, width=64, height=64)
        self.source = self.root / 'source.json'
        self.source.write_text(json.dumps([VERTICES, FACES]))
        self.before = self.source.read_bytes()

    def capture(self, **changes):
        return t3.capture_orthographic(VERTICES, FACES, **(self.kw | changes))

    def verify(self, capture, expected):
        p = capture.calibration
        rows = t3._decode_png(capture.png_path.read_bytes(), p.width, p.height)
        mask = {(x, y) for y, row in enumerate(rows) for x in range(p.width) if row[x * 4 + 3] > 127}
        self.assertEqual(mask, expected)
        self.assertTrue(all(row[x * 4 + 3] in (0, 255) for row in rows for x in range(p.width)))
        self.assertNotEqual(capture.metadata['pid'], os.getpid())
        self.assertFalse(Path(f"/proc/{capture.metadata['pid']}").exists())
        self.assertEqual(capture.metadata['render_addons'], 0)
        self.assertEqual(capture.metadata['render_handlers'], 0)
        worst_px = 0.
        for xyz in VERTICES:
            delta = [a - b for a, b in zip(xyz, p.centre)]
            expected_px = (p.width * (.5 + sum(a*b for a,b in zip(delta,p.right))/4),
                           p.height * (.5 - sum(a*b for a,b in zip(delta,p.up))/(4*p.height/p.width)))
            for a,b in zip(p.world_to_pixel(xyz), expected_px):
                worst_px = max(worst_px,abs(a-b))
                self.assertLess(abs(a-b),1e-4)
            affine = capture.metadata['world_to_pixel_2x4']
            measured = tuple(sum(a*b for a,b in zip(row[:3],xyz)) + row[3] for row in affine)
            for a, b in zip(measured, expected_px): self.assertLess(abs(a-b),1e-4)
            restored = p.pixel_to_world(*measured, depth=sum(a*b for a,b in zip(delta,p.normal)))
            for a,b in zip(restored,xyz): self.assertAlmostEqual(a,b,places=6)
        print('T3_CAPTURE', json.dumps(capture.metadata | {'png_bytes': capture.png_path.stat().st_size,
              'mask_area': len(mask), 'edge_error_px': 0, 'vertex_error_px': worst_px}), flush=True)
        return hashlib.sha256(b''.join(rows)).hexdigest()

    def assert_clean(self):
        self.assertEqual(list(self.root.iterdir()), [self.source])
        self.assertEqual(self.source.read_bytes(), self.before)

    def test_cube_top_deterministic_three_fresh_workers(self):
        hashes, png_hashes = [], []
        for i in range(3):
            with self.capture() as capture:
                hashes.append(self.verify(capture, {(x,y) for x in range(16,48) for y in range(16,48)}))
                png_hashes.append(hashlib.sha256(capture.png_path.read_bytes()).hexdigest())
                if EVIDENCE and i == 0:
                    destination = Path(EVIDENCE)
                    destination.mkdir(exist_ok=True, parents=True)
                    shutil.copyfile(capture.png_path, destination / 'cube-top.png')
                    (destination / 'cube-top-calibration.json').write_text(json.dumps(capture.metadata, indent=2))
            self.assert_clean()
        self.assertEqual(len(set(hashes)), 1)
        self.assertEqual(len(set(png_hashes)), 1)
        print('T3_DETERMINISM', json.dumps(dict(raw_sha256=hashes[0],png_sha256=png_hashes[0],repeats=3)),flush=True)

    def test_landscape(self):
        with self.capture(width=96, height=64) as capture:
            self.verify(capture, {(x,y) for x in range(24,72) for y in range(8,56)})
            self.assertAlmostEqual(capture.calibration.span_y, 8/3, places=6)
        self.assert_clean()

    def test_portrait(self):
        with self.capture(width=64, height=96) as capture:
            self.verify(capture, {(x,y) for x in range(16,48) for y in range(32,64)})
            self.assertEqual(capture.calibration.span_y, 6)
        self.assert_clean()

    def test_front_and_side(self):
        for view in ('front', 'side'):
            with self.capture(view=view) as capture:
                self.verify(capture, {(x,y) for x in range(16,48) for y in range(16,48)})
            self.assert_clean()

    def test_auto_transformed_geometry_views_calibration_and_cleanup(self):
        vertices = [(5 + 2*x, -3 + y, 7 + 0.5*z) for x, y, z in VERTICES]
        hashes = []
        for view in ('front', 'side', 'top', 'top'):
            with t3.capture_orthographic(vertices, FACES, **(self.kw | dict(
                    view=view, centre=None, span_x=None, margin=.25,
                    width=96, height=64))) as capture:
                p = capture.calibration
                self.assertEqual(p.centre, (5, -3, 7))
                right, up = t3.VIEWS[view]
                self.assertEqual((p.right, p.up), (right, up))
                points = [p.world_to_pixel(v) for v in vertices]
                for xyz, (x, y) in zip(vertices, points):
                    self.assertTrue(0 < x < 96 and 0 < y < 64)
                    affine = capture.metadata['world_to_pixel_2x4']
                    for actual, row in zip((x, y), affine):
                        self.assertAlmostEqual(actual, sum(a*b for a,b in zip(row[:3], xyz))+row[3], places=4)
                rows = t3._decode_png(capture.png_path.read_bytes(), 96, 64)
                pixels = [(x, y) for y, row in enumerate(rows) for x in range(96) if row[x*4+3]]
                self.assertTrue(pixels)
                for axis in (0, 1):
                    self.assertLess(abs(min(p[axis] for p in pixels) - min(p[axis] for p in points)), 1.1)
                    self.assertLess(abs(max(p[axis] for p in pixels)+1 - max(p[axis] for p in points)), 1.1)
                if view == 'top': hashes.append(hashlib.sha256(capture.png_path.read_bytes()).hexdigest())
                path = capture.png_path
            self.assertFalse(path.exists())
            self.assert_clean()
        self.assertEqual(hashes[0], hashes[1])

    def test_explicit_off_centre_frame(self):
        with self.capture(centre=(.5, -.5, 0)) as capture:
            self.verify(capture, {(x,y) for x in range(8,40) for y in range(8,40)})
        self.assert_clean()

    def test_real_blender_timeout_cleanup(self):
        with self.assertRaises(t3.CaptureError) as cm:
            with self.capture(timeout_s=.1): self.fail('must time out')
        self.assertEqual(cm.exception.code, 'worker_timeout')
        self.assert_clean()

    def test_triangle_and_input_preservation(self):
        vertices = [(-1,-1,0),(1,-1,0),(0,1,0)]
        faces = [(0,1,2)]
        before = json.dumps([vertices,faces])
        with t3.capture_orthographic(vertices,faces,**self.kw) as capture:
            rows=t3._decode_png(capture.png_path.read_bytes(),64,64)
            area=sum(row[x*4+3]>127 for row in rows for x in range(64))
            self.assertEqual(area,512)
        self.assertEqual(before,json.dumps([vertices,faces]))
        self.assert_clean()

    def test_parent_profile_and_pythonpath_are_not_inherited(self):
        scripts = self.root / 'parent-profile'
        (scripts / 'startup').mkdir(parents=True)
        (scripts / 'startup' / 'poison.py').write_text('raise RuntimeError("parent profile loaded")')
        (scripts / 'sitecustomize.py').write_text('raise RuntimeError("parent Python path loaded")')
        with patch.dict(os.environ, BLENDER_USER_SCRIPTS=str(scripts),
                        BLENDER_USER_CONFIG=str(scripts), PYTHONPATH=str(scripts)):
            with self.capture() as capture:
                self.verify(capture, {(x,y) for x in range(16,48) for y in range(16,48)})
        shutil.rmtree(scripts)
        self.assert_clean()


if __name__ == '__main__': unittest.main(verbosity=2)
