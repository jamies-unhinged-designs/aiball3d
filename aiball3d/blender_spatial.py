# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only, direct Blender pair adapter for the provisional T11 contract.

Call on Blender's main thread in Object Mode. No operators, transport, scene
writes, conversions or instance expansion. The pure spatial package is unchanged.
Dependency-graph evaluation and BVH creation are synchronous: the shared two
second budget stops subsequent work, but cannot preempt those Blender calls.
"""

from contextlib import ExitStack
import math
import time

from .spatial import engine as core


def _request(request, result):
    core._shape(request, ("context", "subject", "support"),
                ("tolerance_m", "tolerance_bu"))
    result["context"] = core._context(request["context"])
    result["subject"] = core._identity(request["subject"])
    result["support"] = core._identity(request["support"])
    if (result["subject"]["uid"] == result["support"]["uid"]
            or result["subject"]["name"] == result["support"]["name"]
            or ("tolerance_m" in request and "tolerance_bu" in request)):
        raise core._Stop("invalid_request")
    for key in ("tolerance_m", "tolerance_bu"):
        if key in request:
            core._real(request[key], "invalid_request")


def _target(context, identity):
    obj = context.view_layer.objects.get(identity["name"])
    if obj is None or str(obj.session_uid) != identity["uid"]:
        raise core._Stop("target_mismatch")
    if (obj.type != "MESH" or obj.mode != "OBJECT"
            or obj.library is not None or obj.override_library is not None
            or obj.data.library is not None or obj.data.override_library is not None
            or obj.instance_type != "NONE" or obj.is_instancer
            or obj.is_from_instancer or len(obj.particle_systems)
            or not obj.visible_get(view_layer=context.view_layer)
            or obj.hide_viewport or obj.hide_get(view_layer=context.view_layer)
            or obj.data.shape_keys is not None):
        raise core._Stop("unsupported_geometry")
    return obj


def _sizes(meshes, check):
    """Check RNA counts before scanning polygons, copying or triangulating."""
    if (sum(len(m.vertices) for m in meshes) > core.MAX_VERTICES
            or sum(len(m.loops) for m in meshes) > core.MAX_LOOPS
            or any(len(m.polygons) > core.MAX_TRIANGLES for m in meshes)):
        raise core._Stop("geometry_limit", partial=True)
    counts = []
    for mesh in meshes:
        if not len(mesh.vertices) or not len(mesh.polygons):
            raise core._Stop("invalid_geometry")
        triangles = 0
        for i, polygon in enumerate(mesh.polygons):
            if i % 256 == 0:
                check()
            if polygon.loop_total < 3:
                raise core._Stop("invalid_geometry")
            triangles += polygon.loop_total - 2
            if triangles > core.MAX_TRIANGLES:
                raise core._Stop("geometry_limit", partial=True)
        counts.append(triangles)
    if len(meshes[0].vertices) + counts[0] > core.MAX_CANDIDATES:
        raise core._Stop("geometry_limit", partial=True)
    check()


def _copy_mesh(mesh, matrix, identity, check):
    if any(not math.isfinite(v) for row in matrix for v in row):
        raise core._Stop("invalid_geometry")
    vertices = []
    for i, vertex in enumerate(mesh.vertices):
        if i % 256 == 0:
            check()
        point = tuple(float(v) for v in matrix @ vertex.co)
        if any(not math.isfinite(v) or abs(v) > core.FLOAT32_MAX for v in point):
            raise core._Stop("invalid_geometry")
        vertices.append(point)
    check()
    mesh.calc_loop_triangles()
    check()
    if len(mesh.loop_triangles) > core.MAX_TRIANGLES:
        raise core._Stop("geometry_limit", partial=True)
    triangles = []
    for i, triangle in enumerate(mesh.loop_triangles):
        if i % 256 == 0:
            check()
        indices = tuple(int(j) for j in triangle.vertices)
        if len(indices) != 3 or any(not 0 <= j < len(vertices) for j in indices):
            raise core._Stop("invalid_geometry")
        triangles.append(indices)
    if not triangles:
        raise core._Stop("invalid_geometry")
    return core.WorldMesh(dict(identity), vertices, triangles)


def _extract(context, objects, identities, check):
    check()
    depsgraph = context.evaluated_depsgraph_get()
    check()
    with ExitStack() as cleanup:
        meshes, matrices = [], []
        for obj in objects:
            check()
            evaluated = obj.evaluated_get(depsgraph)
            check()
            # Register before allocation, including a to_mesh failure path.
            cleanup.callback(evaluated.to_mesh_clear)
            mesh = evaluated.to_mesh(preserve_all_data_layers=False, depsgraph=depsgraph)
            check()
            if mesh is None:
                raise core._Stop("invalid_geometry")
            meshes.append(mesh)
            matrices.append(evaluated.matrix_world.copy())
        _sizes(meshes, check)
        pair = tuple(_copy_mesh(m, matrix, identity, check)
                     for m, matrix, identity in zip(meshes, matrices, identities))
    # Temporary meshes are gone before the pure engine or BVH sees the copies.
    check()
    return pair


def _support_caster(support, check):
    """Private closure bound to the exact extracted support, built on first ray."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    tree = None

    def cast(x, y, top, bottom):
        nonlocal tree
        check()
        distance = top - bottom
        if not math.isfinite(distance) or not 0 < distance <= core.FLOAT32_MAX:
            raise core._Stop("invalid_geometry")
        if tree is None:
            tree = BVHTree.FromPolygons(support.vertices, support.triangles,
                                       all_triangles=True, epsilon=0.0)
            check()
        hit, _normal, _index, _distance = tree.ray_cast(
            Vector((x, y, top)), Vector((0.0, 0.0, -1.0)), distance)
        check()
        return None if hit is None else float(hit.z)

    return cast


