# SPDX-License-Identifier: GPL-3.0-or-later
"""Thin Blender 5.2 LTS / 5.3 adapter with opt-in graph refresh for the bounded T8 lines core."""
from contextlib import ExitStack
import math
import threading
import time

from . import lines_core as core
from ._compat import is_supported_blender
from .mesh_audit import _base_matrix, _Stop as TransformStop


def _evaluated_size_bound(owner, base_mesh, mesh_type, max_elements, check, *, refresh=False):
    # Blender 5.2 LTS / 5.3 rna_Object_data_get calls BKE_mesh_wrapper_ensure_subdivision:
    # even reading owner.data can allocate a deferred subdivision result. RNA
    # exposes no non-materializing wrapper/cache-state query. Reject these
    # cached stacks (including disabled modifiers) before touching that getter.
    # Opt-in refresh accepts materialization; size is checked before copying.
    # See v5.2.4 source/blender/makesrna/intern/rna_object.cc, data_get.
    try:
        if owner.type != 'MESH' or owner.mode != 'OBJECT':
            raise core.Stop('evaluated_geometry_unavailable')
        for modifier in owner.modifiers:
            check()
            if modifier.type == 'SUBSURF' and not refresh:
                raise core.Stop('evaluated_size_unavailable')
        mesh = owner.data
        # Runtime result meshes need not carry ID.is_evaluated in 5.2 LTS / 5.3;
        # require the evaluated owner's distinct mesh, never the original ID.
        if not isinstance(mesh, mesh_type) or mesh == base_mesh or mesh.is_editmode:
            raise core.Stop('evaluated_geometry_unavailable')
        # RNA collection lengths read stored verts_num/faces_num/corners_num,
        # without traversing geometry (v5.2.4 rna_mesh.cc *_length functions).
        corners = len(mesh.loops)
        size = len(mesh.vertices) + len(mesh.polygons) + corners
        edges = len(mesh.edges)
    except core.Stop:
        raise
    except Exception:
        raise core.Stop('evaluated_size_unavailable') from None
    check()
    if size > max_elements:
        raise core.Stop('element_limit')
    # Apply the existing surface restriction before copying edges too: loose
    # edge counts otherwise have no bound in vertices + faces + corners.
    if edges * 2 != corners:
        raise core.Stop('open_or_nonmanifold_geometry')


def _copy(mesh, matrix, max_elements, check):
    # Reject size before any per-element reads; no tessellation/cache mutation.
    if len(mesh.vertices) + len(mesh.polygons) + len(mesh.loops) > max_elements:
        raise core.Stop('element_limit')
    if len(mesh.edges) * 2 != len(mesh.loops):
        raise core.Stop('open_or_nonmanifold_geometry')
    points, faces = [], []
    for vertex in mesh.vertices:
        check()
        p = tuple(vertex.co)
        if matrix is not None:
            p = tuple(math.fsum([matrix[r][3]] + [matrix[r][j]*p[j] for j in range(3)]) for r in range(3))
        points.append(p)
    for face in mesh.polygons:
        check()
        if face.loop_total not in (3, 4):
            raise core.Stop('unsupported_faces')
        faces.append(tuple(face.vertices))
    check()
    return points, faces


def _extract_mesh(obj, space, evaluated, refresh, max_elements, check, result):
    if threading.current_thread() is not threading.main_thread():
        raise core.Stop('main_thread_required')
    import bpy
    if not is_supported_blender(bpy.app.version):
        raise core.Stop('unsupported_blender')
    result['blender_version'] = bpy.app.version_string
    check()
    context = bpy.context
    if (not isinstance(obj, bpy.types.Object) or context.scene.objects.get(obj.name) != obj
            or context.view_layer.objects.get(obj.name) != obj):
        raise core.Stop('invalid_object')
    result['data']['object'] = dict(name=obj.name[:256], uid=str(obj.session_uid))
    if (obj.type != 'MESH' or obj.mode != 'OBJECT' or context.mode != 'OBJECT'
            or obj.instance_type != 'NONE' or obj.is_instancer or obj.is_from_instancer
            or len(obj.particle_systems) or obj.data.shape_keys is not None):
        raise core.Stop('unsupported_geometry')
    # Also check the stored mesh before Blender conversion can allocate.
    if len(obj.data.vertices) + len(obj.data.polygons) + len(obj.data.loops) > max_elements:
        raise core.Stop('element_limit')
    with ExitStack() as cleanup:
        if evaluated:
            if obj.hide_viewport or not obj.visible_get(view_layer=context.view_layer):
                raise core.Stop('evaluated_geometry_unavailable')
            graph = (context.evaluated_depsgraph_get() if refresh
                     else context.view_layer.depsgraph)
            owner = obj.evaluated_get(graph)
            check()
            if not owner.is_evaluated:
                raise core.Stop('evaluated_geometry_unavailable')
            _evaluated_size_bound(owner, obj.data, bpy.types.Mesh, max_elements, check,
                                  refresh=refresh)
            cleanup.callback(owner.to_mesh_clear)
            mesh = owner.to_mesh(preserve_all_data_layers=False, depsgraph=graph)
            check()
            if mesh is None:
                raise core.Stop('evaluated_geometry_unavailable')
            matrix = tuple(tuple(r) for r in owner.matrix_world) if space == 'WORLD' else None
            if not refresh:
                result['truncated']['reasons'].append('evaluation_freshness_unknown')
        else:
            mesh = obj.data
            matrix = _base_matrix(obj, check) if space == 'WORLD' else None
        if matrix is not None and any(not math.isfinite(v) for r in matrix for v in r):
            raise core.Stop('invalid_geometry')
        points, faces = _copy(mesh, matrix, max_elements, check)
    check()  # cleanup time belongs to the same budget
    return points, faces, context


