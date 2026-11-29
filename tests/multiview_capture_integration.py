# SPDX-License-Identifier: GPL-3.0-or-later
"""Standalone actual bpy rendering: run with the trusted bpy Python path as argv[1]."""
import sys
import tempfile
import unittest
from pathlib import Path

from aiball3d import isolated_capture as t3
from tests.test_isolated_capture import VERTICES, FACES

PYTHON = sys.argv.pop(1)


class MultiViewRendering(unittest.TestCase):
    def test_real_views_sheet_calibration_and_cleanup(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as directory:
            with t3.capture_orthographic_views(VERTICES, FACES, coordinate_system='WORLD_BU',
                    python_executable=PYTHON, temp_dir=directory, width=64, height=48,
                    views=('top', 'front', 'side'), contact_sheet=True) as result:
                self.assertEqual([v for v, _ in result.views], ['top', 'front', 'side'])
                sheet = t3._decode_png(result.contact_sheet_path.read_bytes(), 192, 56)
                paths = [result.contact_sheet_path]
                for i, (name, capture) in enumerate(result.views):
                    paths.append(capture.png_path)
                    rows = t3._decode_png(capture.png_path.read_bytes(), 64, 48)
                    self.assertEqual([r[i*256:(i+1)*256] for r in sheet[8:]], rows)
                    self.assertEqual(capture.metadata['calibration']['width'], 64)
                    x, y = capture.calibration.world_to_pixel((0, 0, 0))
                    self.assertAlmostEqual(x, 32, places=4)
                    self.assertAlmostEqual(y, 24, places=4)
                    self.assertEqual(tuple(capture.calibration.right), t3.VIEWS[name][0])
                    self.assertEqual(tuple(capture.calibration.up), t3.VIEWS[name][1])
                    for point in VERTICES:
                        pixel = capture.calibration.world_to_pixel(point)
                        affine = capture.metadata['world_to_pixel_2x4']
                        for actual, row in zip(pixel, affine):
                            self.assertAlmostEqual(actual, sum(a*b for a, b in zip(row[:3], point)) + row[3], places=5)
                        self.assertTrue(0 < pixel[0] < 64 and 0 < pixel[1] < 48)
                    self.assertFalse(Path('/proc/%s' % capture.metadata['pid']).exists())
                self.assertTrue(all(p.exists() for p in paths))
            self.assertTrue(all(not p.exists() for p in paths))
            self.assertEqual(list(Path(directory).iterdir()), [])


if __name__ == '__main__': unittest.main()
