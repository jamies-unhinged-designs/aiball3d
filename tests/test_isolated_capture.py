# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure preflight, PNG and process-lifecycle tests; no Blender import."""
import itertools
import json
import os
from pathlib import Path
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zlib

from aiball3d import isolated_capture as t3

VERTICES = list(itertools.product((-1, 1), repeat=3))
FACES = [(0, 4, 6, 2), (1, 3, 7, 5), (0, 1, 5, 4),
         (2, 6, 7, 3), (0, 2, 3, 1), (4, 5, 7, 6)]


def chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))


def png(raw=None, width=16, height=16):
    if raw is None: raw = (b'\0' + bytes([255]) * width * 4) * height
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


@unittest.skipUnless(sys.platform == "linux", "Linux-only isolated capture worker and process-group APIs")
class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.kw = dict(coordinate_system='WORLD_BU', python_executable=sys.executable,
                       temp_dir=self.root, view='top', centre=(0, 0, 0), span_x=4,
                       width=16, height=16)

    def enter(self, vertices=VERTICES, faces=FACES, **changes):
        with t3.capture_orthographic(vertices, faces, **(self.kw | changes)) as result:
            return result

    def assert_invalid(self, code, vertices=VERTICES, faces=FACES, **changes):
        with patch.object(t3, '_run_worker') as launch:
            with self.assertRaises(t3.CaptureError) as cm:
                self.enter(vertices, faces, **changes)
            self.assertEqual(cm.exception.code, code)
            self.assertLess(len(json.dumps(cm.exception.report())), 256)
            launch.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_invalid_vertices_before_launch(self):
        for vertices in (None, [], VERTICES[:2], [()] * 3, [(True, 0, 0)] * 3,
                         [(float('nan'), 0, 0)] * 3, [(float('inf'), 0, 0)] * 3,
                         [(10**1000, 0, 0)] * 3, [(1001, 0, 0)] * 3, iter(VERTICES)):
            with self.subTest(vertices=type(vertices)):
                self.assert_invalid('invalid_geometry', vertices=vertices)

    def test_invalid_faces_before_launch(self):
        for faces in (None, [], [(0, 1)], [(0, 1, 2, 3, 4)], [(0, 1, 1)],
                      [(0, 1, -1)], [(0, 1, 8)], [(0, True, 2)], [(0, 1., 2)],
                      ['012'], iter(FACES)):
            with self.subTest(faces=type(faces)):
                self.assert_invalid('invalid_geometry', faces=faces)

    def test_geometry_limits(self):
        self.assert_invalid('invalid_geometry', vertices=[(0, 0, 0)] * 4097)
        self.assert_invalid('invalid_geometry', faces=[(0, 1, 2)] * 8193)
        req, _ = t3._request([(0, 0, 0)] * 4096, [(0, 1, 2, 3)] * 8192,
                            'WORLD_BU', 'top', (0, 0, 0), 4, 1024, 1024, 60)
        self.assertEqual(len(req['faces']) * 4, t3.MAX_LOOPS)

    def test_settings(self):
        for changes in ({'coordinate_system': 'LOCAL'}, {'view': 'persp'}, {'view': []},
                        {'centre': (0, 0)}, {'span_x': 0}, {'span_x': float('nan')},
                        {'width': True}, {'width': 1025}, {'height': 15},
                        {'timeout_s': 61}, {'timeout_s': float('inf')}):
            with self.subTest(changes=changes):
                self.assert_invalid('invalid_settings', **changes)

    def test_auto_frame_known_transformed_bounds_and_orientation(self):
        # Axis permutation and negative/nonuniform scale, then translation.
        vertices = [(10 - 2*y, -4 + 3*z, 7 + x) for x, y, z in VERTICES]
        for view, spans in (('front', (4, 2)), ('side', (6, 2)), ('top', (4, 6))):
            req, _ = t3._request(vertices, FACES, 'WORLD_BU', view, None, None,
                                  120, 80, 30, .1)
            self.assertEqual(req['centre'], (10, -4, 7))
            self.assertAlmostEqual(req['span_x'], max(spans[0], spans[1]*1.5)*1.2)
            right, up = t3.VIEWS[view]
            p = t3.OrthoProjection(req['centre'], right, up, req['span_x'],
                                   req['span_x']*80/120, 120, 80)
            points = [p.world_to_pixel(v) for v in vertices]
            self.assertTrue(all(0 < x < 120 and 0 < y < 80 for x, y in points))
            self.assertGreater(p.world_to_pixel(tuple(a+b for a,b in zip(req['centre'],right)))[0], 60)
            self.assertLess(p.world_to_pixel(tuple(a+b for a,b in zip(req['centre'],up)))[1], 40)
            self.assertEqual(req, t3._request(vertices, FACES, 'WORLD_BU', view, None, None,
                                               120, 80, 30, .1)[0])

    def test_auto_invalid_and_degenerate_before_launch(self):
        auto = dict(centre=None, span_x=None)
        for changes in ({'margin': -0.1}, {'margin': 1.01}, {'margin': True},
                        {'margin': float('nan')}, {'centre': (0, 0, 0)}, {'span_x': 1}):
            self.assert_invalid('invalid_settings', **(auto | changes))
        self.assert_invalid('invalid_settings', margin=.1)
        self.assert_invalid('invalid_geometry', vertices=[], **auto)
        self.assert_invalid('degenerate_geometry', vertices=[(0, 0, 0)]*3,
                            faces=[(0, 1, 2)], **auto)
        self.assert_invalid('degenerate_geometry', vertices=[(0, 0, 0), (1, 1, 0), (2, 2, 0)],
                            faces=[(0, 1, 2)], **auto)
        self.assert_invalid('degenerate_geometry', vertices=[(0, 0, 0), (1, 0, 0), (0, 0, 1)],
                            faces=[(0, 1, 2)], **auto)
        self.assert_invalid('invalid_settings', vertices=[(-1000, -1000, 0), (1000, -1000, 0),
                            (0, 1000, 0)], faces=[(0, 1, 2)], width=1024, height=16, **auto)

    def test_temp_and_runtime(self):
        self.assert_invalid('invalid_temp_dir', temp_dir=Path(__file__).parent)
        self.assert_invalid('invalid_temp_dir', temp_dir=self.root / 'missing')
        self.assert_invalid('invalid_runtime', python_executable='python')
        self.assert_invalid('invalid_runtime', python_executable='/tmp/\0python')
        with patch.dict(sys.modules, bpy=object()):
            self.assert_invalid('invalid_runtime')

    def test_snapshot_input_and_minimal_request(self):
        v, f = [list(x) for x in VERTICES], [list(x) for x in FACES]
        before = json.dumps([v, f])
        def failed(executable, root, timeout):
            request = json.loads((root / 'request.json').read_text())
            self.assertEqual(set(request), {'vertices', 'faces', 'coordinate_system', 'view',
                                           'centre', 'span_x', 'width', 'height'})
            self.assertEqual(sorted(x.name for x in root.iterdir()),
                             ['_compat.py', 'ortho_projection.py', 'request.json', 'worker.py'])
            raise t3.CaptureError('worker_failed')
        with patch.object(t3, '_run_worker', failed), self.assertRaises(t3.CaptureError):
            self.enter(v, f)
        self.assertEqual(before, json.dumps([v, f]))
        self.assertEqual(list(self.root.iterdir()), [])

    def output(self, executable, root, timeout, *, blender=(5, 2, 4), python=(3, 13, 5)):
        request = json.loads((root / 'request.json').read_text())
        projection = dict(centre=request['centre'], right=[1, 0, 0], up=[0, 1, 0],
                          span_x=4, span_y=4, width=16, height=16)
        (root / 'capture.png').write_bytes(png())
        (root / 'result.json').write_text(json.dumps(dict(schema='aiball3d.isolated_capture/1',
                pid=123, blender=list(blender), python=list(python), calibration=projection,
                world_to_pixel_2x4=[[4,0,0,8],[0,-4,0,8]], engine='BLENDER_WORKBENCH',
                coordinate_system='WORLD_BU', render_addons=0, render_handlers=0)))
        return 123

    def test_supported_and_rejected_runtime_metadata(self):
        for blender, python in (((5, 2, 4), (3, 13, 5)), ((5, 3, 0), (3, 13, 18))):
            with self.subTest(accepted=(blender, python)):
                with patch.object(t3, '_run_worker',
                                  lambda exe, root, timeout, b=blender, p=python:
                                  self.output(exe, root, timeout, blender=b, python=p)):
                    with t3.capture_orthographic(VERTICES, FACES, **self.kw) as result:
                        self.assertEqual(result.metadata['blender'], list(blender))
        for blender, python in (((5, 1, 0), (3, 13, 5)),
                                ((5, 4, 0), (3, 13, 5)),
                                ((5, 3, 'x'), (3, 13, 5)),
                                ((5, 3, 0), (3, 14, 0)),
                                ((True, 3, 0), (3, 13, 5))):
            with self.subTest(rejected=(blender, python)):
                with patch.object(t3, '_run_worker',
                                  lambda exe, root, timeout, b=blender, p=python:
                                  self.output(exe, root, timeout, blender=b, python=p)):
                    with self.assertRaises(t3.CaptureError) as cm:
                        self.enter()
                    self.assertEqual(cm.exception.code, 'worker_output')

    def test_success_scope_cleanup(self):
        with patch.object(t3, '_run_worker', self.output):
            with t3.capture_orthographic(VERTICES, FACES, **self.kw) as result:
                path = result.png_path
                self.assertTrue(path.is_file())
                self.assertEqual(result.calibration.world_to_pixel((1, 1, 0)), (12, 4))
            self.assertFalse(path.exists())
            self.assertEqual(list(self.root.iterdir()), [])

    def test_caller_exception_cleanup(self):
        with patch.object(t3, '_run_worker', self.output):
            for error in (RuntimeError, OSError):
                with self.assertRaisesRegex(error, 'caller'):
                    with t3.capture_orthographic(VERTICES, FACES, **self.kw):
                        raise error('caller')
        self.assertEqual(list(self.root.iterdir()), [])

    def test_missing_corrupt_and_inconsistent_outputs(self):
        for fault in ('missing_png', 'missing_json', 'corrupt_png', 'bad_json', 'bad_frame',
                      'oversize', 'symlink', 'wrong_dimensions', 'bad_pid', 'fifo', 'nested_json',
                      'bad_affine', 'active_addon'):
            def damaged(executable, root, timeout):
                pid = self.output(executable, root, timeout)
                if fault == 'missing_png': (root / 'capture.png').unlink()
                elif fault == 'missing_json': (root / 'result.json').unlink()
                elif fault == 'corrupt_png': (root / 'capture.png').write_bytes(b'not PNG')
                elif fault == 'bad_json': (root / 'result.json').write_text('[')
                elif fault == 'nested_json': (root / 'result.json').write_text('['*1500+']'*1500)
                elif fault == 'oversize': (root / 'capture.png').write_bytes(b'x' * (t3.MAX_FILE + 1))
                elif fault == 'symlink':
                    (root / 'capture.png').unlink()
                    (root / 'capture.png').symlink_to(root / 'request.json')
                elif fault == 'fifo':
                    (root / 'capture.png').unlink()
                    os.mkfifo(root / 'capture.png')
                elif fault == 'wrong_dimensions': (root / 'capture.png').write_bytes(png(width=17))
                else:
                    meta = json.loads((root / 'result.json').read_text())
                    if fault == 'bad_frame': meta['calibration']['span_x'] = 5
                    elif fault == 'bad_affine': meta['world_to_pixel_2x4'][0][3] = 99
                    elif fault == 'active_addon': meta['render_addons'] = 1
                    else: meta['pid'] = 124
                    (root / 'result.json').write_text(json.dumps(meta))
                return pid
            with self.subTest(fault=fault), patch.object(t3, '_run_worker', damaged):
                with self.assertRaises(t3.CaptureError) as cm: self.enter()
                self.assertEqual(cm.exception.code, 'worker_output')
                self.assertEqual(list(self.root.iterdir()), [])

    def test_png_corruption_and_bounded_decompression(self):
        good = png()
        self.assertEqual(t3._decode_png(good, 16, 16), [bytes([255]) * 64] * 16)
        for data in (b'', good[:-1], good + b'x', good[:40] + b'x' + good[41:],
                     png(raw=(b'\5' + b'\0' * 64) * 16), png(raw=b'\0' * 100000),
                     png(raw=b'\0' * 3)):
            with self.assertRaises((ValueError, zlib.error)):
                t3._decode_png(data, 16, 16)

    def test_png_all_five_filters_decode_known_pixels(self):
        rows = [bytes((x*73+y*109) % 256 for x in range(64)) for y in range(16)]
        for method in range(5):
            raw = bytearray()
            previous = bytes(64)
            for row in rows:
                raw.append(method)
                for i, value in enumerate(row):
                    a, b, c = (row[i-4] if i >= 4 else 0), previous[i], (previous[i-4] if i >= 4 else 0)
                    # Independent definition: choose closest to a+b-c, with
                    # left/up/upper-left tie order (PNG Paeth specification).
                    paeth = min(enumerate((a,b,c)), key=lambda item: (abs(a+b-c-item[1]),item[0]))[1]
                    prediction = (0,a,b,(a+b)//2,paeth)[method]
                    raw.append((value-prediction) % 256)
                previous=row
            self.assertEqual(t3._decode_png(png(raw=raw),16,16),rows)

    def test_actual_nonzero_and_missing_executable_cleanup(self):
        with self.assertRaises(t3.CaptureError) as cm: self.enter(python_executable='/bin/false')
        self.assertEqual(cm.exception.code, 'worker_failed')
        self.assertEqual(list(self.root.iterdir()), [])
        with self.assertRaises(t3.CaptureError) as cm:
            self.enter(python_executable=str(self.root / 'absent'))
        self.assertEqual(cm.exception.code, 'worker_start')
        self.assertEqual(list(self.root.iterdir()), [])

    @unittest.skipUnless(sys.platform == 'linux', 'Linux process group test')
    def test_real_timeout_kills_worker_and_descendant(self):
        # Replace only the copied private worker; use the actual launch/kill path.
        source = Path(t3.__file__).with_name('_capture_worker.py')
        original = Path.read_bytes
        pids = self.root / 'pids'
        script = ('import os,time\nfrom pathlib import Path\n'
                  'child=os.fork()\n'
                  f'Path({str(pids)!r}).open("a").write(str(os.getpid())+"\\n")\n'
                  'time.sleep(120)\n').encode()
        def replacement(path):
            return script if path == source else original(path)
        with patch.object(Path, 'read_bytes', replacement):
            with self.assertRaises(t3.CaptureError) as cm: self.enter(timeout_s=1)
        self.assertEqual(cm.exception.code, 'worker_timeout')
        ids = [int(x) for x in pids.read_text().splitlines()]
        self.assertEqual(len(ids), 2)
        for pid in ids:
            status = Path(f'/proc/{pid}/stat')
            # A grandchild can briefly be a reparented zombie, never running.
            if status.exists(): self.assertEqual(status.read_text().split()[2], 'Z')
        pids.unlink()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_launch_contract_and_reap_even_after_exit(self):
        with patch.object(t3.subprocess, 'Popen') as popen, patch.object(t3.os, 'killpg') as kill:
            process = popen.return_value
            process.pid = 123
            process.wait.return_value = 0
            self.assertEqual(t3._run_worker('/trusted/python', self.root, 2), 123)
            args, kwargs = popen.call_args
            self.assertEqual(args[0][1:3], ['-I', '-B'])
            self.assertTrue(kwargs['start_new_session'])
            self.assertTrue(kwargs['close_fds'])
            self.assertNotIn('PYTHONPATH', kwargs['env'])
            self.assertNotIn('HTTPS_PROXY', kwargs['env'])
            kill.assert_called_once_with(123, signal.SIGKILL)
            self.assertEqual(process.wait.call_count, 2)


if __name__ == '__main__': unittest.main()