def lines_scan(obj, stations, *, axis, width_axis, space, evaluated=True, refresh=False,
               tolerance=1e-6, budget_s=2.0, max_elements=core.MAX_ELEMENTS,
               allow_concave=None, contour_mode='single', contour_index=None,
               allow_multi_component=False):
    """Return <=3072-byte blenderbot.result/0 JSON; one explicit scene mesh.

    station plane: coordinate[axis] = position. Half-width is half of the
    width_axis span of one closed convex or valid triangulated/opt-in concave
    section (or explicit full_span / contour_span multi-contour section), over
    its full height. LOCAL means mesh coordinates before object transforms;
    WORLD uses world axes and includes object scale. Every length is in Blender
    units, no scene-unit conversion. Cached evaluation is never a
    freshness/verification claim. refresh=True requires evaluated=True and calls
    evaluated_depsgraph_get(): pending updates may evaluate and handlers may
    run, without suppression. Subdivision materialization is allowed only on
    this explicit refresh path.
    """
    started = time.monotonic()
    result = core.envelope([], None, None, None, None)
    try:
        table = core.options(
            stations, axis, width_axis, space, tolerance, budget_s, max_elements,
            allow_concave=allow_concave, contour_mode=contour_mode,
            contour_index=contour_index, allow_multi_component=allow_multi_component,
        )
        if (type(evaluated) is not bool or type(refresh) is not bool
                or (refresh and not evaluated)):
            raise core.Stop('invalid_input')
        result = core.envelope(table, axis, width_axis, space, float(tolerance))
        result['data']['geometry'] = (('evaluated_refreshed' if refresh else 'evaluated_cached')
                                      if evaluated else 'base')
        check = core.checker(started, budget_s)
        points, faces, _ = _extract_mesh(obj, space, evaluated, refresh, max_elements, check, result)
        core.scan_into(result, points, faces, table, max_elements, check, fresh=not evaluated or refresh)
    except TransformStop as exc:
        core.fail(result, exc.args[0])
    except core.Stop as exc:
        core.fail(result, exc.args[0], exc.args[1] if len(exc.args) > 1 else None)
    except ImportError:
        core.fail(result, 'blender_unavailable')
    except Exception:
        core.fail(result, 'backend_error')
    return core.pack(result)


def lines_scan_reference(
    obj, spec, sections, *, axis='X', width_axis='Y', space='WORLD',
    origin_world_bu=(0.0, 0.0, 0.0), evaluated=True, refresh=False,
    tolerance=None, scene_scale_length=None, normalized_units_per_bu=None,
    expected_object_names=None, min_confidence=0.5, allow_inferred=True,
    allow_concave=None, contour_mode='single', contour_index=None,
    allow_multi_component=False, budget_s=2.0, max_elements=core.MAX_ELEMENTS,
):
    """Compare one scene mesh's cross-sections against a calibrated S2 reference spec."""
    started = time.monotonic()
    result = core.envelope([], None, None, None, None)
    result['tool'] = 'lines_scan_reference'
    try:
        if (type(evaluated) is not bool or type(refresh) is not bool
                or (refresh and not evaluated)
                or type(max_elements) is not int or not 0 <= max_elements <= core.MAX_ELEMENTS
                or not 0 <= core.real(budget_s) <= 2):
            raise core.Stop('invalid_input')
        geometry = (('evaluated_refreshed' if refresh else 'evaluated_cached')
                    if evaluated else 'base')
        fresh = (not evaluated or refresh)
        # Validate spec and section requests before touching Blender if possible;
        # scene scale and object name are refined after Blender context verification.
        prelim_scale = 1.0 if scene_scale_length is None else core.real(scene_scale_length)
        requests, meta = core._prepare_reference_requests(
            spec, sections, axis, width_axis, space, origin_world_bu, prelim_scale,
            normalized_units_per_bu, expected_object_names, None, tolerance,
            min_confidence, allow_inferred, allow_concave, contour_mode, contour_index,
            allow_multi_component,
        )
        result = core.reference_envelope(requests, meta, axis, width_axis, space, geometry=geometry)
        check = core.checker(started, budget_s)
        points, faces, context = _extract_mesh(obj, space, evaluated, refresh, max_elements, check, result)
        actual_scale = ( prelim_scale if scene_scale_length is not None
                        else core.real(getattr(getattr(context.scene, 'unit_settings', None), 'scale_length', 1.0)))
        requests, meta = core._prepare_reference_requests(
            spec, sections, axis, width_axis, space, origin_world_bu, actual_scale,
            normalized_units_per_bu, expected_object_names, obj.name, tolerance,
            min_confidence, allow_inferred, allow_concave, contour_mode, contour_index,
            allow_multi_component,
        )
        refreshed_env = core.reference_envelope(requests, meta, axis, width_axis, space, geometry=geometry)
        refreshed_env['blender_version'] = result['blender_version']
        refreshed_env['data']['object'] = result['data']['object']
        refreshed_env['truncated']['reasons'] = list(result['truncated']['reasons'])
        result = refreshed_env
        core.scan_reference_into(result, points, faces, requests, meta, max_elements, check, fresh=fresh)
    except TransformStop as exc:
        core.fail(result, exc.args[0])
    except core.Stop as exc:
        core.fail(result, exc.args[0], exc.args[1] if len(exc.args) > 1 else None)
    except ImportError:
        core.fail(result, 'blender_unavailable')
    except Exception:
        core.fail(result, 'backend_error')
    return core.pack(result)