def spatial_map(request, *, clock=time.monotonic):
    """Return the Step 1a capped JSON envelope for two current Blender targets.

    Resolve exact names/session UIDs in the current scene/view layer and reject
    stale context before evaluation. Measure the current dependency graph's
    evaluated meshes, including viewport-enabled modifier stacks. Geometry and
    time limits apply before and after evaluation; instances are not expanded.
    The callable accepts no caller-supplied geometry or caster. Blender APIs are
    imported only here; importing the adapter does not initialize Blender.
    """
    result = core._envelope()
    started = last = None

    def now():
        nonlocal last
        value = core._real(clock(), "backend_error")
        if last is not None and value < last:
            raise core._Stop("backend_error")
        last = value
        return value

    def check():
        if now() - started >= core.BUDGET_SECONDS:
            raise core._Stop("deadline", partial=True)

    try:
        started = now()
        check()
        _request(request, result)
        import bpy

        context = bpy.context
        scene = context.scene
        observed = {"scene_uid": str(scene.session_uid),
                    "view_layer": context.view_layer.name,
                    "frame": scene.frame_current, "subframe": scene.frame_subframe}
        if result["context"] != core._context(observed, "context_mismatch"):
            raise core._Stop("context_mismatch")
        if context.mode != "OBJECT":
            raise core._Stop("unsupported_geometry")
        units = scene.unit_settings
        result["units"], result["tolerance"] = core._units(
            request, units.system, units.scale_length)
        objects = tuple(_target(context, result[k]) for k in ("subject", "support"))
        check()
        _sizes([o.data for o in objects], check)
        subject, support = _extract(context, objects,
                                    (result["subject"], result["support"]), check)
        return core.spatial_map(request, observed, subject, support,
                                unit_system=units.system, scale_length=units.scale_length,
                                caster=_support_caster(support, check),
                                clock=now, start_time=started)
    except core._Stop as stop:
        result.update(state="partial" if stop.partial else "error")
        if stop.partial:
            result["reasons"].append(stop.code)
        else:
            result["error"] = stop.code
    except Exception:
        result.update(state="error", error="backend_error")
    try:
        elapsed = max(0.0, now() - started) if started is not None else 0.0
        result["elapsed_ms"] = (2**31 - 1 if elapsed >= (2**31 - 1) / 1000
                                else math.floor(elapsed * 1000))
    except Exception:
        result.update(state="error", error="backend_error")
    return core._encode(result)
