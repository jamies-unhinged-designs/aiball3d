# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded, explicit multi-object base-geometry transfer from Blender."""
import threading
import time

from ._compat import is_supported_runtime
from .capture_geometry import (GeometryTransferError, MAX_ELEMENTS, MAX_FACES,
                               MAX_LOOPS, MAX_VERTICES, extract_capture_geometry)

SCHEMA = 'aiball3d.capture_geometry_set/1'
MAX_OBJECTS = 32
MAX_COLLECTIONS = 4096
MAX_COLLECTION_OBJECTS = 100000
MAX_AREAS = 4096


def _visibility(objects, context, check):
    """Refuse hidden, excluded or ambiguous paths and active local views."""
    layer = context.view_layer
    areas = 0
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            check()
            areas += 1
            if areas > MAX_AREAS:
                raise GeometryTransferError('visibility_unavailable')
            if area.type == 'VIEW_3D' and area.spaces.active.local_view is not None:
                raise GeometryTransferError('visibility_unavailable')
    wanted = {o.session_uid for o in objects}
    found = set()
    stack = [(layer.layer_collection, False)]
    nodes = scans = 0
    while stack:
        node, blocked = stack.pop()
        check()
        nodes += 1
        if nodes > MAX_COLLECTIONS:
            raise GeometryTransferError('visibility_unavailable')
        collection = node.collection
        blocked = (blocked or node.exclude or node.hide_viewport or node.holdout
                   or node.indirect_only or collection.hide_viewport or collection.hide_render)
        for obj in collection.objects:
            check()
            scans += 1
            if scans > MAX_COLLECTION_OBJECTS:
                raise GeometryTransferError('visibility_unavailable')
            if obj.session_uid in wanted:
                found.add(obj.session_uid)
                if blocked:
                    raise GeometryTransferError('visibility_unavailable')
        if len(stack) + len(node.children) + nodes > MAX_COLLECTIONS:
            raise GeometryTransferError('visibility_unavailable')
        stack.extend((child, blocked) for child in node.children)
    if found != wanted:
        raise GeometryTransferError('visibility_unavailable')
    for obj in objects:
        check()
        if (obj.hide_render or obj.hide_viewport or obj.hide_get(view_layer=layer)
                or not obj.visible_get(view_layer=layer)
                or not obj.visible_camera):
            raise GeometryTransferError('visibility_unavailable')


def extract_capture_geometries(objects, *, evaluated=False, max_objects=MAX_OBJECTS,
                               max_vertices=MAX_VERTICES, max_faces=MAX_FACES,
                               max_elements=MAX_ELEMENTS, budget_s=2.0):
    """Copy explicit visible original meshes as one all-or-nothing envelope.

    Limits are aggregate. Any restricted collection path or local view is
    refused. Visibility is inspected without updates, operators or mutations.
    """
    started = time.monotonic()
    if (type(objects) not in (list, tuple) or not objects
            or type(evaluated) is not bool
            or any(type(v) is not int or not 0 <= v <= cap for v, cap in (
                (max_objects, MAX_OBJECTS), (max_vertices, MAX_VERTICES),
                (max_faces, MAX_FACES), (max_elements, MAX_ELEMENTS)))
            or len(objects) > max_objects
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
        import bpy
        import sys
        if not is_supported_runtime(bpy.app.version, sys.version_info):
            raise GeometryTransferError('unsupported_blender')
        check()
        if any(not isinstance(o, bpy.types.Object) or o.is_evaluated for o in objects):
            raise GeometryTransferError('invalid_object')
        ids = [o.session_uid for o in objects]
        if len(set(ids)) != len(ids):
            raise GeometryTransferError('invalid_object')
        _visibility(objects, bpy.context, check)
        totals = [0, 0, 0, 0]
        for obj in objects:
            check()
            if obj.type != 'MESH':
                raise GeometryTransferError('unsupported_geometry')
            mesh = obj.data
            counts = [len(mesh.vertices), len(mesh.polygons), len(mesh.loops), len(mesh.edges)]
            totals = [a+b for a, b in zip(totals, counts)]
            if (totals[0] > max_vertices or totals[1] > max_faces
                    or totals[2] > MAX_LOOPS or totals[3] > MAX_LOOPS
                    or sum(totals) > max_elements):
                raise GeometryTransferError('geometry_limit')
        records = []
        for obj in objects:
            check()
            records.append(extract_capture_geometry(obj, evaluated=False,
                           max_vertices=max_vertices, max_faces=max_faces,
                           max_elements=max_elements, budget_s=max(0, budget_s - (time.monotonic()-started))))
        result = {'schema': SCHEMA, 'objects': records}
        # Enforce the wire cap even when callers do not immediately serialize.
        from .capture_packet import dumps
        dumps(result)
        check()
        return result
    except GeometryTransferError:
        raise
    except ImportError:
        raise GeometryTransferError('blender_unavailable') from None
    except Exception:
        raise GeometryTransferError('backend_error') from None


def multi_arguments(packet):
    """Validate and flatten a complete envelope, retaining object ranges."""
    from .capture_geometry import capture_arguments
    from .isolated_capture import _geometry, CaptureError
    if (type(packet) is not dict or set(packet) != {'schema', 'objects'}
            or packet['schema'] != SCHEMA or type(packet['objects']) is not list
            or not 1 <= len(packet['objects']) <= MAX_OBJECTS):
        raise GeometryTransferError('invalid_packet')
    vertices, faces, sources, ids = [], [], [], set()
    loops = edges = 0
    for record in packet['objects']:
        geometry = capture_arguments(record)
        uid = int(record['source_object']['uid'])
        if uid in ids:
            raise GeometryTransferError('invalid_packet')
        ids.add(uid)
        verts, polygons = geometry['vertices'], geometry['faces']
        loops += sum(map(len, polygons))
        edges += len({tuple(sorted((a, b))) for face in polygons
                      for a, b in zip(face, face[1:] + face[:1])})
        if (len(vertices) + len(verts) + len(faces) + len(polygons) + loops + edges > MAX_ELEMENTS
                or edges > MAX_LOOPS
                or len(vertices) + len(verts) > MAX_VERTICES
                or len(faces) + len(polygons) > MAX_FACES or loops > MAX_LOOPS):
            raise GeometryTransferError('geometry_limit')
        vstart, fstart = len(vertices), len(faces)
        vertices.extend(verts)
        faces.extend(tuple(i + vstart for i in face) for face in polygons)
        sources.append(dict(source_object=dict(record['source_object']),
                            source_mesh=dict(record['source_mesh']),
                            modifier_count=record['modifier_count'],
                            vertex_range=(vstart, len(vertices)),
                            face_range=(fstart, len(faces))))
    try:
        vertices, faces = _geometry(vertices, faces)
    except CaptureError:
        raise GeometryTransferError('invalid_geometry') from None
    return dict(vertices=vertices, faces=faces, coordinate_system='WORLD_BU'), tuple(sources)
