# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only T3 base-mesh transfer; lazy Blender import, no execution/I/O path."""
import math
import threading
import time

from ._compat import is_supported_runtime
from .isolated_capture import MAX_VERTICES, MAX_FACES, MAX_LOOPS, CaptureError, _geometry
from .mesh_audit import _base_matrix, _Stop as TransformStop

# Include edges in the source work allowance, even though capture uses faces.
MAX_ELEMENTS = MAX_VERTICES + MAX_FACES + 2 * MAX_LOOPS
SCHEMA = 'aiball3d.capture_geometry/1'
ERRORS = {
    'invalid_input': 'Expected bounded extraction options.',
    'main_thread_required': 'Extract on the Blender main thread.',
    'blender_unavailable': 'Blender is unavailable.',
    'unsupported_blender': 'Requires Blender 5.2 LTS or 5.3 and Python 3.13.',
    'invalid_object': 'Supply one original object in the current scene and view layer.',
    'unsupported_geometry': 'Requires an Object Mode base mesh without instances or shape keys.',
    'evaluated_unsupported': 'Modifier-evaluated extraction is unsupported.',
    'base_transform_unavailable': 'Transform requires graph evaluation or an unsupported parent chain.',
    'geometry_limit': 'Source mesh exceeds configured vertex, face, loop or element limits.',
    'unsupported_faces': 'Only triangle and quad faces are supported.',
    'incomplete_geometry': 'Loose vertices or wire edges cannot be transferred as faces.',
    'invalid_geometry': 'Expected finite WORLD_BU coordinates within +/-1000 and valid face indices.',
    'invalid_packet': 'Expected a complete base-geometry transfer packet.',
    'packet_too_large': 'Transfer packet exceeds the byte limit.',
    'deadline': 'Extraction exceeded its cooperative time budget.',
    'backend_error': 'Could not read the complete source geometry.',
    'visibility_unavailable': 'Target visibility is hidden, excluded or ambiguous.',
}


class GeometryTransferError(Exception):
    """Fixed report; never expose backend messages or partial geometry."""
    def __init__(self, code):
        self.code = code
        super().__init__(ERRORS[code])

    def report(self):
        return dict(ok=False, code=self.code, message=ERRORS[self.code])


def _identity(value):
    if (type(value) is not dict or set(value) != {'name', 'uid'}
            or type(value['name']) is not str or not 1 <= len(value['name']) <= 256
            or type(value['uid']) is not str or not 1 <= len(value['uid']) <= 20
            or not value['uid'].isascii() or not value['uid'].isdigit()
            or int(value['uid']) <= 0):
        raise GeometryTransferError('invalid_packet')


def capture_arguments(packet):
    """Validate an in-memory/JSON-decoded packet; return copied capture kwargs.

    Pass these kwargs explicitly to capture_orthographic in a standalone client.
    Framing/runtime/temp-root settings are still required. This function never
    starts a process, renders or writes files. Provenance stays with the caller;
    object/mesh names and session UIDs are observations, not authenticated IDs.
    """
    if (type(packet) is not dict or set(packet) != {
            'schema', 'source_object', 'source_mesh', 'geometry', 'coordinate_system',
            'modifiers_excluded', 'modifier_count', 'vertices', 'faces'}
            or packet['schema'] != SCHEMA or packet['geometry'] != 'base'
            or packet['coordinate_system'] != 'WORLD_BU'
            or packet['modifiers_excluded'] is not True
            or type(packet['modifier_count']) is not int
            or not 0 <= packet['modifier_count'] <= 65535):
        raise GeometryTransferError('invalid_packet')
    _identity(packet['source_object'])
    _identity(packet['source_mesh'])
    try:
        vertices, faces = _geometry(packet['vertices'], packet['faces'])
    except CaptureError:
        raise GeometryTransferError('invalid_geometry') from None
    if len({index for face in faces for index in face}) != len(vertices):
        raise GeometryTransferError('incomplete_geometry')
    return dict(vertices=vertices, faces=faces, coordinate_system='WORLD_BU')


