# SPDX-License-Identifier: GPL-3.0-or-later
import tempfile
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from aiball3d import capture_packet, view_capture as adapter
from aiball3d.isolated_capture import CaptureError
from aiball3d.capture_geometry import GeometryTransferError
from tests.test_capture_geometry import packet
from tests import test_multiview_capture


@unittest.skipUnless(sys.platform == "linux", "Linux-only capture output publication APIs")
class ViewCaptureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.data = capture_packet.dumps(packet())
        self.kw = dict(python_executable='/bin/false', temp_dir=self.root, size=16)

    def test_orthographic_manual_sheet_and_cleanup(self):
        fake = test_multiview_capture.MultiViewTests.fake
        with patch('aiball3d.isolated_capture.capture_orthographic',
                   lambda *a, **kw: fake(self, *a, **kw)):
            with adapter.view_capture(self.data, **self.kw, views=('top', 'front'),
                                      centre=(0, 0, 0), span_x=4, sheet=True) as result:
                self.assertEqual([name for name, _ in result.views], ['top', 'front'])
                paths = [c.png_path for _, c in result.views] + [result.contact_sheet_path]
                self.assertTrue(all(p.exists() for p in paths))
            self.assertTrue(all(not p.exists() for p in paths))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_rejections_before_dispatch(self):
        options = [dict(views=('front', 'persp', 'persp')), dict(views=('top', 'top')),
                   dict(projection='perspective', views=('persp',), sheet=True),
                   dict(projection='perspective', views=('front',)),
                   dict(shading='wire'), dict(backend='other'), dict(silhouette=1),
                   dict(silhouette=None), dict(silhouette='true'),
                   dict(targets=[]), dict(size=True),
                   dict(sheet=1), dict(camera_direction=(1, 0, 0))]
        with patch.object(adapter, 'capture_packet_views') as ortho, patch.object(adapter, 'capture_packet_perspective') as persp:
            for option in options:
                with self.subTest(option=option), self.assertRaises(ValueError):
                    with adapter.view_capture(self.data, **(self.kw | option)):
                        pass
            ortho.assert_not_called()
            persp.assert_not_called()

    def test_masks_and_cleanup_on_write_failure(self):
        from aiball3d.isolated_capture import _decode_png
        from tests.test_isolated_capture import png
        raw = (b'\0' + b'\x11\x22\x33\x00' * 8 + b'\x44\x55\x66\x01' * 8) * 16
        source = png(raw)
        fake = test_multiview_capture.MultiViewTests.fake
        with patch('aiball3d.isolated_capture.capture_orthographic',
                   lambda *a, **kw: fake(self, *a, **kw)):
            with adapter.view_capture(self.data, **self.kw, views=('top',), silhouette=True) as result:
                self.assertEqual(result.silhouette_paths[0][0], 'top')
                self.assertEqual(set(_decode_png(result.silhouette_paths[0][1].read_bytes(), 16, 16)[0][::4]), {255})
                path = result.silhouette_paths[0][1]
            self.assertFalse(path.exists())
            with patch.object(adapter, '_silhouette_png', side_effect=OSError):
                with self.assertRaises(CaptureError) as error:
                    with adapter.view_capture(self.data, **self.kw, silhouette=True): pass
                self.assertEqual(error.exception.code, 'capture_io')
            self.assertEqual(list(self.root.iterdir()), [])
            encode = adapter._silhouette_png
            calls = []
            def fail_second(path, size):
                calls.append(path)
                if len(calls) == 2:
                    raise OSError('write failure')
                return encode(path, size)
            with patch.object(adapter, '_silhouette_png', side_effect=fail_second):
                with self.assertRaises(CaptureError):
                    with adapter.view_capture(self.data, **self.kw, silhouette=True): pass
            self.assertEqual(len(calls), 2)
            self.assertEqual(list(self.root.iterdir()), [])
        path = self.root / 'source.png'
        path.write_bytes(source)
        rows = _decode_png(adapter._silhouette_png(path, 16), 16, 16)
        self.assertEqual(rows[0], b'\0\0\0\xff' * 8 + b'\xff\xff\xff\xff' * 8)

    def test_partial_worker_failure_with_masks_requested(self):
        from contextlib import contextmanager
        fake = test_multiview_capture.MultiViewTests.fake
        def capture(*args, **kwargs):
            if kwargs['view'] == 'side':
                @contextmanager
                def failure():
                    raise CaptureError('worker_timeout')
                    yield
                return failure()
            return fake(self, *args, **kwargs)
        with patch('aiball3d.isolated_capture.capture_orthographic', capture):
            with self.assertRaises(CaptureError) as error:
                with adapter.view_capture(self.data, **self.kw, silhouette=True): pass
            self.assertEqual(error.exception.code, 'worker_timeout')
        self.assertEqual(list(self.root.iterdir()), [])

    def test_invalid_manual_combination_and_packet(self):
        for data, options, expected in ((self.data, dict(centre=(0, 0, 0), span_x=4, margin=.1), CaptureError),
                                        (b'{}', {}, GeometryTransferError)):
            with self.subTest(options=options), self.assertRaises(expected):
                with adapter.view_capture(data, **self.kw, **options):
                    pass
        self.assertEqual(list(self.root.iterdir()), [])

    def test_mixed_preflight_and_cleanup(self):
        from contextlib import contextmanager
        from aiball3d import isolated_capture as isolated
        from tests.test_isolated_capture import png
        calls = []
        @contextmanager
        def fake(request, timeout, executable, temp_dir):
            calls.append(request)
            if len(calls) == 2 and fail[0]:
                raise CaptureError(fail[0])
            with tempfile.TemporaryDirectory(dir=self.root) as directory:
                path = Path(directory) / 'capture.png'
                path.write_bytes(png())
                yield isolated.Capture(path, None, {})
        fail = [None]
        with patch.object(isolated, '_capture', fake):
            for options in (dict(target=(0, 0, 0)),
                            dict(camera_direction=(0, 0, 1), target=(0, 0, 0)),
                            dict(centre=(0, 0, 0)),
                            dict(camera_position=(0, -10, 0), target=(0, 0, 0), margin=.1)):
                with self.subTest(options=options), self.assertRaises(CaptureError):
                    with adapter.view_capture(self.data, **self.kw, views=('front', 'persp'), **options): pass
                self.assertEqual(calls, [])
            for code in ('worker_failed', 'worker_timeout'):
                calls.clear()
                fail[0] = code
                with self.assertRaises(CaptureError) as error:
                    with adapter.view_capture(self.data, **self.kw, views=('persp', 'top'), silhouette=True): pass
                self.assertEqual(error.exception.code, code)
                self.assertEqual(list(self.root.iterdir()), [])
            fail[0] = None
            calls.clear()
            with self.assertRaisesRegex(RuntimeError, 'caller'):
                with adapter.view_capture(self.data, **self.kw, views=('persp', 'top'),
                                          sheet=True, silhouette=True) as result:
                    self.assertEqual([v for v, _ in result.views], ['persp', 'top'])
                    paths = [c.png_path for _, c in result.views] + [result.contact_sheet_path]
                    paths += [path for _, path in result.silhouette_paths]
                    self.assertTrue(all(path.exists() for path in paths))
                    raise RuntimeError('caller')
            self.assertTrue(all(not path.exists() for path in paths))
            self.assertEqual(list(self.root.iterdir()), [])

    def test_perspective_dispatch(self):
        from contextlib import contextmanager
        @contextmanager
        def fake(data, **options):
            self.assertEqual(options['camera_direction'], (1, -2, 1))
            yield 'capture'
        with patch.object(adapter, 'capture_packet_perspective', fake):
            with adapter.view_capture(self.data, **self.kw, views=('persp',),
                                      projection='perspective', target=(0, 0, 0),
                                      camera_direction=(1, -2, 1)) as result:
                self.assertEqual(result, 'capture')

    def test_persistent_outputs_and_collision(self):
        out = self.root / 'output'
        out.mkdir()
        (out / 'unrelated').write_bytes(b'keep')
        hostile = packet()
        hostile['source_object']['name'] = '../../escape'
        hostile['source_mesh']['name'] = '/tmp/unsafe'
        self.data = capture_packet.dumps(hostile)
        fake = test_multiview_capture.MultiViewTests.fake
        with patch('aiball3d.isolated_capture.capture_orthographic',
                   lambda *a, **kw: fake(self, *a, **kw)):
            with adapter.view_capture(self.data, **self.kw, out_dir=out,
                                      sheet=True, silhouette=True) as result:
                paths = [c.png_path for _, c in result.views] + [p for _, p in result.silhouette_paths] + [result.contact_sheet_path]
                self.assertEqual([c.calibration for _, c in result.views], ['front', 'side', 'top'])
                self.assertEqual([c.metadata['view'] for _, c in result.views], ['front', 'side', 'top'])
                self.assertEqual({p.name for p in paths}, {'front.png', 'side.png', 'top.png', 'front-silhouette.png', 'side-silhouette.png', 'top-silhouette.png', 'contact-sheet.png'})
            self.assertTrue(all(p.is_file() for p in paths))
            snapshot = {p: p.read_bytes() for p in paths}
            with self.assertRaises(CaptureError) as error:
                with adapter.view_capture(self.data, **self.kw, out_dir=out): pass
            self.assertEqual(error.exception.code, 'capture_output')
            self.assertEqual(snapshot, {p: p.read_bytes() for p in paths})
        self.assertEqual((out / 'unrelated').read_bytes(), b'keep')
        self.assertEqual(set(self.root.iterdir()), {out})

    def test_persistence_preflight_and_rollback(self):
        from aiball3d.persistent_capture import Publisher
        out = self.root / 'output'
        out.mkdir()
        link = self.root / 'link'
        link.symlink_to(out, target_is_directory=True)
        for destination in (self.root / 'missing', link, str(out / '..' / 'output'), 'relative', '/proc'):
            with self.subTest(destination=destination), patch.object(adapter, 'capture_packet_views') as worker:
                with self.assertRaises(CaptureError) as error:
                    with adapter.view_capture(self.data, **self.kw, out_dir=destination): pass
                self.assertEqual(error.exception.code, 'capture_output')
                worker.return_value.__enter__.assert_not_called()
        fake = test_multiview_capture.MultiViewTests.fake
        original = Publisher._copy
        count = []
        def fail_after_copy(pub, source, name):
            count.append(name)
            if len(count) == 2:
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=pub.stage)
                pub.names.append(name)
                try:
                    os.write(fd, b'partial')
                finally:
                    os.close(fd)
                raise OSError('simulated partial write')
            original(pub, source, name)
        with patch('aiball3d.isolated_capture.capture_orthographic', lambda *a, **kw: fake(self, *a, **kw)), patch.object(Publisher, '_copy', fail_after_copy):
            with self.assertRaises(CaptureError) as error:
                with adapter.view_capture(self.data, **self.kw, out_dir=out): pass
            self.assertEqual(error.exception.code, 'capture_output')
        self.assertEqual(list(out.iterdir()), [])

    def test_publication_collision_race_and_size_limit(self):
        from aiball3d.persistent_capture import Publisher
        out = self.root / 'output'
        out.mkdir()
        fake = test_multiview_capture.MultiViewTests.fake
        original = Publisher._copy
        def collide(pub, source, name):
            original(pub, source, name)
            target = out / 'aiball3d-capture'
            if not target.exists():
                target.mkdir()
                (target / 'keep').write_bytes(b'keep')
        with patch('aiball3d.isolated_capture.capture_orthographic', lambda *a, **kw: fake(self, *a, **kw)):
            with patch.object(Publisher, '_copy', collide), self.assertRaises(CaptureError) as error:
                with adapter.view_capture(self.data, **self.kw, views=('top',), out_dir=out): pass
            self.assertEqual(error.exception.code, 'capture_output')
            self.assertEqual((out / 'aiball3d-capture' / 'keep').read_bytes(), b'keep')
            self.assertEqual([p.name for p in out.iterdir()], ['aiball3d-capture'])
            other = self.root / 'other'
            other.mkdir()
            with patch('aiball3d.persistent_capture.MAX_OUTPUT_FILE', 1), self.assertRaises(CaptureError) as error:
                with adapter.view_capture(self.data, **self.kw, views=('top',), out_dir=other): pass
            self.assertEqual(error.exception.code, 'capture_output')
            self.assertEqual(list(other.iterdir()), [])


if __name__ == '__main__': unittest.main()
