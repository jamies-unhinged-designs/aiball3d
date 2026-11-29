# SPDX-License-Identifier: GPL-3.0-or-later
"""Standalone Linux T3 client. Never imports bpy or reads a source scene.

Use capture_orthographic as a context manager; its PNG exists only in that
context. The caller supplies copied WORLD_BU coordinates, explicit framing,
a trusted Python 3.13 + official bpy 5.2 or 5.3 environment and a temporary root.
This is process/state isolation for copied geometry, not an untrusted-code OS
sandbox. There is deliberately no scene extraction, Bridge or GUI entry point.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import time
import zlib

from ._compat import is_supported_runtime
from .ortho_projection import OrthoProjection
from .perspective_projection import PerspectiveProjection

MAX_VERTICES = 4096
MAX_FACES = 8192
MAX_LOOPS = 32768
MAX_PIXELS = 1024 * 1024
MAX_FILE = 8 * 1024 * 1024
VIEWS = {'front': ((1, 0, 0), (0, 0, 1)),
         'side': ((0, 1, 0), (0, 0, 1)),
         'top': ((1, 0, 0), (0, 1, 0))}
ERRORS = {
    'invalid_geometry': 'Expected bounded vertices and triangle/quad indices.',
    'invalid_settings': 'Expected WORLD_BU coordinates and bounded capture settings.',
    'degenerate_geometry': 'Geometry has no projected face area for this view.',
    'invalid_runtime': 'Requires a standalone Linux client and trusted Python executable.',
    'invalid_temp_dir': 'Supply an existing directory beneath the system temporary root.',
    'worker_start': 'Could not start the disposable worker.',
    'worker_timeout': 'Disposable worker exceeded its wall time and was killed.',
    'worker_failed': 'Disposable worker failed; all capture artifacts were removed.',
    'worker_output': 'Worker output was missing, corrupt or inconsistent.',
    'capture_io': 'Could not prepare or clean capture files.',
    'capture_output': 'Could not publish capture outputs safely.',
}


class CaptureError(Exception):
    """Fixed code/message only; no worker logs, source text or private paths."""
    def __init__(self, code):
        self.code = code
        super().__init__(ERRORS[code])

    def report(self):
        return {'ok': False, 'code': self.code, 'message': ERRORS[self.code]}


@dataclass(frozen=True)
class Capture:
    png_path: Path
    calibration: OrthoProjection
    metadata: dict


def _number(value, lower, upper):
    if type(value) not in (int, float):
        raise ValueError
    value = float(value)
    if not math.isfinite(value) or not lower <= value <= upper:
        raise ValueError
    return value


def _vector(value):
    if type(value) not in (list, tuple) or len(value) != 3:
        raise ValueError
    return tuple(_number(x, -1000, 1000) for x in value)


def _geometry(vertices, faces):
    """Shared bounded WORLD_BU geometry validation; no Blender access."""
    try:
        if type(vertices) not in (list, tuple) or not 3 <= len(vertices) <= MAX_VERTICES:
            raise ValueError
        if type(faces) not in (list, tuple) or not 1 <= len(faces) <= MAX_FACES:
            raise ValueError
        verts = [_vector(v) for v in vertices]
        polygons = []
        loops = 0
        for face in faces:
            if type(face) not in (list, tuple) or len(face) not in (3, 4):
                raise ValueError
            if any(type(i) is not int or not 0 <= i < len(verts) for i in face):
                raise ValueError
            if len(set(face)) != len(face):
                raise ValueError
            loops += len(face)
            if loops > MAX_LOOPS:
                raise ValueError
            polygons.append(tuple(face))
    except (ValueError, OverflowError):
        raise CaptureError('invalid_geometry') from None
    return verts, polygons


def _auto_frame(vertices, faces, view, width, height, margin):
    right, up = VIEWS[view]
    axes = (right.index(1), up.index(1))
    # Reject edge-on/collinear geometry, including faces with distinct indices
    # but coincident coordinates. A triangle fan handles triangles and quads.
    def area(a, b, c):
        x, y = axes
        return ((b[x] - a[x]) * (c[y] - a[y])
                - (b[y] - a[y]) * (c[x] - a[x]))
    if not any(area(vertices[f[0]], vertices[f[i]], vertices[f[i+1]]) != 0
               for f in faces for i in range(1, len(f)-1)):
        raise CaptureError('degenerate_geometry')
    bounds = [(min(v[i] for v in vertices), max(v[i] for v in vertices)) for i in range(3)]
    centre = tuple((lo + hi) / 2 for lo, hi in bounds)
    dx, dy = (bounds[i][1] - bounds[i][0] for i in axes)
    span_x = max(.1, max(dx, dy * width / height) * (1 + 2 * margin))
    if span_x > 4000:
        raise CaptureError('invalid_settings')
    return centre, span_x


def _request(vertices, faces, coordinate_system, view, centre, span_x, width, height, timeout_s, margin=None):
    verts, polygons = _geometry(vertices, faces)
    try:
        if type(coordinate_system) is not str or coordinate_system != 'WORLD_BU':
            raise ValueError
        if type(view) is not str or view not in VIEWS:
            raise ValueError
        for size in (width, height):
            if type(size) is not int or not 16 <= size <= 1024:
                raise ValueError
        if width * height > MAX_PIXELS:
            raise ValueError
        timeout_s = _number(timeout_s, .1, 60)
        if centre is None and span_x is None:
            margin = _number(.08 if margin is None else margin, 0, 1)
        else:
            if margin is not None:
                raise ValueError
            centre = _vector(centre)
            span_x = _number(span_x, .1, 4000)
    except (ValueError, OverflowError):
        raise CaptureError('invalid_settings') from None
    if centre is None:
        centre, span_x = _auto_frame(verts, polygons, view, width, height, margin)
    return dict(vertices=verts, faces=polygons, coordinate_system=coordinate_system,
                view=view, centre=centre, span_x=span_x, width=width, height=height), timeout_s


def _decode_png(data, width, height):
    """Bounded full PNG decode: RGBA8, noninterlaced; CRC/zlib/filter checks.

    Returns top-down RGBA rows for verification tests. No Pillow/NumPy/bpy.
    Reject unknown critical chunks, multiple streams, excess data and truncation.
    """
    def bad():
        raise ValueError('invalid PNG')
    if len(data) > MAX_FILE or data[:8] != b'\x89PNG\r\n\x1a\n':
        bad()
    pos, header, ended, idat_done = 8, False, False, False
    compressed = bytearray()
    while pos < len(data):
        if pos + 12 > len(data): bad()
        size, kind = struct.unpack_from('>I4s', data, pos)
        end = pos + 12 + size
        if end > len(data): bad()
        payload = data[pos + 8:end - 4]
        crc = struct.unpack_from('>I', data, end - 4)[0]
        if zlib.crc32(kind + payload) & 0xffffffff != crc: bad()
        if not header:
            if kind != b'IHDR' or size != 13: bad()
            if struct.unpack('>IIBBBBB', payload) != (width, height, 8, 6, 0, 0, 0): bad()
            header = True
        elif kind == b'IDAT':
            if idat_done: bad()
            compressed.extend(payload)
        elif kind == b'IEND':
            if size or not compressed or end != len(data): bad()
            ended = True
        else:
            if kind == b'IHDR' or not kind[0] & 32: bad()
            if compressed: idat_done = True
        pos = end
    if not ended: bad()
    stride = width * 4
    expected = height * (stride + 1)
    decoder = zlib.decompressobj()
    raw = decoder.decompress(compressed, expected + 1)
    if len(raw) != expected or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        bad()
    previous = bytearray(stride)
    rows = []
    for y in range(height):
        start = y * (stride + 1)
        method = raw[start]
        if method > 4: bad()
        row = bytearray(raw[start + 1:start + stride + 1])
        for x in range(stride):
            a = row[x - 4] if x >= 4 else 0
            b = previous[x]
            c = previous[x - 4] if x >= 4 else 0
            if method == 1: prediction = a
            elif method == 2: prediction = b
            elif method == 3: prediction = (a + b) // 2
            elif method == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                prediction = a if pa <= pb and pa <= pc else b if pb <= pc else c
            else: prediction = 0
            row[x] = (row[x] + prediction) & 255
        rows.append(bytes(row))
        previous = row
    return rows


def _kill_group(process):
    # Also kill descendants if the main worker already exited. start_new_session
    # makes the group private to this capture. Always reap our direct child.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def _run_worker(executable, root, timeout_s):
    env = {name: str(root) for name in ('HOME', 'TMPDIR', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME',
                                      'BLENDER_USER_CONFIG', 'BLENDER_USER_SCRIPTS',
                                      'BLENDER_USER_DATAFILES', 'MESA_SHADER_CACHE_DIR')}
    env.update(PATH='/usr/bin:/bin', OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1',
               PYTHONDONTWRITEBYTECODE='1', LIBGL_ALWAYS_SOFTWARE='1')
    try:
        process = subprocess.Popen([executable, '-I', '-B', str(root / 'worker.py')],
                                   cwd=root, env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   close_fds=True, start_new_session=True)
    except OSError:
        raise CaptureError('worker_start') from None
    try:
        try:
            status = process.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            raise CaptureError('worker_timeout') from None
        if status:
            raise CaptureError('worker_failed')
        return process.pid
    finally:
        _kill_group(process)


def _output(root, request, pid):
    try:
        png, info = root / 'capture.png', root / 'result.json'
        for path, limit in ((png, MAX_FILE), (info, 4096)):
            details = path.lstat()
            if not stat.S_ISREG(details.st_mode) or details.st_size > limit:
                raise ValueError
        metadata = json.loads(info.read_bytes())
        if metadata['schema'] != 'aiball3d.isolated_capture/1' or metadata['pid'] != pid:
            raise ValueError
        if (type(metadata['blender']) is not list
                or type(metadata['python']) is not list
                or len(metadata['blender']) not in (2, 3)
                or len(metadata['python']) not in (2, 3)
                or any(type(x) is not int or x < 0 for x in metadata['blender'] + metadata['python'])
                or not is_supported_runtime(metadata['blender'], metadata['python'], allow_list=True)):
            raise ValueError
        if request.get('projection') == 'perspective':
            return _perspective_output(png, metadata, request)
        right, up = VIEWS[request['view']]
        expected = OrthoProjection(request['centre'], right, up, request['span_x'],
                                   request['span_x'] * request['height'] / request['width'],
                                   request['width'], request['height'])
        actual = OrthoProjection(**metadata['calibration'])
        for name in ('centre', 'right', 'up', 'span_x', 'span_y', 'width', 'height'):
            a, b = getattr(actual, name), getattr(expected, name)
            if isinstance(a, tuple):
                if any(abs(x - y) > 1e-4 for x, y in zip(a, b)): raise ValueError
            elif abs(a - b) > 1e-4 * max(1, abs(b)): raise ValueError
        affine = metadata['world_to_pixel_2x4']
        origin = actual.world_to_pixel((0, 0, 0))
        expected_affine = [[actual.width * x / actual.span_x for x in actual.right] + [origin[0]],
                           [-actual.height * x / actual.span_y for x in actual.up] + [origin[1]]]
        if type(affine) is not list or len(affine) != 2:
            raise ValueError
        for row, expected_row in zip(affine, expected_affine):
            if type(row) is not list or len(row) != 4:
                raise ValueError
            for value, expected_value in zip(row, expected_row):
                value = _number(value, -1e9, 1e9)
                if abs(value - expected_value) > 1e-6 * max(1, abs(expected_value)):
                    raise ValueError
        if (metadata['engine'] != 'BLENDER_WORKBENCH' or metadata['coordinate_system'] != 'WORLD_BU'
                or metadata['render_addons'] != 0 or metadata['render_handlers'] != 0):
            raise ValueError
        _decode_png(png.read_bytes(), actual.width, actual.height)
        return Capture(png, actual, metadata)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError, zlib.error):
        raise CaptureError('worker_output') from None


@contextmanager
def capture_orthographic(vertices, faces, *, coordinate_system, python_executable,
                         temp_dir, view, width, height, centre=None, span_x=None,
                         margin=None, timeout_s=30):
    """Yield one Capture; delete its PNG and all scratch on context exit.

    Linux only, standalone cloud client. WORLD_BU = supplied XYZ in Blender
    world units, no transforms/units inferred. Views are front (+X,+Z), side
    (+Y,+Z), top (+X,+Y). Square pixels; span_y = span_x * height / width.
    Omit centre and span_x for automatic bounds framing; margin (default .08)
    adds that fraction of the fitted span on each side. Both explicit values
    select manual framing and cannot be combined with margin. Centre is the
    depth-zero plane; points outside frame/clipping are omitted.
    Limits: 4096 vertices, 8192 triangle/quad faces, 32768 loops; coordinates and
    centre +/-1000 BU; span_x .1..4000 BU; each dimension 16..1024; <=1M pixels;
    wall time .1..60 s. Worker: 8 GiB AS, 60 s CPU, 8 MiB/file, 128 descriptors.
    Errors raise CaptureError with a fixed bounded report(). Caller code inside
    the context retains its normal exception behavior. Do not copy output into
    the repository. temp_dir must be beneath the system temporary root.
    """
    request, timeout_s = _request(vertices, faces, coordinate_system, view, centre,
                                  span_x, width, height, timeout_s, margin)
    with _capture(request, timeout_s, python_executable, temp_dir) as result:
        yield result


@contextmanager
def _capture(request, timeout_s, python_executable, temp_dir):
    if (sys.platform != 'linux' or type(python_executable) is not str
            or len(python_executable) > 4096 or '\0' in python_executable
            or not os.path.isabs(python_executable)):
        raise CaptureError('invalid_runtime')
    # Reject a live Blender caller; this first slice is a standalone client.
    if 'bpy' in sys.modules:
        raise CaptureError('invalid_runtime')
    try:
        parent = Path(temp_dir).resolve(strict=True)
        repo = Path(__file__).resolve().parents[1]
        if (not parent.is_dir() or not parent.is_relative_to(Path(tempfile.gettempdir()).resolve())
                or parent.is_relative_to(repo)):
            raise ValueError
    except (OSError, ValueError, TypeError):
        raise CaptureError('invalid_temp_dir') from None
    started = time.monotonic()
    try:
        scratch = tempfile.TemporaryDirectory(prefix='aiball-t3-', dir=parent)
    except OSError:
        raise CaptureError('capture_io') from None
    try:
        try:
            directory = scratch.name
            root = Path(directory)
            sources = [('_compat.py', '_compat.py'), ('_capture_worker.py', 'worker.py'),
                       ('ortho_projection.py', 'ortho_projection.py')]
            if request.get('projection') == 'perspective':
                sources.append(('perspective_projection.py', 'perspective_projection.py'))
            for source, target in sources:
                (root / target).write_bytes(Path(__file__).with_name(source).read_bytes())
            (root / 'request.json').write_text(json.dumps(request, allow_nan=False), encoding='utf-8')
            pid = _run_worker(python_executable, root, timeout_s)
            result = _output(root, request, pid)
            result.metadata['elapsed_s'] = time.monotonic() - started
        except OSError:
            raise CaptureError('capture_io') from None
        yield result
    finally:
        try:
            scratch.cleanup()
        except OSError:
            raise CaptureError('capture_io') from None


def _perspective_output(png, metadata, request):
    if (metadata['engine'] != 'BLENDER_WORKBENCH' or metadata['coordinate_system'] != 'WORLD_BU'
            or metadata['render_addons'] != 0 or metadata['render_handlers'] != 0
            or metadata['projection'] != 'perspective' or 'world_to_pixel_2x4' in metadata
            or metadata['pixel_origin'] != 'top_left_edge'
            or metadata['pixel_centres'] != 'i+0.5,j+0.5'
            or abs(_number(metadata['clip_start'], .09, .11) - .1) > 1e-5
            or abs(_number(metadata['clip_end'], 19999, 20001) - 20000) > .01):
        raise ValueError
    actual = PerspectiveProjection(**metadata['calibration'])
    expected = PerspectiveProjection(**request['calibration'])
    for name in ('position', 'right', 'up', 'forward', 'tan_half_x', 'width', 'height'):
        a, b = getattr(actual, name), getattr(expected, name)
        a, b = (a, b) if isinstance(a, tuple) else ((a,), (b,))
        if any(abs(x-y) > 1e-5 * max(1, abs(y)) for x, y in zip(a, b)):
            raise ValueError
    _decode_png(png.read_bytes(), actual.width, actual.height)
    return Capture(png, actual, metadata)


def _perspective_request(vertices, faces, coordinate_system, width, height, target,
                         camera_position, camera_direction, margin, timeout_s):
    verts, polygons = _geometry(vertices, faces)
    # Reject geometrically collapsed faces even if another face is visible.
    for face in polygons:
        a = verts[face[0]]
        nonzero = False
        for i in range(1, len(face)-1):
            b, c = verts[face[i]], verts[face[i+1]]
            u = tuple(b[j]-a[j] for j in range(3))
            v = tuple(c[j]-a[j] for j in range(3))
            cross = (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
            nonzero |= any(cross)
        if not nonzero:
            raise CaptureError('degenerate_geometry')
    try:
        if coordinate_system != 'WORLD_BU' or type(coordinate_system) is not str:
            raise ValueError
        if any(type(n) is not int or not 16 <= n <= 1024 for n in (width, height)) or width*height > MAX_PIXELS:
            raise ValueError
        timeout_s = _number(timeout_s, .1, 60)
        target = _vector(target)
        if (camera_position is None) == (camera_direction is None):
            raise ValueError
        if camera_position is not None:
            position = _vector(camera_position)
            direction = tuple(a-b for a,b in zip(position, target))
            if margin is not None:
                raise ValueError
        else:
            direction = _vector(camera_direction)
            margin = _number(.08 if margin is None else margin, 0, 1)
        length = math.sqrt(sum(x*x for x in direction))
        if length < 1e-4:
            raise ValueError
        normal = tuple(x/length for x in direction)
        # Fixed world Z up; reject nearly vertical directions rather than unstable roll.
        horizontal = math.hypot(normal[0], normal[1])
        if horizontal < .01:
            raise ValueError
        right = (-normal[1]/horizontal, normal[0]/horizontal, 0.)
        up = (-normal[2]*right[1], normal[2]*right[0], horizontal)
        dot = lambda a,b: sum(x*y for x,y in zip(a,b))
        relative = [tuple(v[i]-target[i] for i in range(3)) for v in verts]
        tan_x = .36  # 36 mm horizontal sensor / (2 * 50 mm lens)
        tan_y = tan_x * height / width
        if camera_position is None:
            distance = max(dot(v, normal) + max(abs(dot(v,right))/tan_x, abs(dot(v,up))/tan_y)*(1+2*margin) for v in relative)
            distance = max(distance + .01, max(dot(v, normal) for v in relative) + .11)
            if distance > 10000:
                raise ValueError
            position = tuple(target[i]+distance*normal[i] for i in range(3))
        projection = PerspectiveProjection(position, right, up, tuple(-x for x in normal), tan_x, width, height)
        coords = []
        for v in verts:
            delta = tuple(v[i]-position[i] for i in range(3))
            depth = dot(delta, projection.forward)
            if not .1 < depth < 20000:
                raise ValueError
            x,y = projection.world_to_pixel(v)
            if not (0 <= x <= width and 0 <= y <= height):
                raise ValueError
            coords.append((x,y))
        if not any(abs((coords[f[i]][0]-coords[f[0]][0])*(coords[f[i+1]][1]-coords[f[0]][1]) - (coords[f[i]][1]-coords[f[0]][1])*(coords[f[i+1]][0]-coords[f[0]][0])) > 1e-8 for f in polygons for i in range(1,len(f)-1)):
            raise CaptureError('degenerate_geometry')
    except (ValueError, OverflowError, ZeroDivisionError):
        raise CaptureError('invalid_settings') from None
    calibration = {key: getattr(projection, key) for key in ('position','right','up','forward','tan_half_x','width','height')}
    return dict(vertices=verts, faces=polygons, coordinate_system=coordinate_system,
                projection='perspective', calibration=calibration, width=width, height=height), timeout_s


@contextmanager
def capture_perspective(vertices, faces, *, coordinate_system, python_executable, temp_dir,
                        width, height, target, camera_position=None, camera_direction=None,
                        margin=None, timeout_s=30):
    """Capture a bounded look-at pinhole view; see README for framing semantics."""
    request, timeout_s = _perspective_request(vertices, faces, coordinate_system, width, height,
                                               target, camera_position, camera_direction, margin, timeout_s)
    with _capture(request, timeout_s, python_executable, temp_dir) as result:
        yield result


@dataclass(frozen=True)
class MultiCapture:
    """Ordered (view, Capture) pairs and an optional uncalibrated sheet path."""
    views: tuple
    contact_sheet_path: Path | None


# Compact fixed bitmap lettering keeps sheet creation independent of external fonts.
_LETTERS = {
    'F': ('111', '100', '110', '100', '100'),
    'R': ('110', '101', '110', '101', '101'),
    'O': ('111', '101', '101', '101', '111'),
    'N': ('101', '111', '111', '111', '101'),
    'T': ('111', '010', '010', '010', '010'),
    'S': ('111', '100', '111', '001', '111'),
    'I': ('111', '010', '010', '010', '111'),
    'D': ('110', '101', '101', '101', '110'),
    'E': ('111', '100', '110', '100', '111'),
    'P': ('110', '101', '110', '100', '100'),
}


def _sheet_png(views, width, height):
    """Build a bounded horizontal RGBA sheet from already validated PNGs."""
    scale = max(1, min(4, width // 40))
    cell_width = max(width, 19 * scale)  # FRONT is 19 pixels wide.
    header = 5 * scale + 3
    sheet_width, sheet_height = cell_width * len(views), height + header
    rows = [bytearray(b'\xff\xff\xff\xff' * sheet_width) for _ in range(sheet_height)]
    for index, (name, capture) in enumerate(views):
        left = index * cell_width
        for char_index, char in enumerate(name.upper()):
            for y, bits in enumerate(_LETTERS[char]):
                for x, bit in enumerate(bits):
                    if bit == '1':
                        offset = (left + (char_index * 4 + x) * scale) * 4
                        for dy in range(scale):
                            rows[1 + y * scale + dy][offset:offset + 4 * scale] = b'\x00\x00\x00\xff' * scale
        decoded = _decode_png(capture.png_path.read_bytes(), width, height)
        for y, row in enumerate(decoded):
            offset = left * 4
            rows[y + header][offset:offset + width * 4] = row
    def chunk(kind, data):
        return (struct.pack('>I', len(data)) + kind + data
                + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff))
    raw = b''.join(b'\0' + row for row in rows)
    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>IIBBBBB', sheet_width, sheet_height, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


@contextmanager
def capture_orthographic_views(vertices, faces, *, coordinate_system, python_executable,
                               temp_dir, width, height, views=('front', 'side', 'top'),
                               margin=None, timeout_s=30, contact_sheet=False,
                               centre=None, span_x=None):
    """Yield ordered individually calibrated captures, optionally with a sheet.

    Each distinct view gets a fresh worker and its own timeout (0.1..60 seconds).
    The sheet is display-only; calibration applies solely to each individual PNG.
    All output paths exist only within the context, including on partial failure.
    """
    from contextlib import ExitStack

    if (type(views) not in (tuple, list) or not 1 <= len(views) <= len(VIEWS)
            or any(type(view) is not str or view not in VIEWS for view in views)
            or len(set(views)) != len(views) or type(contact_sheet) is not bool):
        raise CaptureError('invalid_settings')
    # Snapshot and validate every view before starting any workers.
    requests = [_request(vertices, faces, coordinate_system, view, centre, span_x,
                         width, height, timeout_s, margin)[0] for view in views]
    with ExitStack() as stack:
        captures = []
        for request in requests:
            view = request['view']
            capture = stack.enter_context(capture_orthographic(
                request['vertices'], request['faces'], coordinate_system=coordinate_system,
                python_executable=python_executable, temp_dir=temp_dir, view=view,
                width=width, height=height, centre=request['centre'],
                span_x=request['span_x'], timeout_s=timeout_s))
            captures.append((view, capture))
        sheet = None
        if contact_sheet:
            # Reuse the first private capture directory and its cleanup lifetime.
            sheet = captures[0][1].png_path.with_name('contact_sheet.png')
            try:
                sheet.write_bytes(_sheet_png(captures, width, height))
            except (OSError, ValueError, zlib.error):
                raise CaptureError('capture_io') from None
        yield MultiCapture(tuple(captures), sheet)
