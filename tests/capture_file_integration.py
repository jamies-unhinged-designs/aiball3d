# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic file handoff integration; AIBALL_TEST_PYTHON selects official bpy."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from aiball3d.capture_file import write_packet
from aiball3d.isolated_capture import _decode_png
from tests.test_capture_geometry import packet


class FileIntegration(unittest.TestCase):
    def test_cube_handoff(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, output = root / 'cube packet.json', root / 'cube output.png'
            write_packet(source, packet())
            before = source.read_bytes()
            command = [sys.executable, '-B', str(ROOT / 'tools/t3_capture_file.py'),
                       '--packet', str(source), '--output', str(output),
                       '--python', os.environ['AIBALL_TEST_PYTHON'], '--view', 'top',
                       '--centre', '0', '0', '0', '--span-x', '4', '--width', '64', '--height', '64']
            env = dict(os.environ, TMPDIR=directory)
            result = subprocess.run(command, capture_output=True, env=env, check=True)
            metadata = json.loads(result.stdout)
            rows = _decode_png(output.read_bytes(), 64, 64)
            mask = {(x, y) for y, row in enumerate(rows) for x in range(64) if row[4*x+3] > 127}
            self.assertEqual(mask, {(x, y) for y in range(16, 48) for x in range(16, 48)})
            affine = metadata['world_to_pixel_2x4']
            worst = 0
            for xyz in packet()['vertices']:
                actual = [sum(a*b for a,b in zip(row[:3], xyz)) + row[3] for row in affine]
                expected = [32 + 16*xyz[0], 32 - 16*xyz[1]]
                worst = max(worst, *(abs(a-b) for a,b in zip(actual, expected)))
            self.assertLess(worst, 1e-4)
            retained = output.read_bytes()
            again = subprocess.run(command, capture_output=True, env=env)
            self.assertNotEqual(again.returncode, 0)
            self.assertEqual(json.loads(again.stderr)['code'], 'output_exists')
            self.assertEqual(output.read_bytes(), retained)
            self.assertEqual(source.read_bytes(), before)
            self.assertEqual(set(root.iterdir()), {source, output})
            print('FILE_HANDOFF', json.dumps({'packet_bytes': len(before), 'png_bytes': len(retained),
                  'mask_pixels': len(mask), 'max_error_px': worst, 'metrics': metadata}), flush=True)


if __name__ == '__main__': unittest.main(verbosity=2)
