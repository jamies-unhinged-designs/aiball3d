# SPDX-License-Identifier: GPL-3.0-or-later
"""External T3 packet-to-capture orchestration; no scene access or transport.

All image paths are temporary and valid only inside the context. Packet source
identities are untrusted descriptive metadata, not authenticated provenance.
"""
from contextlib import contextmanager
from dataclasses import dataclass

from .capture_geometry import capture_arguments
from .capture_packet import loads
from .isolated_capture import capture_orthographic_views, capture_perspective


@dataclass(frozen=True)
class PacketCapture:
    source_object: dict | None
    source_mesh: dict | None
    modifier_count: int | None
    views: tuple
    contact_sheet_path: object = None
    silhouette_paths: tuple = ()
    sources: tuple = ()


def _packet(data):
    packet = loads(data)  # Enforces the 1 MiB encoded limit and packet schema.
    from .multi_capture_geometry import SCHEMA, multi_arguments
    if packet['schema'] == SCHEMA:
        geometry, _ = multi_arguments(packet)
        return packet, geometry
    return packet, capture_arguments(packet)


def _result(packet, views, sheet=None):
    from .multi_capture_geometry import SCHEMA, multi_arguments
    if packet['schema'] == SCHEMA:
        _, sources = multi_arguments(packet)
        return PacketCapture(None, None, None, views, sheet, sources=sources)
    return PacketCapture(dict(packet['source_object']), dict(packet['source_mesh']),
                         packet['modifier_count'], views, sheet)


@contextmanager
def capture_packet_views(data, *, python_executable, temp_dir, width, height,
                         views=('front', 'side', 'top'), margin=None,
                         timeout_s=30, contact_sheet=False, centre=None, span_x=None):
    """Capture one or more orthographic views from bounded packet JSON bytes.

    Each (name, Capture) retains its own image calibration and metadata. The
    optional sheet is display-only and has no world calibration. All files are
    removed on context exit or failure; temp_dir follows the isolated API rules.
    """
    packet, geometry = _packet(data)
    with capture_orthographic_views(**geometry, python_executable=python_executable,
                                    temp_dir=temp_dir, width=width, height=height,
                                    views=views, margin=margin, timeout_s=timeout_s,
                                    contact_sheet=contact_sheet, centre=centre,
                                    span_x=span_x) as result:
        yield _result(packet, result.views, result.contact_sheet_path)


@contextmanager
def capture_packet_perspective(data, *, python_executable, temp_dir, width, height,
                               target, camera_position=None, camera_direction=None,
                               margin=None, timeout_s=30):
    """Capture one perspective view; its calibration is depth-dependent."""
    packet, geometry = _packet(data)
    with capture_perspective(**geometry, python_executable=python_executable,
                             temp_dir=temp_dir, width=width, height=height,
                             target=target, camera_position=camera_position,
                             camera_direction=camera_direction, margin=margin,
                             timeout_s=timeout_s) as result:
        yield _result(packet, (('perspective', result),))


@contextmanager
def _capture_packet_mixed(data, *, python_executable, temp_dir, width, height,
                         views, margin=None, timeout_s=30, contact_sheet=False,
                         centre=None, span_x=None, target=None, camera_position=None,
                         camera_direction=None):
    """Capture an ordered mix using the existing validated isolated workers."""
    from contextlib import ExitStack
    from .isolated_capture import (_capture, _request, _perspective_request,
                                   _sheet_png, CaptureError)
    import zlib

    packet, geometry = _packet(data)
    vertices, faces = geometry['vertices'], geometry['faces']
    if target is None and camera_position is None and camera_direction is None:
        target = tuple((min(v[i] for v in vertices) + max(v[i] for v in vertices)) / 2
                       for i in range(3))
        camera_direction = (1, -2, 1)
    # Validate every projection before entering any worker context.
    requests = []
    for view in views:
        if view == 'persp':
            request, _ = _perspective_request(vertices, faces, geometry['coordinate_system'],
                width, height, target, camera_position, camera_direction, margin, timeout_s)
        else:
            request, _ = _request(vertices, faces, geometry['coordinate_system'], view,
                centre, span_x, width, height, timeout_s, margin)
        requests.append((view, request))
    with ExitStack() as stack:
        captures = tuple((name, stack.enter_context(_capture(request, timeout_s,
                         python_executable, temp_dir))) for name, request in requests)
        sheet = None
        if contact_sheet:
            sheet = captures[0][1].png_path.with_name('contact_sheet.png')
            try:
                sheet.write_bytes(_sheet_png(captures, width, height))
            except (OSError, ValueError, zlib.error):
                raise CaptureError('capture_io') from None
        yield _result(packet, captures, sheet)
