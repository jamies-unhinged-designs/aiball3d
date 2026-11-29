# SPDX-License-Identifier: GPL-3.0-or-later
"""Disposable synthetic T3 demonstration; run from a standalone Linux Python.

Example: python -B tools/t3_capture_demo.py --python /path/to/bpy-env/bin/python
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def source():
    # This mode is invoked only in a fresh, disposable bpy process.
    import bpy
    from aiball3d._compat import is_supported_runtime
    from aiball3d.capture_geometry import extract_capture_geometry
    from aiball3d.capture_packet import dumps
    if not is_supported_runtime(bpy.app.version, sys.version_info) or not bpy.app.background or bpy.data.filepath:
        raise RuntimeError('source requires disposable background bpy 5.2 or 5.3 / Python 3.13')
    mesh = bpy.data.meshes.new('Synthetic mesh')
    mesh.from_pydata([(-1,-1,-1), (-1,-1,1), (-1,1,-1), (-1,1,1),
                      (1,-1,-1), (1,-1,1), (1,1,-1), (1,1,1)], [],
                     [(0,4,6,2), (1,3,7,5), (0,1,5,4), (2,6,7,3), (0,2,3,1), (4,5,7,6)])
    obj = bpy.data.objects.new('Synthetic cube', mesh)
    bpy.context.collection.objects.link(obj)
    obj.location = (2, 3, 4)
    def state():
        return (tuple(obj.location), tuple(tuple(v.co) for v in mesh.vertices),
                tuple(tuple(p.vertices) for p in mesh.polygons),
                tuple(o.name for o in bpy.data.objects), bpy.context.scene.render.engine,
                tuple(o.name for o in bpy.context.selected_objects),
                tuple(tuple(getattr(bpy.app.handlers, n)) for n in
                      ('depsgraph_update_pre', 'depsgraph_update_post', 'render_pre', 'render_post')))
    before = state()
    packet = extract_capture_geometry(obj, evaluated=False)
    if state() != before:
        raise RuntimeError('source scene snapshot changed during extraction')
    expected = {(x, y, z) for x in (1, 3) for y in (2, 4) for z in (3, 5)}
    if set(map(tuple, packet['vertices'])) != expected or len(packet['faces']) != 6 or packet['coordinate_system'] != 'WORLD_BU':
        raise RuntimeError('unexpected source geometry')
    sys.stdout.buffer.write(dumps(packet))


def run(args):
    from aiball3d.capture_packet import loads
    from aiball3d.capture_geometry import capture_arguments
    from aiball3d.isolated_capture import capture_orthographic, _decode_png
    if 'bpy' in sys.modules:
        raise RuntimeError('client must be standalone')
    python = os.path.abspath(args.python)
    with tempfile.TemporaryDirectory(prefix='aiball-t3-demo-') as scratch:
        with tempfile.TemporaryDirectory(prefix='aiball-t3-source-') as profile:
            env = {'HOME': profile, 'XDG_CONFIG_HOME': profile, 'XDG_CACHE_HOME': profile,
                   'BLENDER_USER_CONFIG': profile, 'BLENDER_USER_SCRIPTS': profile,
                   'BLENDER_USER_DATAFILES': profile, 'OPENBLAS_NUM_THREADS': '1',
                   'OMP_NUM_THREADS': '1', 'PATH': os.defpath}
            try:
                proc = subprocess.run([python, '-I', '-B', str(Path(__file__).resolve()), '--source'],
                                      cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      timeout=60, check=True)
            except subprocess.CalledProcessError as exc:
                raise RuntimeError('source process failed: ' + exc.stderr.decode('utf-8', 'replace')[-2000:]) from exc
        packet = loads(proc.stdout)  # explicit pipe transfer and independent validation
        expected = {(x, y, z) for x in (1, 3) for y in (2, 4) for z in (3, 5)}
        if set(map(tuple, packet['vertices'])) != expected or packet['coordinate_system'] != 'WORLD_BU':
            raise RuntimeError('transferred WORLD_BU geometry mismatch')
        print(f'PASS source snapshot and WORLD_BU cube; validated pipe transfer ({len(proc.stdout)} bytes)', flush=True)
        with capture_orthographic(**capture_arguments(packet), python_executable=python, temp_dir=scratch,
                                  view='top', centre=(2, 3, 4), span_x=4, width=64, height=64) as capture:
            data = capture.png_path.read_bytes()
            rows = _decode_png(data, 64, 64)
            mask = {(x, y) for y, row in enumerate(rows) for x in range(64) if row[x*4+3] > 127}
            expected_mask = {(x, y) for y in range(16, 48) for x in range(16, 48)}
            if mask != expected_mask or any(row[x*4+3] not in (0, 255) for row in rows for x in range(64)):
                raise RuntimeError('PNG silhouette mismatch')
            worst = 0.0
            for point in expected:
                analytic = (32 + 16*(point[0]-2), 32 - 16*(point[1]-3))
                measured = capture.calibration.world_to_pixel(point)
                worst = max(worst, *(abs(a-b) for a,b in zip(analytic, measured)))
            if worst > 1e-4:
                raise RuntimeError('calibration mismatch')
            if Path('/proc', str(capture.metadata['pid'])).exists():
                raise RuntimeError('render worker still exists')
            print(f'PASS PNG 64x64; exact 1024-pixel silhouette; calibration error {worst:.3g} px')
            print(f"PASS worker exited; render {capture.metadata['render_s']:.3f} s; capture {capture.metadata['elapsed_s']:.3f} s; worker peak RSS {capture.metadata['peak_rss_kib']/1024:.1f} MiB")
            print(f'PNG SHA-256 {hashlib.sha256(data).hexdigest()}')
            if args.output:
                shutil.copyfile(capture.png_path, args.output)
                print(f'PNG retained at {Path(args.output).resolve()}')
            else:
                print(f'PNG temporary: {capture.png_path} (removed on exit)')
            path = capture.png_path
        if path.exists() or list(Path(scratch).iterdir()):
            raise RuntimeError('capture files not cleaned up')
        print('PASS capture temporary files cleaned up')
    print('PASS temporary directory removed')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--python', help='trusted Python 3.13 executable with official bpy 5.2 or 5.3 installed')
    parser.add_argument('--output', help='optional path to retain the verified PNG')
    parser.add_argument('--source', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.source:
        source()
    elif not args.python:
        parser.error('--python is required')
    else:
        run(args)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'FAIL {type(exc).__name__}: {exc}', file=sys.stderr)
        sys.exit(1)
