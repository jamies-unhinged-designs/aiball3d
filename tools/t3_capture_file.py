# SPDX-License-Identifier: GPL-3.0-or-later
"""Render a manually transferred T3 packet in a standalone Linux client."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aiball3d.capture_file import read_packet, write_new
from aiball3d.capture_geometry import capture_arguments, GeometryTransferError
from aiball3d.isolated_capture import capture_orthographic, CaptureError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--packet', required=True, help='transferred packet JSON file')
    parser.add_argument('--output', required=True, help='new PNG file (never overwritten)')
    parser.add_argument('--python', required=True, help='absolute path to trusted Python 3.13 with bpy 5.2 or 5.3')
    parser.add_argument('--view', required=True, choices=('front', 'side', 'top'))
    parser.add_argument('--centre', required=True, type=float, nargs=3, metavar=('X', 'Y', 'Z'))
    parser.add_argument('--span-x', required=True, type=float)
    parser.add_argument('--width', required=True, type=int)
    parser.add_argument('--height', required=True, type=int)
    parser.add_argument('--timeout', type=float, default=30)
    args = parser.parse_args()
    try:
        packet = read_packet(args.packet)
        with capture_orthographic(**capture_arguments(packet), python_executable=args.python,
                                  temp_dir=tempfile.gettempdir(), view=args.view,
                                  centre=args.centre, span_x=args.span_x, width=args.width,
                                  height=args.height, timeout_s=args.timeout) as capture:
            data = capture.png_path.read_bytes()
            metadata = capture.metadata
        write_new(args.output, data)
        print(json.dumps({'ok': True, 'calibration': metadata['calibration'],
                          'world_to_pixel_2x4': metadata['world_to_pixel_2x4'],
                          'render_s': metadata['render_s'], 'elapsed_s': metadata['elapsed_s'],
                          'peak_rss_kib': metadata['peak_rss_kib']}, separators=(',', ':')))
        return 0
    except (GeometryTransferError, CaptureError) as exc:
        print(json.dumps(exc.report(), separators=(',', ':')), file=sys.stderr)
    except FileExistsError:
        print('{"ok":false,"code":"output_exists","message":"Output file already exists."}', file=sys.stderr)
    except OSError:
        print('{"ok":false,"code":"file_io","message":"Could not read or write a file."}', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
