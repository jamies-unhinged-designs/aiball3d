# SPDX-License-Identifier: GPL-3.0-or-later
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from aiball3d import capture_file, capture_packet
from aiball3d.capture_geometry import GeometryTransferError
from tests.test_capture_geometry import packet


class FileHandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_roundtrip_determinism_and_existing_file(self):
        # Spaces and Unicode work with Windows path APIs as well as POSIX.
        first = self.root / 'folder with spaces' / 'cube \u2603.json'
        first.parent.mkdir()
        second = first.with_name('second.json')
        capture_file.write_packet(first, packet())
        capture_file.write_packet(second, packet())
        self.assertEqual(first.read_bytes(), capture_packet.dumps(packet()))
        self.assertEqual(first.read_bytes(), second.read_bytes())
        self.assertEqual(capture_file.read_packet(first), capture_packet.loads(first.read_bytes()))
        with self.assertRaises(FileExistsError):
            capture_file.write_packet(first, packet())
        self.assertEqual(first.read_bytes(), second.read_bytes())

    def test_invalid_and_oversized_before_render(self):
        path = self.root / 'packet.json'
        for data, code in ((b'{', 'invalid_packet'), (b' ' * (capture_packet.MAX_PACKET_BYTES + 1), 'packet_too_large')):
            path.write_bytes(data)
            with self.assertRaises(GeometryTransferError) as cm:
                capture_file.read_packet(path)
            self.assertEqual(cm.exception.code, code)
            out = self.root / 'out.png'
            result = subprocess.run([sys.executable, '-B', 'tools/t3_capture_file.py', '--packet', str(path),
                '--output', str(out), '--python', '/nonexistent', '--view', 'top', '--centre', '0', '0', '0',
                '--span-x', '4', '--width', '64', '--height', '64'], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(code.encode(), result.stderr)
            self.assertFalse(out.exists())

    def test_failed_write_removes_incomplete_file(self):
        path = self.root / 'partial.json'
        real_fdopen = os.fdopen
        class FailingStream:
            def __init__(self, fd, mode): self.stream = real_fdopen(fd, mode)
            def __enter__(self): return self
            def __exit__(self, *args): self.stream.close()
            def write(self, data):
                self.stream.write(data[:3])
                raise OSError('simulated failure')
        with patch.object(capture_file.os, 'fdopen', FailingStream):
            with self.assertRaises(OSError): capture_file.write_packet(path, packet())
        self.assertFalse(path.exists())

    def test_failed_render_preserves_input_and_no_output(self):
        source, out = self.root / 'input.json', self.root / 'out.png'
        capture_file.write_packet(source, packet())
        before = source.read_bytes()
        result = subprocess.run([sys.executable, '-B', 'tools/t3_capture_file.py', '--packet', str(source),
            '--output', str(out), '--python', '/nonexistent', '--view', 'top', '--centre', '0', '0', '0',
            '--span-x', '4', '--width', '64', '--height', '64'], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(list(self.root.iterdir()), [source])


if __name__ == '__main__': unittest.main()