def _copy(mesh, matrix, max_vertices, max_faces, max_elements, check):
    # Stored RNA counts first: no per-element reads, list conversion, evaluated
    # data access or tessellation before the size checks.
    nv, ne, nf, nl = (len(mesh.vertices), len(mesh.edges), len(mesh.polygons), len(mesh.loops))
    if (nv > max_vertices or nf > max_faces or nl > MAX_LOOPS
            or ne > MAX_LOOPS or nv + ne + nf + nl > max_elements):
        raise GeometryTransferError('geometry_limit')
    if nv < 3 or nf < 1:
        raise GeometryTransferError('invalid_geometry')
    vertices, faces, used, surface_edges = [], [], set(), set()
    for vertex in mesh.vertices:
        check()
        p = tuple(vertex.co)
        vertices.append(tuple(math.fsum([matrix[r][3]] + [matrix[r][j] * p[j] for j in range(3)])
                              for r in range(3)))
    loops = 0
    for face in mesh.polygons:
        check()
        # loop_total is a scalar; never materialize an oversized n-gon.
        if face.loop_total not in (3, 4):
            raise GeometryTransferError('unsupported_faces')
        indices = tuple(face.vertices)
        if len(indices) != face.loop_total:
            raise GeometryTransferError('invalid_geometry')
        faces.append(indices)
        loops += len(indices)
        used.update(indices)
        surface_edges.update(tuple(sorted((a, b))) for a, b in zip(indices, indices[1:] + indices[:1]))
    if loops != nl:
        raise GeometryTransferError('invalid_geometry')
    # Validate the entire packet with the capture client's exact geometry rules.
    try:
        vertices, faces = _geometry(vertices, faces)
    except CaptureError:
        raise GeometryTransferError('invalid_geometry') from None
    if len(used) != nv:
        raise GeometryTransferError('incomplete_geometry')
    edges = set()
    for edge in mesh.edges:
        check()
        pair = tuple(sorted(edge.vertices))
        if pair not in surface_edges:
            raise GeometryTransferError('incomplete_geometry')
        edges.add(pair)
    if edges != surface_edges or len(edges) != ne:
        raise GeometryTransferError('invalid_geometry')
    check()
    return vertices, faces


def extract_capture_geometry(obj, *, evaluated=False, max_vertices=MAX_VERTICES,
                             max_faces=MAX_FACES, max_elements=MAX_ELEMENTS, budget_s=2.0):
    """Return a plain JSON-compatible packet for one explicit original mesh.

    Base geometry only; modifiers are always excluded and their count recorded.
    WORLD_BU is current channel-derived XYZ (including deltas, ordinary object
    parents and parent inverses), without scene-unit conversion. Reject graph-
    dependent transforms, Edit Mode, shape keys, instances, n-gons and loose
    geometry. Open/nonmanifold surfaces are allowed, as in the capture client.
    Limits may only be lowered; elements = vertices + edges + faces + loops.
    No operators, graph updates, evaluated reads, temporary meshes, handlers,
    selection/mode changes, file I/O, subprocesses or rendering. Budget is
    cooperative: an individual Blender read cannot be interrupted.
    """
    started = time.monotonic()
    if (type(evaluated) is not bool
            or any(type(v) is not int or not 0 <= v <= cap for v, cap in (
                (max_vertices, MAX_VERTICES), (max_faces, MAX_FACES), (max_elements, MAX_ELEMENTS)))
            or type(budget_s) not in (int, float) or not 0 <= budget_s <= 2):
        raise GeometryTransferError('invalid_input')
    if evaluated:
        raise GeometryTransferError('evaluated_unsupported')
    if threading.current_thread() is not threading.main_thread():
        raise GeometryTransferError('main_thread_required')

    def check():
        if time.monotonic() - started >= budget_s:
            raise GeometryTransferError('deadline')

    try:
        import sys
        import bpy
        if not is_supported_runtime(bpy.app.version, sys.version_info):
            raise GeometryTransferError('unsupported_blender')
        check()
        context = bpy.context
        if (not isinstance(obj, bpy.types.Object) or obj.is_evaluated
                or context.scene.objects.get(obj.name) != obj
                or context.view_layer.objects.get(obj.name) != obj):
            raise GeometryTransferError('invalid_object')
        if (obj.type != 'MESH' or obj.mode != 'OBJECT' or context.mode != 'OBJECT'
                or obj.instance_type != 'NONE' or obj.is_instancer or obj.is_from_instancer
                or len(obj.particle_systems)):
            raise GeometryTransferError('unsupported_geometry')
        mesh = obj.data  # original data only; evaluated data getter can allocate
        if (not isinstance(mesh, bpy.types.Mesh) or mesh.is_evaluated or mesh.is_editmode
                or mesh.shape_keys is not None):
            raise GeometryTransferError('unsupported_geometry')
        matrix = _base_matrix(obj, check)
        if any(not math.isfinite(v) for row in matrix for v in row):
            raise GeometryTransferError('invalid_geometry')
        vertices, faces = _copy(mesh, matrix, max_vertices, max_faces, max_elements, check)
        packet = dict(schema=SCHEMA, source_object=dict(name=obj.name, uid=str(obj.session_uid)),
                      source_mesh=dict(name=mesh.name, uid=str(mesh.session_uid)), geometry='base',
                      coordinate_system='WORLD_BU', modifiers_excluded=True,
                      modifier_count=len(obj.modifiers), vertices=vertices, faces=faces)
        _identity(packet['source_object'])
        _identity(packet['source_mesh'])
        if packet['modifier_count'] > 65535:
            raise GeometryTransferError('invalid_packet')
        check()
        return packet
    except GeometryTransferError:
        raise
    except TransformStop:
        raise GeometryTransferError('base_transform_unavailable') from None
    except ImportError:
        raise GeometryTransferError('blender_unavailable') from None
    except Exception:
        raise GeometryTransferError('backend_error') from None
