# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded external packet view_capture; never call from a Blender process."""
from contextlib import contextmanager, ExitStack
from dataclasses import replace
import struct
import zlib

from .external_capture import _capture_packet_mixed, capture_packet_perspective, capture_packet_views
from .isolated_capture import CaptureError, _decode_png
from .persistent_capture import Publisher


def _silhouette_png(path, size):
    """Encode opaque black/white RGBA pixels from the source alpha channel."""
    rows = _decode_png(path.read_bytes(), size, size)
    raw = b''.join(b'\0' + b''.join(
        b'\xff\xff\xff\xff' if alpha else b'\0\0\0\xff'
        for alpha in row[3::4]) for row in rows)

    def chunk(kind, data):
        return (struct.pack('>I', len(data)) + kind + data
                + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff))
    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


@contextmanager
def view_capture(packet_bytes, *, python_executable, temp_dir,
                 views=('front', 'side', 'top'), projection='ortho',
                 shading='solid', size=1024, margin=None, sheet=False,
                 silhouette=False, targets=None, out_dir=None, backend='auto',
                 centre=None, span_x=None, target=None, camera_position=None,
                 camera_direction=None, timeout_s=30):
    """Yield a PacketCapture with temporary or explicitly published image paths.

    See README for the supported subset, framing and fixed Workbench appearance.
    Unsupported options raise ValueError before starting a worker. Packet and
    worker validation errors retain their existing fixed error codes.
    """
    if type(views) not in (tuple, list) or not views or any(type(v) is not str for v in views):
        raise ValueError('views must be a nonempty list or tuple of supported names')
    if type(projection) is not str or projection not in ('ortho', 'perspective'):
        raise ValueError('projection must be ortho or perspective')
    if type(shading) is not str or shading != 'solid' or type(backend) is not str or backend != 'auto':
        raise ValueError('only solid shading and the auto backend are supported')
    if targets is not None:
        raise ValueError('targets are unsupported; supply packet bytes')
    if type(sheet) is not bool or type(silhouette) is not bool:
        raise ValueError('sheet and silhouette must be boolean')
    if type(size) is not int or not 16 <= size <= 1024:
        raise ValueError('size must be an integer from 16 to 1024')
    mixed = 'persp' in views and len(views) > 1
    if mixed:
        if (any(v not in ('front', 'side', 'top', 'persp') for v in views)
                or len(set(views)) != len(views)):
            raise ValueError('views must be distinct front, side, top or persp')
        capture = _capture_packet_mixed(packet_bytes, python_executable=python_executable,
            temp_dir=temp_dir, width=size, height=size, views=views, margin=margin,
            contact_sheet=sheet, centre=centre, span_x=span_x, target=target,
            camera_position=camera_position, camera_direction=camera_direction,
            timeout_s=timeout_s)
    elif projection == 'ortho':
        if (any(v not in ('front', 'side', 'top') for v in views)
                or len(set(views)) != len(views)):
            raise ValueError('ortho views must be distinct front, side or top')
        if target is not None or camera_position is not None or camera_direction is not None:
            raise ValueError('perspective camera options require perspective projection')
        capture = capture_packet_views(packet_bytes, python_executable=python_executable,
            temp_dir=temp_dir, width=size, height=size, views=views, margin=margin,
            contact_sheet=sheet, centre=centre, span_x=span_x, timeout_s=timeout_s)
    else:
        if tuple(views) != ('persp',) or sheet:
            raise ValueError('perspective requires views=("persp",) and sheet=False')
        if centre is not None or span_x is not None:
            raise ValueError('centre and span_x require ortho projection')
        capture = capture_packet_perspective(packet_bytes, python_executable=python_executable,
            temp_dir=temp_dir, width=size, height=size, target=target,
            camera_position=camera_position, camera_direction=camera_direction,
            margin=margin, timeout_s=timeout_s)
    with ExitStack() as stack:
        if out_dir is not None:
            publisher = Publisher(out_dir)
            stack.callback(publisher.close)
        result = stack.enter_context(capture)
        if silhouette:
            paths = []
            try:
                for name, image in result.views:
                    path = image.png_path.with_name('silhouette.png')
                    path.write_bytes(_silhouette_png(image.png_path, size))
                    paths.append((name, path))
            except (OSError, ValueError, zlib.error):
                raise CaptureError('capture_io') from None
            result = replace(result, silhouette_paths=tuple(paths))
        if out_dir is not None:
            result = publisher.publish(result)
        yield result
