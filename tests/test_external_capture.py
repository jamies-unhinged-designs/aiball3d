# SPDX-License-Identifier: GPL-3.0-or-later
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aiball3d import external_capture as external, capture_packet
from aiball3d.capture_geometry import GeometryTransferError
from aiball3d.isolated_capture import CaptureError
from tests.test_capture_geometry import packet
from tests import test_multiview_capture as multiview


class ExternalCaptureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = capture_packet.dumps(packet())
        self.kw = dict(python_executable='/bin/false', temp_dir=self.root, width=16, height=16)

    def test_packet_limit_and_validation_before_worker(self):
        for data in (b' ' * (capture_packet.MAX_PACKET_BYTES + 1), b'{}', packet()):
            with self.subTest(kind=type(data)), patch.object(external, 'capture_orthographic_views') as worker:
                with self.assertRaises(GeometryTransferError):
                    with external.capture_packet_views(data, **self.kw): pass
                worker.assert_not_called()

    def test_views_and_cleanup(self):
        fake = multiview.MultiViewTests.fake
        with patch('aiball3d.isolated_capture.capture_orthographic', lambda *a, **kw: fake(self, *a, **kw)):
            with external.capture_packet_views(self.data, **self.kw, views=('top', 'front'), contact_sheet=True) as result:
                self.assertEqual(result.source_object, packet()['source_object'])
                self.assertEqual([v for v, _ in result.views], ['top', 'front'])
                self.assertEqual([c.calibration for _, c in result.views], ['top', 'front'])
                paths = [c.png_path for _, c in result.views] + [result.contact_sheet_path]
                self.assertTrue(all(p.exists() for p in paths))
            self.assertTrue(all(not p.exists() for p in paths))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_invalid_options_and_destination(self):
        for options in (dict(views=('top', 'top')), dict(width=9999), dict(contact_sheet=1), dict(temp_dir='/')):
            with self.subTest(options=options), self.assertRaises(CaptureError):
                with external.capture_packet_views(self.data, **(self.kw | options)): pass
        self.assertEqual(list(self.root.iterdir()), [])

    def test_partial_failure_and_caller_exception_cleanup(self):
        from contextlib import contextmanager
        fake = multiview.MultiViewTests.fake
        def worker(*args, **kwargs):
            if kwargs['view'] == 'side':
                @contextmanager
                def fail():
                    raise CaptureError('worker_timeout')
                    yield
                return fail()
            return fake(self, *args, **kwargs)
        with patch('aiball3d.isolated_capture.capture_orthographic', worker):
            with self.assertRaises(CaptureError) as error:
                with external.capture_packet_views(self.data, **self.kw, views=('top', 'side')): pass
            self.assertEqual(error.exception.code, 'worker_timeout')
            self.assertEqual(list(self.root.iterdir()), [])
            with self.assertRaisesRegex(RuntimeError, 'caller'):
                with external.capture_packet_views(self.data, **self.kw, views=('top',)):
                    raise RuntimeError('caller')
            self.assertEqual(list(self.root.iterdir()), [])

    def test_perspective_options_validated(self):
        with self.assertRaises(CaptureError):
            with external.capture_packet_perspective(self.data, **self.kw, target=(0, 0, 0)): pass


if __name__ == '__main__': unittest.main()
