# SPDX-License-Identifier: GPL-3.0-or-later
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from aiball3d import camera_contact_sheet as module
from aiball3d.isolated_capture import _decode_png


class CameraContactSheetPureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def call(self, **kw):
        args = dict(camera=None, frames=[1, 10, 20, 30], out_dir=self.tmp.name, allow_evaluation=True)
        args.update(kw)
        return json.loads(module.camera_contact_sheet(**args))

    def test_lazy_import(self):
        subprocess.run(
            [sys.executable, '-S', '-B', '-c',
             'import sys; from aiball3d.camera_contact_sheet import camera_contact_sheet; '
             'assert "bpy" not in sys.modules'],
            check=True,
        )

    def test_explicit_permission_precedes_import_and_validation(self):
        for flag in (False, None, 1, 'yes'):
            with patch.dict(sys.modules, {'bpy': None}):
                r = self.call(allow_evaluation=flag, out_dir='/nonexistent/path/xyz')
            self.assertEqual(r['error']['type'], 'evaluation_not_authorized')
            self.assertNotIn('sampling', r['data'])

    def test_invalid_inputs_before_import(self):
        repo_dir = str(Path(__file__).resolve().parents[1])
        repo_sub = str(Path(__file__).resolve().parent)
        existing_file = Path(self.tmp.name) / 'camera_contact_sheet.png'
        existing_file.write_bytes(b'already')
        cases = [
            (dict(frames=[]), 'invalid_input'),
            (dict(frames=[1, 1]), 'invalid_input'),
            (dict(frames=list(range(33))), 'invalid_input'),
            (dict(frames=[float('nan')]), 'invalid_input'),
            (dict(frames=[True]), 'invalid_input'),
            (dict(out_dir=repo_dir), 'invalid_input'),
            (dict(out_dir=repo_sub), 'invalid_input'),
            (dict(out_dir=str(Path(self.tmp.name) / 'missing_dir')), 'invalid_input'),
            (dict(tile_width=16), 'invalid_input'),
            (dict(tile_width=True), 'invalid_input'),
            (dict(tile_height=16), 'invalid_input'),
            (dict(columns=0), 'invalid_input'),
            (dict(columns=True), 'invalid_input'),
            (dict(labels=['a', 'b']), 'invalid_input'),
            (dict(labels=['a', 'b', 'c', 'x' * 33]), 'invalid_input'),
            (dict(filename='../escape.png'), 'invalid_input'),
            (dict(filename='sheet.jpg'), 'invalid_input'),
            (dict(engine='CYCLES'), 'invalid_input'),
            (dict(budget_s=-1), 'invalid_input'),
            (dict(budget_s=61), 'invalid_input'),
            (dict(filename='camera_contact_sheet.png'), 'output_exists'),
        ]
        for kw, expected in cases:
            with self.subTest(kw=kw), patch.dict(sys.modules, {'bpy': None}):
                r = self.call(filename='fresh.png' if 'filename' not in kw and expected != 'output_exists' else kw.get('filename', 'camera_contact_sheet.png'), **({k: v for k, v in kw.items() if k != 'filename'}))
                self.assertEqual(r['error']['type'], expected)

    def test_environment_and_thread(self):
        with patch.dict(sys.modules, {'bpy': None}):
            self.assertEqual(self.call()['error']['type'], 'blender_unavailable')
        for bad_ver in ((5, 1, 0), (5, 4, 0)):
            with self.subTest(bad_ver=bad_ver):
                with patch.dict(sys.modules, {'bpy': NS(app=NS(version=bad_ver))}):
                    self.assertEqual(self.call()['error']['type'], 'unsupported_blender')
        for ok_ver, vstr in (((5, 2, 4), '5.2.4'), ((5, 3, 0), '5.3.0')):
            with self.subTest(ok_ver=ok_ver):
                with patch.dict(sys.modules, {'bpy': NS(app=NS(version=ok_ver, version_string=vstr))}):
                    self.assertEqual(self.call()['error']['type'], 'backend_error')
        results = []
        t = threading.Thread(target=lambda: results.append(self.call()))
        t.start()
        t.join()
        self.assertEqual(results[0]['error']['type'], 'main_thread_required')

    def test_encode_sheet_png_layout_and_labels(self):
        w, h = 128, 72
        tile_a = [b'\x10\x20\x30\xff' * w for _ in range(h)]
        tile_b = [b'\x80\x40\x20\xff' * w for _ in range(h)]
        tile_c = [b'\x20\x80\x40\xff' * w for _ in range(h)]
        tile_d = [b'\x40\x20\x80\xff' * w for _ in range(h)]
        tiles = [('F1 START', tile_a), ('F12 ORBIT', tile_b), ('F24 CLOSE', tile_c), ('F36 HOLD', tile_d)]
        png_bytes, sw, sh = module._encode_sheet_png(tiles, w, h, columns=2)
        self.assertEqual(sw, 2 * w + 3 * 2)
        decoded = _decode_png(png_bytes, sw, sh)
        self.assertEqual(len(decoded), sh)
        # Verify white label pixels appear in the header bar of first row.
        header_bytes = b''.join(decoded[3:10])
        self.assertIn(b'\xff\xff\xff\xff', header_bytes)
        # Verify tile pixels are preserved below the header bar.
        header_h = 5 * 1 + 6
        first_tile_row = decoded[2 + header_h]
        self.assertEqual(first_tile_row[2 * 4:(2 + w) * 4], tile_a[0])


if __name__ == '__main__':
    unittest.main()
