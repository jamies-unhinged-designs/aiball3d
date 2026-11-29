# SPDX-License-Identifier: GPL-3.0-or-later
"""Multi-view orchestration, output ordering and cleanup without Blender."""
from contextlib import contextmanager
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from aiball3d import isolated_capture as t3
from tests.test_isolated_capture import VERTICES, FACES, png


class MultiViewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.kw = dict(coordinate_system='WORLD_BU', python_executable='/trusted/python',
                       temp_dir=self.root, width=16, height=16)

    def fake(self, vertices, faces, **kw):
        @contextmanager
        def capture():
            with tempfile.TemporaryDirectory(dir=self.root) as directory:
                path = Path(directory) / 'capture.png'
                path.write_bytes(png())
                yield t3.Capture(path, kw['view'], {'view': kw['view']})
        return capture()

    def test_order_sheet_labels_and_cleanup(self):
        with patch.object(t3, 'capture_orthographic', self.fake):
            with t3.capture_orthographic_views(VERTICES, FACES, **self.kw,
                                              views=['top', 'front'], contact_sheet=True) as result:
                self.assertEqual([name for name, _ in result.views], ['top', 'front'])
                self.assertEqual([c.calibration for _, c in result.views], ['top', 'front'])
                paths = [c.png_path for _, c in result.views] + [result.contact_sheet_path]
                rows = t3._decode_png(paths[-1].read_bytes(), 38, 24)
                self.assertEqual(rows[1][:4], b'\0\0\0\xff')  # T label
                self.assertEqual(rows[1][19*4:19*4+4], b'\0\0\0\xff')  # F label
                self.assertEqual(rows[8][:64], bytes([255])*64)
            self.assertTrue(all(not p.exists() for p in paths))
            self.assertEqual(list(self.root.iterdir()), [])

    def test_default_and_no_sheet(self):
        with patch.object(t3, 'capture_orthographic', self.fake):
            with t3.capture_orthographic_views(VERTICES, FACES, **self.kw) as result:
                self.assertEqual([v for v, _ in result.views], ['front', 'side', 'top'])
                self.assertIsNone(result.contact_sheet_path)

    def test_preflight_rejects_before_launch(self):
        for views in ([], ['top', 'top'], ['perspective'], 'top', [None], ['top']*4):
            with self.subTest(views=views), patch.object(t3, 'capture_orthographic') as launch:
                with self.assertRaises(t3.CaptureError):
                    with t3.capture_orthographic_views(VERTICES, FACES, **self.kw, views=views): pass
                launch.assert_not_called()
        # Triangle is visible from top but edge-on from front.
        with patch.object(t3, 'capture_orthographic') as launch:
            with self.assertRaises(t3.CaptureError) as cm:
                with t3.capture_orthographic_views([(0,0,0), (1,0,0), (0,1,0)], [(0,1,2)],
                                                   **self.kw, views=['top','front']): pass
            self.assertEqual(cm.exception.code, 'degenerate_geometry')
            launch.assert_not_called()

    def test_partial_failure_and_caller_exception_cleanup(self):
        def failing(vertices, faces, **kw):
            if kw['view'] == 'side':
                @contextmanager
                def failure():
                    raise t3.CaptureError('worker_timeout')
                    yield
                return failure()
            return self.fake(vertices, faces, **kw)
        with patch.object(t3, 'capture_orthographic', failing):
            with self.assertRaises(t3.CaptureError) as cm:
                with t3.capture_orthographic_views(VERTICES, FACES, **self.kw): pass
            self.assertEqual(cm.exception.code, 'worker_timeout')
        self.assertEqual(list(self.root.iterdir()), [])
        with patch.object(t3, 'capture_orthographic', self.fake), patch.object(t3, '_sheet_png', side_effect=OSError):
            with self.assertRaises(t3.CaptureError) as cm:
                with t3.capture_orthographic_views(VERTICES, FACES, **self.kw, contact_sheet=True): pass
            self.assertEqual(cm.exception.code, 'capture_io')
        self.assertEqual(list(self.root.iterdir()), [])
        with patch.object(t3, 'capture_orthographic', self.fake):
            with self.assertRaisesRegex(RuntimeError, 'caller'):
                with t3.capture_orthographic_views(VERTICES, FACES, **self.kw, contact_sheet=True):
                    raise RuntimeError('caller')
        self.assertEqual(list(self.root.iterdir()), [])


if __name__ == '__main__': unittest.main()
