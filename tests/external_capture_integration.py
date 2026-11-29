# SPDX-License-Identifier: GPL-3.0-or-later
"""Run as a standalone client under the network-denying test launcher."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aiball3d import external_capture as external, capture_packet
from aiball3d.view_capture import view_capture
from aiball3d.isolated_capture import CaptureError, _decode_png
from tests.test_capture_geometry import packet


class ExternalCaptureIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.data = capture_packet.dumps(packet())
        self.kw = dict(python_executable=os.environ['AIBALL_TEST_PYTHON'], temp_dir=self.root, width=64, height=48)

    def test_multiview_sheet_and_calibration(self):
        with external.capture_packet_views(self.data, **self.kw, views=('top', 'front', 'side'), contact_sheet=True) as result:
            self.assertEqual(result.source_mesh, packet()['source_mesh'])
            sheet = _decode_png(result.contact_sheet_path.read_bytes(), 192, 56)
            paths = [result.contact_sheet_path]
            for i, (name, c) in enumerate(result.views):
                paths.append(c.png_path)
                rows = _decode_png(c.png_path.read_bytes(), 64, 48)
                self.assertEqual([row[i*256:(i+1)*256] for row in sheet[8:]], rows)
                self.assertEqual(c.metadata['view'], name)
                for p in packet()['vertices']:
                    actual = c.calibration.world_to_pixel(p)
                    for x, row in zip(actual, c.metadata['world_to_pixel_2x4']):
                        self.assertAlmostEqual(x, sum(a*b for a,b in zip(row[:3],p)) + row[3], places=5)
            self.assertTrue(all(p.exists() for p in paths))
        self.assertTrue(all(not p.exists() for p in paths))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_perspective_and_cleanup(self):
        with external.capture_packet_perspective(self.data, **self.kw, target=(0,0,0), camera_position=(0,-10,0)) as result:
            name, c = result.views[0]
            self.assertEqual(name, 'perspective')
            self.assertEqual(c.metadata['projection'], 'perspective')
            self.assertNotIn('world_to_pixel_2x4', c.metadata)
            self.assertAlmostEqual(c.calibration.world_to_pixel((0,0,0))[0], 32, places=4)
            path = c.png_path
            self.assertTrue(path.exists())
        self.assertFalse(path.exists())
        self.assertEqual(list(self.root.iterdir()), [])

    def test_worker_failure_and_timeout_cleanup(self):
        for override, code in ((dict(python_executable='/bin/false'), 'worker_failed'), (dict(timeout_s=.1), 'worker_timeout')):
            with self.subTest(code=code), self.assertRaises(CaptureError) as error:
                kw = dict(python_executable=self.kw['python_executable'], temp_dir=self.root, size=64)
                with view_capture(self.data, **(kw | override), views=('top', 'persp'), silhouette=True, sheet=True): pass
            self.assertEqual(error.exception.code, code)
            self.assertEqual(list(self.root.iterdir()), [])

    def test_persistent_mixed_and_perspective(self):
        out = self.root / 'published'
        out.mkdir()
        scratch = self.root / 'scratch'
        scratch.mkdir()
        kw = dict(python_executable=self.kw['python_executable'], temp_dir=scratch, size=64)
        with view_capture(self.data, **kw, out_dir=out, views=('front', 'side', 'top', 'persp'), sheet=True, silhouette=True) as result:
            captures = result.views
            paths = [c.png_path for _, c in captures] + [p for _, p in result.silhouette_paths] + [result.contact_sheet_path]
            self.assertEqual(len(paths), 9)
            for name, capture in captures:
                _decode_png(capture.png_path.read_bytes(), 64, 64)
                self.assertIsNotNone(capture.calibration)
                if name == 'persp':
                    self.assertEqual(capture.metadata['projection'], 'perspective')
                else:
                    self.assertEqual(capture.metadata['view'], name)
        self.assertTrue(all(p.is_file() for p in paths))
        self.assertEqual(list(scratch.iterdir()), [])
        out2 = self.root / 'perspective'
        out2.mkdir()
        with self.assertRaisesRegex(RuntimeError, 'caller'):
            with view_capture(self.data, **kw, out_dir=out2, views=('persp',), projection='perspective', target=(0, 0, 0), camera_direction=(1, -2, 1), silhouette=True) as result:
                perspective_path = result.views[0][1].png_path
                self.assertEqual(result.views[0][1].metadata['projection'], 'perspective')
                raise RuntimeError('caller')
        self.assertTrue(perspective_path.is_file())
        self.assertEqual(list(scratch.iterdir()), [])
        for override, code in ((dict(python_executable='/bin/false'), 'worker_failed'), (dict(timeout_s=.1), 'worker_timeout')):
            failed = self.root / code
            failed.mkdir()
            with self.assertRaises(CaptureError) as error:
                with view_capture(self.data, **(kw | override), out_dir=failed, views=('top',)): pass
            self.assertEqual(error.exception.code, code)
            self.assertEqual(list(failed.iterdir()), [])
            self.assertEqual(list(scratch.iterdir()), [])

    def test_view_capture_manual_and_auto_perspective(self):
        kw = dict(python_executable=self.kw['python_executable'], temp_dir=self.root, size=64)
        with view_capture(self.data, **kw, views=('front', 'top'), centre=(0, 0, 0),
                          span_x=4, sheet=True) as result:
            paths = [c.png_path for _, c in result.views] + [result.contact_sheet_path]
            for _, capture in result.views:
                self.assertAlmostEqual(capture.calibration.span_x, 4)
                self.assertEqual(capture.calibration.world_to_pixel((0, 0, 0)), (32, 32))
            self.assertTrue(all(p.exists() for p in paths))
        self.assertTrue(all(not p.exists() for p in paths))
        with self.assertRaisesRegex(RuntimeError, 'caller'):
            with view_capture(self.data, **kw, views=('persp',), projection='perspective',
                              target=(0, 0, 0), camera_direction=(1, -2, 1), margin=.1) as result:
                path = result.views[0][1].png_path
                self.assertEqual(result.views[0][1].metadata['projection'], 'perspective')
                self.assertTrue(path.exists())
                raise RuntimeError('caller')
        self.assertFalse(path.exists())
        self.assertEqual(list(self.root.iterdir()), [])

        with view_capture(self.data, **kw, views=('top',), margin=.2) as result:
            self.assertEqual(result.views[0][1].metadata['view'], 'top')
        with view_capture(self.data, **kw, views=('persp',), projection='perspective',
                          target=(0, 0, 0), camera_position=(0, -10, 0)) as result:
            self.assertAlmostEqual(result.views[0][1].calibration.world_to_pixel((0, 0, 0))[0], 32)

    def test_mixed_views_order_sheet_masks_and_framing(self):
        kw = dict(python_executable=self.kw['python_executable'], temp_dir=self.root, size=64)
        fixtures = [(packet(), ('front', 'side', 'top', 'persp'), {}),
                    (packet(), ('persp', 'top'), dict(target=(0, 0, 0), camera_position=(0, -10, 0)))]
        fixtures[0][0]['vertices'] = [(x + 3, y - 2, z + 1) for x, y, z in fixtures[0][0]['vertices']]
        fixtures[1][0]['vertices'] = [(x * (1.5 if z > 0 else .5), y, z)
                                       for x, y, z in fixtures[1][0]['vertices']]
        for fixture, order, options in fixtures:
            with self.subTest(order=order):
                with view_capture(capture_packet.dumps(fixture), **kw, views=order,
                                  sheet=True, silhouette=True, **options) as result:
                    self.assertEqual(tuple(name for name, _ in result.views), order)
                    self.assertEqual(tuple(name for name, _ in result.silhouette_paths), order)
                    self.assertFalse(hasattr(result, 'sheet_calibration'))
                    sheet = _decode_png(result.contact_sheet_path.read_bytes(), 64 * len(order), 72)
                    masks = dict(result.silhouette_paths)
                    paths = [result.contact_sheet_path, *masks.values()]
                    for index, (name, capture) in enumerate(result.views):
                        paths.append(capture.png_path)
                        source = _decode_png(capture.png_path.read_bytes(), 64, 64)
                        mask = _decode_png(masks[name].read_bytes(), 64, 64)
                        self.assertEqual([row[index*256:(index+1)*256] for row in sheet[8:]], source)
                        pixels = set()
                        for src, dst in zip(source, mask):
                            for x in range(64):
                                pixel = dst[x*4:x*4+4]
                                pixels.add(pixel)
                                self.assertEqual(pixel[0] != 0, src[x*4+3] != 0)
                        self.assertEqual(pixels, {b'\0\0\0\xff', b'\xff\xff\xff\xff'})
                        if name == 'persp':
                            self.assertEqual(capture.metadata['projection'], 'perspective')
                            self.assertNotIn('world_to_pixel_2x4', capture.metadata)
                            if not options:
                                x, y = capture.calibration.world_to_pixel((3, -2, 1))
                                self.assertAlmostEqual(x, 32, places=4)
                                self.assertAlmostEqual(y, 32, places=4)
                            for vertex in fixture['vertices']:
                                x, y = capture.calibration.world_to_pixel(vertex)
                                self.assertTrue(0 <= x <= 64 and 0 <= y <= 64)
                                if options:
                                    vx, vy, vz = vertex
                                    self.assertAlmostEqual(x, 32 + 32 * vx / (.36 * (vy + 10)), places=4)
                                    self.assertAlmostEqual(y, 32 - 32 * vz / (.36 * (vy + 10)), places=4)
                        else:
                            self.assertEqual(capture.metadata['view'], name)
                            for vertex in fixture['vertices']:
                                actual = capture.calibration.world_to_pixel(vertex)
                                for value, row in zip(actual, capture.metadata['world_to_pixel_2x4']):
                                    self.assertAlmostEqual(value, sum(a*b for a,b in zip(row[:3], vertex)) + row[3], places=5)
                    self.assertTrue(all(path.exists() for path in paths))
                self.assertTrue(all(not path.exists() for path in paths))
                self.assertEqual(list(self.root.iterdir()), [])

    def test_silhouette_cube_and_asymmetric_perspective(self):
        kw = dict(python_executable=self.kw['python_executable'], temp_dir=self.root, size=64)
        with view_capture(self.data, **kw, views=('top',), centre=(0, 0, 0), span_x=4) as result:
            baseline = result.views[0][1].png_path.read_bytes()
            self.assertEqual(result.silhouette_paths, ())
        with view_capture(self.data, **kw, views=('front', 'side', 'top'),
                          centre=(0, 0, 0), span_x=4, silhouette=True) as result:
            paths = dict(result.silhouette_paths)
            self.assertEqual(list(paths), ['front', 'side', 'top'])
            for name, capture in result.views:
                original = capture.png_path.read_bytes()
                source = _decode_png(original, 64, 64)
                mask = _decode_png(paths[name].read_bytes(), 64, 64)
                for y in range(64):
                    for x in range(64):
                        pixel = mask[y][x*4:x*4+4]
                        expected = b'\xff\xff\xff\xff' if 16 <= x < 48 and 16 <= y < 48 else b'\0\0\0\xff'
                        self.assertEqual(pixel, expected)
                        self.assertEqual(pixel[0] != 0, source[y][x*4+3] != 0)
                self.assertEqual(capture.calibration.world_to_pixel((0, 0, 0)), (32, 32))
                self.assertEqual(capture.png_path.read_bytes(), original)
                if name == 'top':
                    self.assertEqual(original, baseline)
            saved = list(paths.values())
        self.assertTrue(all(not path.exists() for path in saved))
        asymmetric = packet()
        asymmetric['vertices'] = [(x * (1.5 if z > 0 else .5), y, z) for x, y, z in asymmetric['vertices']]
        with self.assertRaisesRegex(RuntimeError, 'caller'):
            with view_capture(capture_packet.dumps(asymmetric), **kw, views=('persp',),
                              projection='perspective', target=(0, 0, 0),
                              camera_direction=(1, -2, 1), silhouette=True) as result:
                name, capture = result.views[0]
                self.assertEqual(name, 'perspective')
                path = result.silhouette_paths[0][1]
                source = _decode_png(capture.png_path.read_bytes(), 64, 64)
                mask = _decode_png(path.read_bytes(), 64, 64)
                values = set()
                for src, row in zip(source, mask):
                    for x in range(64):
                        pixel = row[x*4:x*4+4]
                        values.add(pixel)
                        self.assertEqual(pixel[0] != 0, src[x*4+3] != 0)
                self.assertEqual(values, {b'\0\0\0\xff', b'\xff\xff\xff\xff'})
                raise RuntimeError('caller')
        self.assertFalse(path.exists())
        self.assertEqual(list(self.root.iterdir()), [])

if __name__ == '__main__': unittest.main()
