# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded T8 surface sections; standard library only, no Blender state.

Measures closed planar-triangle/quad surface cross-sections, supporting convex
contours, valid triangulated (or opt-in) concave contours, explicit multi-contour
modes (single, full_span, contour_span) with 3D component tracking, structured
section diagnostics, and independent S2 reference-spec comparisons.
"""
import json
import math
import time

MAX_BYTES = 3072
MAX_ELEMENTS = 40000  # vertices + faces + face corners; checked before copying
MAX_STATIONS = 16

# Fixed guidance only; station reasons and numerical/completeness data stay intact.
_UNKNOWN_GUIDANCE = {
    'unsupported_faces': 'Only planar triangle/quad faces are supported; n-gons are unsupported.',
    'nonplanar_face': 'All faces must be planar, including faces away from requested stations.',
    'degenerate_intersection': 'Vertex/edge touches or numerically degenerate cuts are unsupported.',
    'coplanar_intersection': 'The requested plane contains a mesh face; this cut is unsupported.',
    'outside_bounds': 'Check axis, position and LOCAL/WORLD frame against the object bounds.',
    'evaluation_freshness_unknown': 'Use evaluated=True, refresh=True for verdicts; handlers may run.',
    'nonconvex_or_ambiguous_section': 'Triangulate nonconvex cuts or inspect station diagnostic for self-intersection.',
    'multiple_contours': 'Use contour_mode="full_span" or "contour_span", or allow_multi_component=True.',
    'ambiguous_intersection': 'Inspect mesh topology at the station plane; contour graph is non-manifold or open.',
    'missing_section': 'No mesh faces intersect the station plane between disconnected components.',
    'precision_unavailable': 'Increase tolerance above station numeric precision eps.',
    'unsupported_geometry': 'Use a standard MESH object in OBJECT mode without shape keys, particles or instancing.',
    'open_or_nonmanifold_geometry': 'Close open boundaries and ensure every edge shares two consistently wound faces.',
    'degenerate_geometry': 'Remove zero-area faces or zero-length edges before sectioning.',
    'degenerate_or_nonconvex_face': 'Triangulate nonconvex or collinear polygon faces before sectioning.',
    'reference_missing': 'Supply a valid target present in spec["measurements"].',
    'reference_uncalibrated_or_unresolved': 'Calibrate the source view and resolve missing reference observations.',
    'reference_conflicting_or_provisional': 'Resolve cross-view conflicts before claiming reference agreement.',
    'reference_ambiguous_or_issue': 'Resolve open reference issues and ambiguous hidden topology.',
    'reference_inferred_not_allowed': 'Provide direct observed measurements or set allow_inferred=True.',
    'reference_low_confidence': 'Increase observation evidence/confidence above min_confidence.',
    'reference_scale_unavailable': 'Provide owner_length_m in spec or explicit normalized_units_per_bu with scope.',
    'reference_scope_mismatch': 'Match expected_object_names to the inspected object when using normalized scale.',
}

_FAIL_DIAGNOSTICS = {
    'unsupported_faces': {'category': 'unsupported_geometry', 'kind': 'ngon_face', 'action': 'triangulate_mesh'},
    'nonplanar_face': {'category': 'unsupported_geometry', 'kind': 'nonplanar_face', 'action': 'triangulate_mesh'},
    'degenerate_geometry': {'category': 'degenerate_or_coplanar_cut', 'kind': 'degenerate_face_or_edge',
                            'action': 'repair_degenerate_elements'},
    'degenerate_or_nonconvex_face': {'category': 'unsupported_geometry', 'kind': 'nonconvex_or_collinear_face',
                                     'action': 'triangulate_mesh'},
    'open_or_nonmanifold_geometry': {'category': 'unsupported_geometry', 'kind': 'open_or_nonmanifold_mesh',
                                     'action': 'close_or_repair_manifold_surface'},
    'precision_unavailable': {'category': 'numerical_precision', 'kind': 'tolerance_below_eps',
                              'action': 'increase_tolerance_or_rescale_coordinates'},
    'element_limit': {'category': 'unsupported_geometry', 'kind': 'element_limit_exceeded',
                      'action': 'reduce_mesh_elements_or_subdivision'},
    'unsupported_geometry': {'category': 'unsupported_geometry', 'kind': 'unsupported_object_state',
                             'action': 'use_plain_mesh_object_in_object_mode'},
    'evaluated_geometry_unavailable': {'category': 'unsupported_geometry', 'kind': 'evaluated_geometry_unavailable',
                                       'action': 'ensure_object_visible_and_evaluated_or_use_refresh'},
    'evaluated_size_unavailable': {'category': 'unsupported_geometry',
                                   'kind': 'deferred_subdivision_or_unbounded_cache',
                                   'action': 'use_evaluated_true_refresh_true'},
    'base_transform_unavailable': {'category': 'unsupported_geometry', 'kind': 'graph_dependent_transform',
                                   'action': 'use_evaluated_true_refresh_true_or_local_space'},
    'missing_section': {'category': 'multiple_disconnected_contours', 'kind': 'empty_mesh',
                        'action': 'supply_nonempty_closed_mesh'},
}

_STATION_KEYS = frozenset({
    'position', 'target_half_width', 'target_width',
    'allow_concave', 'contour_mode', 'contour_index', 'allow_multi_component',
})

_DEFAULT_CFG = {
    'allow_concave': None,
    'contour_mode': 'single',
    'contour_index': None,
    'allow_multi_component': False,
}


class Stop(Exception):
    pass


def real(value, code='invalid_input'):
    if type(value) not in (int, float):
        raise Stop(code)
    try:
        value = float(value)
    except (ValueError, OverflowError):
        raise Stop(code) from None
    if not math.isfinite(value) or abs(value) > 1e12:
        raise Stop(code)
    return value


def _section_cfg(allow_concave=None, contour_mode='single', contour_index=None, allow_multi_component=False):
    if (allow_concave is not None and type(allow_concave) is not bool
            or type(contour_mode) is not str or contour_mode not in ('single', 'full_span', 'contour_span')
            or type(allow_multi_component) is not bool):
        raise Stop('invalid_input')
    if contour_mode == 'contour_span':
        if type(contour_index) is not int or not 0 <= contour_index < MAX_ELEMENTS:
            raise Stop('invalid_input')
    elif contour_index is not None:
        raise Stop('invalid_input')
    return {
        'allow_concave': allow_concave,
        'contour_mode': contour_mode,
        'contour_index': contour_index,
        'allow_multi_component': allow_multi_component,
    }


def options(stations, axis, width_axis, space, tolerance, budget_s, max_elements,
            allow_concave=None, contour_mode='single', contour_index=None, allow_multi_component=False):
    if (type(axis) is not str or axis not in ('X', 'Y', 'Z')
            or type(width_axis) is not str or width_axis not in ('X', 'Y', 'Z')
            or axis == width_axis or type(space) is not str or space not in ('LOCAL', 'WORLD')
            or type(max_elements) is not int or not 0 <= max_elements <= MAX_ELEMENTS
            or not 0 <= real(budget_s) <= 2 or real(tolerance) <= 0
            or type(stations) not in (list, tuple) or not 1 <= len(stations) <= MAX_STATIONS):
        raise Stop('invalid_input')
    base_cfg = _section_cfg(allow_concave, contour_mode, contour_index, allow_multi_component)
    table = []
    for row in stations:
        if type(row) is not dict or 'position' not in row or not set(row.keys()) <= _STATION_KEYS:
            raise Stop('invalid_input')
        if ('target_half_width' in row) == ('target_width' in row):
            raise Stop('invalid_input')
        p = real(row['position'])
        if 'target_half_width' in row:
            w = real(row['target_half_width'])
        else:
            w = real(row['target_width']) / 2.0
        if w < 0:
            raise Stop('invalid_input')
        row_mode = row.get('contour_mode', base_cfg['contour_mode'])
        row_idx = row.get('contour_index', base_cfg['contour_index'] if row_mode == 'contour_span' else None)
        cfg = _section_cfg(
            row.get('allow_concave', base_cfg['allow_concave']),
            row_mode,
            row_idx,
            row.get('allow_multi_component', base_cfg['allow_multi_component']),
        )
        if 'target_width' in row:
            cfg['target_width'] = real(row['target_width'])
        table.append((p, w, cfg))
    return table


def envelope(table, axis, width_axis, space, tolerance):
    return dict(schema='blenderbot.result/0', tool='lines_scan', ok=True,
                blender_version=None, library_version='0.2.0', elapsed_s=None,
                summary=dict(status='partial', scan_complete=False, observation_complete=False,
                             stations_scanned=0, stations_measured=0),
                data=dict(axis=axis, width_axis=width_axis, space=space, units='blender_units',
                          method='closed_convex_section_half_span', tolerance=tolerance,
                          precision=None, geometry='supplied', stations=[
                              dict(index=i, position=item[0], target_half_width=item[1], actual_half_width=None,
                                   deviation=None, verdict='unknown', reason='not_scanned')
                              for i, item in enumerate(table)]),
                truncated=dict(shown=0, total=len(table), complete=False, reasons=[],
                               narrow_by='Use fewer stations or a smaller closed triangle/quad mesh.'),
                error=None)


def fail(result, code, diagnostic=None):
    result['truncated']['reasons'].append(code)
    diag = diagnostic if diagnostic is not None else _FAIL_DIAGNOSTICS.get(code)
    if diag is not None:
        result['data']['diagnostic'] = dict(diag)
    for row in result['data']['stations']:
        if row['reason'] == 'not_scanned':
            row['reason'] = code
            if diag is not None and 'diagnostic' not in row:
                row['diagnostic'] = dict(diag)
    if code in ('invalid_input', 'invalid_geometry', 'backend_error', 'blender_unavailable',
                'unsupported_blender', 'main_thread_required', 'invalid_object'):
        result['ok'] = False
        result['error'] = {'type': code}


def pack(result):
    def encode():
        return json.dumps(result, ensure_ascii=True, allow_nan=False, separators=(',', ':'))
    trunc = result['truncated']
    for row in result['data']['stations']:
        if row['reason'] in _UNKNOWN_GUIDANCE:
            trunc['narrow_by'] = _UNKNOWN_GUIDANCE[row['reason']]
            break
    if result['data']['stations'] == [] and trunc['reasons']:
        first_reason = trunc['reasons'][0]
        if first_reason in _UNKNOWN_GUIDANCE:
            trunc['narrow_by'] = _UNKNOWN_GUIDANCE[first_reason]
    trunc['shown'] = len(result['data']['stations'])
    if result.get('tool') == 'lines_scan_reference' and len(encode().encode()) > MAX_BYTES:
        for row in result['data']['stations']:
            if row.get('actual_half_width') is not None and isinstance(row.get('diagnostic'), dict):
                row['diagnostic'] = {'shape': row['diagnostic'].get('shape')}
            for k in ('position', 'position_m', 'expected_width', 'target_half_width',
                      'actual_width', 'actual_half_width', 'width_min', 'width_max',
                      'deviation', 'abs_deviation_width', 'pct_deviation', 'tolerance_width'):
                if isinstance(row.get(k), float):
                    row[k] = round(row[k], 6)
        if len(encode().encode()) > MAX_BYTES:
            for row in result['data']['stations']:
                for k in ('width_min', 'width_max', 'selected_observation'):
                    row.pop(k, None)
                if row.get('actual_half_width') is not None:
                    row.pop('diagnostic', None)
    # Reserve the omission marker. All free text is fixed except bounded identity.
    trunc['reasons'] = list(dict.fromkeys(trunc['reasons']))
    trunc['reasons'].append('bytes')
    if len(encode().encode()) > MAX_BYTES:
        trunc['complete'] = False
        result['summary']['status'] = 'partial'
        if 'object' in result['data']:
            result['data']['object']['name'] = None
        while len(encode().encode()) > MAX_BYTES and result['data']['stations']:
            result['data']['stations'].pop()
            trunc['shown'] -= 1
    else:
        trunc['reasons'].pop()
    return encode()


def checker(started, budget_s):
    def check():
        if time.monotonic() - started >= budget_s:
            raise Stop('deadline')
    return check


def sub(a, b):
    return tuple(a[i] - b[i] for i in range(3))


def cross(a, b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])


def dot(a, b):
    return math.fsum(x*y for x, y in zip(a, b))


def prepare(vertices, faces, max_elements, tolerance, table, check):
    if type(vertices) not in (list, tuple) or type(faces) not in (list, tuple):
        raise Stop('invalid_geometry')
    if len(vertices) + len(faces) > max_elements:
        raise Stop('element_limit', {
            'category': 'unsupported_geometry', 'kind': 'element_limit_exceeded',
            'max_elements': max_elements, 'action': 'reduce_mesh_elements_or_subdivision',
        })
    corners = 0
    for face in faces:
        check()
        if type(face) not in (list, tuple):
            raise Stop('invalid_geometry')
        corners += len(face)
        if len(vertices) + len(faces) + corners > max_elements:
            raise Stop('element_limit', {
                'category': 'unsupported_geometry', 'kind': 'element_limit_exceeded',
                'max_elements': max_elements, 'action': 'reduce_mesh_elements_or_subdivision',
            })
    if not vertices or not faces:
        raise Stop('missing_section', dict(_FAIL_DIAGNOSTICS['missing_section']))
    points = []
    for point in vertices:
        check()
        if type(point) not in (list, tuple) or len(point) != 3:
            raise Stop('invalid_geometry')
        points.append(tuple(real(v, 'invalid_geometry') for v in point))
    pos_ulp = max((math.ulp(item[0]) for item in table if item[0] is not None), default=0.0)
    eps = max(1e-12, 64 * max(math.ulp(v) for p in points for v in p), 64 * pos_ulp)
    if tolerance < eps:
        raise Stop('precision_unavailable', {
            'category': 'numerical_precision', 'kind': 'tolerance_below_eps',
            'tolerance': tolerance, 'eps': eps,
            'action': 'increase_tolerance_or_rescale_coordinates',
        })
    edges, used = {}, set()
    for f_idx, face in enumerate(faces):
        check()
        if (any(type(i) is not int or not 0 <= i < len(points) for i in face)
                or len(set(face)) != len(face)):
            raise Stop('invalid_geometry')
        if len(face) not in (3, 4):
            raise Stop('unsupported_faces', {
                'category': 'unsupported_geometry', 'kind': 'ngon_face',
                'face_index': f_idx, 'vertices': len(face), 'action': 'triangulate_mesh',
            })
        used.update(face)
        p = [points[i] for i in face]
        normal = cross(sub(p[1], p[0]), sub(p[2], p[0]))
        size = math.sqrt(dot(normal, normal))
        longest = max(math.dist(p[i], p[(i+1) % len(p)]) for i in range(len(p)))
        if size <= eps * longest or longest <= eps:
            raise Stop('degenerate_geometry', {
                'category': 'degenerate_or_coplanar_cut', 'kind': 'degenerate_face_or_edge',
                'face_index': f_idx, 'action': 'repair_degenerate_elements',
            })
        normal = tuple(v / size for v in normal)
        max_plane_dist = max(abs(dot(sub(q, p[0]), normal)) for q in p)
        if max_plane_dist > eps:
            raise Stop('nonplanar_face', {
                'category': 'unsupported_geometry', 'kind': 'nonplanar_face',
                'face_index': f_idx, 'max_plane_distance': max_plane_dist, 'eps': eps,
                'action': 'triangulate_mesh',
            })
        for i, a in enumerate(face):
            b = face[(i+1) % len(face)]
            turn = cross(sub(p[(i+1) % len(p)], p[i]),
                         sub(p[(i+2) % len(p)], p[(i+1) % len(p)]))
            if dot(turn, normal) <= eps * longest:
                raise Stop('degenerate_or_nonconvex_face', {
                    'category': 'unsupported_geometry', 'kind': 'nonconvex_or_collinear_face',
                    'face_index': f_idx, 'action': 'triangulate_mesh',
                })
            key = tuple(sorted((a, b)))
            edges.setdefault(key, []).append((a, b))
    bad_edges = sum(1 for v in edges.values() if len(v) != 2 or v[0] != v[1][::-1])
    if len(used) != len(points) or bad_edges:
        raise Stop('open_or_nonmanifold_geometry', {
            'category': 'unsupported_geometry', 'kind': 'open_or_nonmanifold_mesh',
            'unused_vertices': len(points) - len(used), 'nonmanifold_edges': bad_edges,
            'action': 'close_or_repair_manifold_surface',
        })
    return points, eps


def _mesh_components(num_vertices, faces, check):
    adj = [[] for _ in range(num_vertices)]
    for face in faces:
        check()
        first = face[0]
        for v in face[1:]:
            adj[first].append(v)
            adj[v].append(first)
    comp_of_vert = [-1] * num_vertices
    count = 0
    for v in range(num_vertices):
        if comp_of_vert[v] != -1 or not adj[v]:
            continue
        stack = [v]
        comp_of_vert[v] = count
        while stack:
            check()
            cur = stack.pop()
            for nxt in adj[cur]:
                if comp_of_vert[nxt] == -1:
                    comp_of_vert[nxt] = count
                    stack.append(nxt)
        count += 1
    return comp_of_vert, max(count, 1)


def _pt_seg_dist_2d(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    d2 = dx * dx + dy * dy
    if d2 <= 0.0:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / d2))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def _seg_dist_2d(p1, p2, q1, q2):
    rx, ry = p2[0] - p1[0], p2[1] - p1[1]
    sx, sy = q2[0] - q1[0], q2[1] - q1[1]
    qpx, qpy = q1[0] - p1[0], q1[1] - p1[1]
    rxs = rx * sy - ry * sx
    if abs(rxs) > 0.0:
        t = (qpx * sy - qpy * sx) / rxs
        u = (qpx * ry - qpy * rx) / rxs
        if 0.0 <= t <= 1.0 and 0.0 <= u <= 1.0:
            return 0.0
    return min(
        _pt_seg_dist_2d(p1, q1, q2),
        _pt_seg_dist_2d(p2, q1, q2),
        _pt_seg_dist_2d(q1, p1, p2),
        _pt_seg_dist_2d(q2, p1, p2),
    )


def _point_in_poly_2d(pt, poly):
    inside = False
    x, y = pt
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            x_int = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < x_int:
                inside = not inside
    return inside


def _analyze_contour_2d(contour, width, other, eps, check):
    n = len(contour)
    poly = [(p[width], p[other]) for p in contour]
    turns = []
    min_seg = math.inf
    foldover = False
    for i in range(n):
        check()
        p, q, r = poly[i], poly[(i + 1) % n], poly[(i + 2) % n]
        ax, ay = q[0] - p[0], q[1] - p[1]
        bx, by = r[0] - q[0], r[1] - q[1]
        len_a, len_b = math.hypot(ax, ay), math.hypot(bx, by)
        min_seg = min(min_seg, len_a, len_b)
        if min(len_a, len_b) <= eps:
            return {'degenerate_segment': min_seg}
        cross_z = ax * by - ay * bx
        dot_ab = ax * bx + ay * by
        if abs(cross_z) <= eps * max(len_a, len_b) and dot_ab < 0.0:
            foldover = True
        turns.append(math.atan2(cross_z, dot_ab))
    self_hits = 0
    for i in range(n):
        check()
        p1, p2 = poly[i], poly[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            q1, q2 = poly[j], poly[(j + 1) % n]
            if _seg_dist_2d(p1, p2, q1, q2) <= eps:
                self_hits += 1
    total_turn = math.fsum(turns)
    winding = round(abs(total_turn) / (2.0 * math.pi))
    simple = (not foldover and self_hits == 0 and abs(abs(total_turn) - 2.0 * math.pi) <= 1e-7)
    sign = 1.0 if total_turn >= 0.0 else -1.0
    reflex = [(-t * sign) for t in turns if (t * sign) < -1e-10]
    w_min, w_max = min(p[0] for p in poly), max(p[0] for p in poly)
    o_min, o_max = min(p[1] for p in poly), max(p[1] for p in poly)
    shape = ('self_intersecting' if not simple else ('concave' if reflex else 'convex'))
    return {
        'degenerate_segment': None,
        'poly': poly,
        'vertices': n,
        'simple': simple,
        'shape': shape,
        'winding': winding,
        'self_intersections': self_hits + (1 if foldover else 0),
        'reflex_vertices': len(reflex),
        'max_reflex_rad': round(max(reflex, default=0.0), 6),
        'width_min': w_min,
        'width_max': w_max,
        'half_width': (w_max - w_min) / 2.0,
        'other_min': o_min,
        'other_max': o_max,
    }


def section(points, faces, position, axis, width, eps, check,
            allow_concave=None, contour_mode='single', contour_index=None,
            allow_multi_component=False, comp_of_vert=None, mesh_components=1):
    low, high = min(p[axis] for p in points), max(p[axis] for p in points)
    if position < low - eps or position > high + eps:
        return {
            'reason': 'outside_bounds',
            'diagnostic': {
                'category': 'outside_bounds',
                'kind': 'station_outside_mesh_bounds',
                'axis_min': low,
                'axis_max': high,
                'eps': eps,
                'action': 'adjust_station_position_or_space',
            },
        }
    if comp_of_vert is None:
        comp_of_vert, mesh_components = _mesh_components(len(points), faces, check)
    nodes, graph, edge_tri = {}, {}, {}
    coplanar_faces = 0
    touched_verts = set()
    edge_touches = 0
    first_touch_reason = None
    for face in faces:
        check()
        distances = [points[i][axis] - position for i in face]
        on = [abs(d) <= eps for d in distances]
        for idx, is_on in zip(face, on):
            if is_on:
                touched_verts.add(idx)
        if all(on):
            coplanar_faces += 1
            if first_touch_reason is None:
                first_touch_reason = 'coplanar_intersection'
            continue
        if any(on):
            if sum(on) >= 2:
                edge_touches += 1
            if first_touch_reason is None:
                first_touch_reason = 'degenerate_intersection'
            continue
        hits = []
        for j, a in enumerate(face):
            k = (j+1) % len(face)
            b = face[k]
            if (distances[j] < 0) != (distances[k] < 0):
                key = tuple(sorted((a, b)))
                if key not in nodes:
                    # Canonical edge order gives identical floating arithmetic.
                    u, v = key
                    t = (position - points[u][axis]) / (points[v][axis] - points[u][axis])
                    nodes[key] = tuple(points[u][i] + t*(points[v][i]-points[u][i]) for i in range(3))
                    edge_tri[key] = True
                hits.append(key)
        if hits:
            if len(hits) != 2:
                return {
                    'reason': 'ambiguous_intersection',
                    'diagnostic': {
                        'category': 'self_intersection_or_invalid_traversal',
                        'kind': 'face_edge_crossing_count',
                        'face_hits': len(hits),
                        'action': 'offset_station_position_or_inspect_face_topology',
                    },
                }
            a, b = hits
            if len(face) != 3:
                edge_tri[a] = False
                edge_tri[b] = False
            graph.setdefault(a, []).append(b)
            graph.setdefault(b, []).append(a)
    if first_touch_reason is not None:
        return {
            'reason': first_touch_reason,
            'diagnostic': {
                'category': 'degenerate_or_coplanar_cut',
                'kind': ('coplanar_face' if first_touch_reason == 'coplanar_intersection'
                         else 'vertex_or_edge_on_plane'),
                'coplanar_faces': coplanar_faces,
                'vertex_touches': len(touched_verts),
                'edge_touches': edge_touches,
                'eps': eps,
                'action': 'offset_station_position',
            },
        }
    if not graph:
        return {
            'reason': 'missing_section',
            'diagnostic': {
                'category': 'multiple_disconnected_contours',
                'kind': 'gap_between_components',
                'mesh_components': mesh_components,
                'axis_min': low,
                'axis_max': high,
                'action': 'choose_station_intersecting_component',
            },
        }
    bad_deg = sum(1 for v in graph.values() if len(v) != 2 or v[0] == v[1])
    if bad_deg:
        return {
            'reason': 'ambiguous_intersection',
            'diagnostic': {
                'category': 'self_intersection_or_invalid_traversal',
                'kind': 'nonmanifold_section_graph',
                'nodes': len(graph),
                'bad_degree_nodes': bad_deg,
                'action': 'repair_self_intersecting_or_nonmanifold_mesh',
            },
        }
    unseen, raw_contours = set(graph), []
    while unseen:
        check()
        start = min(unseen)
        current, previous, contour, keys = start, None, [], []
        while current in unseen:
            check()
            unseen.remove(current)
            contour.append(nodes[current])
            keys.append(current)
            following = graph[current][0] if graph[current][0] != previous else graph[current][1]
            previous, current = current, following
        if current != start or len(contour) < 3:
            return {
                'reason': 'ambiguous_intersection',
                'diagnostic': {
                    'category': 'self_intersection_or_invalid_traversal',
                    'kind': 'open_or_short_contour_loop',
                    'contour_vertices': len(contour),
                    'action': 'repair_mesh_topology',
                },
            }
        raw_contours.append((contour, keys))

    other = 3 - axis - width
    analyzed = []
    for contour, keys in raw_contours:
        info = _analyze_contour_2d(contour, width, other, eps, check)
        if info['degenerate_segment'] is not None:
            return {
                'reason': 'degenerate_intersection',
                'diagnostic': {
                    'category': 'numerical_precision',
                    'kind': 'short_contour_segment',
                    'min_segment_length': info['degenerate_segment'],
                    'eps': eps,
                    'action': 'offset_station_position_or_repair_sliver_faces',
                },
            }
        info['triangulated_cut'] = all(edge_tri[k] for k in keys)
        info['component'] = comp_of_vert[keys[0][0]]
        analyzed.append(info)

    analyzed.sort(key=lambda c: (c['width_min'], c['width_max'], c['other_min'], c['other_max'], c['vertices']))

    if len(analyzed) == 1:
        info = analyzed[0]
        if contour_mode == 'contour_span' and contour_index != 0:
            return {
                'reason': 'multiple_contours',
                'contours': 1,
                'diagnostic': {
                    'category': 'multiple_disconnected_contours',
                    'kind': 'contour_index_out_of_range',
                    'contours': 1,
                    'contour_index': contour_index,
                    'action': 'use_contour_index_0_or_single_mode',
                },
            }
        if not info['simple']:
            return {
                'reason': 'nonconvex_or_ambiguous_section',
                'contours': 1,
                'diagnostic': {
                    'category': 'self_intersection_or_invalid_traversal',
                    'kind': 'self_intersecting_section',
                    'vertices': info['vertices'],
                    'self_intersections': info['self_intersections'],
                    'winding': info['winding'],
                    'action': 'repair_self_intersecting_mesh',
                },
            }
        is_concave = info['reflex_vertices'] > 0
        concave_ok = (allow_concave is True or (allow_concave is None and info['triangulated_cut']))
        if is_concave and not concave_ok:
            return {
                'reason': 'nonconvex_or_ambiguous_section',
                'contours': 1,
                'diagnostic': {
                    'category': 'valid_concave_section',
                    'kind': ('concave_section_disabled' if allow_concave is False
                             else 'concave_section_requires_triangulation_or_opt_in'),
                    'vertices': info['vertices'],
                    'reflex_vertices': info['reflex_vertices'],
                    'max_reflex_rad': info['max_reflex_rad'],
                    'triangulated_cut': info['triangulated_cut'],
                    'candidate_width_min': info['width_min'],
                    'candidate_width_max': info['width_max'],
                    'candidate_half_width': info['half_width'],
                    'action': 'triangulate_mesh_or_set_allow_concave_true',
                },
            }
        return dict(
            reason=None,
            contours=1,
            width_min=info['width_min'],
            width_max=info['width_max'],
            actual_half_width=info['half_width'],
            diagnostic={
                'category': 'valid_concave_section' if is_concave else 'valid_convex_section',
                'kind': 'measured_concave_section' if is_concave else 'measured_convex_section',
                'shape': info['shape'],
                'vertices': info['vertices'],
                'reflex_vertices': info['reflex_vertices'],
                'triangulated_cut': info['triangulated_cut'],
                'components_cut': 1,
            },
        )

    # Multi-contour topology checks: inter-contour crossing/touching and nesting.
    inter_cross = 0
    nested_pairs = 0
    for i in range(len(analyzed)):
        check()
        pa = analyzed[i]['poly']
        for j in range(i + 1, len(analyzed)):
            pb = analyzed[j]['poly']
            crossed = False
            for s1 in range(len(pa)):
                p1, p2 = pa[s1], pa[(s1 + 1) % len(pa)]
                for s2 in range(len(pb)):
                    q1, q2 = pb[s2], pb[(s2 + 1) % len(pb)]
                    if _seg_dist_2d(p1, p2, q1, q2) <= eps:
                        inter_cross += 1
                        crossed = True
                        break
                if crossed:
                    break
            if not crossed and analyzed[i]['simple'] and analyzed[j]['simple']:
                if _point_in_poly_2d(pa[0], pb) or _point_in_poly_2d(pb[0], pa):
                    nested_pairs += 1

    components_cut = len({c['component'] for c in analyzed})
    full_min = min(c['width_min'] for c in analyzed)
    full_max = max(c['width_max'] for c in analyzed)
    full_half = (full_max - full_min) / 2.0
    spans = [
        {
            'contour_index': idx,
            'component': c['component'],
            'shape': c['shape'],
            'width_min': c['width_min'],
            'width_max': c['width_max'],
            'half_width': c['half_width'],
        }
        for idx, c in enumerate(analyzed[:4])
    ]

    if contour_mode == 'single':
        return {
            'reason': 'multiple_contours',
            'contours': len(analyzed),
            'diagnostic': {
                'category': 'multiple_disconnected_contours',
                'kind': ('multiple_disconnected_components' if components_cut > 1
                         else 'single_component_multiple_contours'),
                'contours': len(analyzed),
                'components_cut': components_cut,
                'mesh_components': mesh_components,
                'nested_contours': nested_pairs,
                'inter_contour_intersections': inter_cross,
                'full_width_min': full_min,
                'full_width_max': full_max,
                'full_half_width': full_half,
                'contour_spans': spans,
                'action': ('set_contour_mode_and_allow_multi_component'
                           if components_cut > 1 else 'set_contour_mode_full_span_or_contour_span'),
            },
        }

    if inter_cross > 0 or any(not c['simple'] for c in analyzed):
        return {
            'reason': 'nonconvex_or_ambiguous_section',
            'contours': len(analyzed),
            'diagnostic': {
                'category': 'self_intersection_or_invalid_traversal',
                'kind': 'intersecting_or_invalid_contours',
                'contours': len(analyzed),
                'inter_contour_intersections': inter_cross,
                'self_intersections': sum(c['self_intersections'] for c in analyzed),
                'action': 'repair_intersecting_shells',
            },
        }

    if contour_mode == 'contour_span':
        if contour_index is None or not 0 <= contour_index < len(analyzed):
            return {
                'reason': 'multiple_contours',
                'contours': len(analyzed),
                'diagnostic': {
                    'category': 'multiple_disconnected_contours',
                    'kind': 'contour_index_out_of_range',
                    'contours': len(analyzed),
                    'contour_index': contour_index,
                    'contour_spans': spans,
                    'action': 'select_valid_contour_index',
                },
            }
        chosen = analyzed[contour_index]
        is_concave = chosen['reflex_vertices'] > 0
        concave_ok = (allow_concave is True or (allow_concave is None and chosen['triangulated_cut']))
        if is_concave and not concave_ok:
            return {
                'reason': 'nonconvex_or_ambiguous_section',
                'contours': len(analyzed),
                'diagnostic': {
                    'category': 'valid_concave_section',
                    'kind': ('concave_section_disabled' if allow_concave is False
                             else 'concave_section_requires_triangulation_or_opt_in'),
                    'contour_index': contour_index,
                    'vertices': chosen['vertices'],
                    'reflex_vertices': chosen['reflex_vertices'],
                    'triangulated_cut': chosen['triangulated_cut'],
                    'action': 'triangulate_mesh_or_set_allow_concave_true',
                },
            }
        return dict(
            reason=None,
            contours=len(analyzed),
            width_min=chosen['width_min'],
            width_max=chosen['width_max'],
            actual_half_width=chosen['half_width'],
            diagnostic={
                'category': 'multiple_disconnected_contours',
                'kind': 'measured_individual_contour_span',
                'contour_mode': 'contour_span',
                'contour_index': contour_index,
                'component': chosen['component'],
                'components_cut': components_cut,
                'mesh_components': mesh_components,
                'shape': chosen['shape'],
                'full_width_min': full_min,
                'full_width_max': full_max,
                'full_half_width': full_half,
                'contour_spans': spans,
            },
        )

    # contour_mode == 'full_span'
    if components_cut > 1 and not allow_multi_component:
        return {
            'reason': 'multiple_contours',
            'contours': len(analyzed),
            'diagnostic': {
                'category': 'multiple_disconnected_contours',
                'kind': 'multiple_disconnected_components',
                'contours': len(analyzed),
                'components_cut': components_cut,
                'mesh_components': mesh_components,
                'full_width_min': full_min,
                'full_width_max': full_max,
                'full_half_width': full_half,
                'contour_spans': spans,
                'action': 'set_allow_multi_component_true_or_select_contour_span',
            },
        }
    if nested_pairs > 0:
        return {
            'reason': 'nonconvex_or_ambiguous_section',
            'contours': len(analyzed),
            'diagnostic': {
                'category': 'multiple_disconnected_contours',
                'kind': 'nested_contours_ambiguous_full_span',
                'contours': len(analyzed),
                'nested_contours': nested_pairs,
                'contour_spans': spans,
                'action': 'use_contour_span_for_outer_or_inner_contour',
            },
        }
    for idx, c in enumerate(analyzed):
        is_concave = c['reflex_vertices'] > 0
        concave_ok = (allow_concave is True or (allow_concave is None and c['triangulated_cut']))
        if is_concave and not concave_ok:
            return {
                'reason': 'nonconvex_or_ambiguous_section',
                'contours': len(analyzed),
                'diagnostic': {
                    'category': 'valid_concave_section',
                    'kind': ('concave_section_disabled' if allow_concave is False
                             else 'concave_section_requires_triangulation_or_opt_in'),
                    'contour_index': idx,
                    'vertices': c['vertices'],
                    'reflex_vertices': c['reflex_vertices'],
                    'triangulated_cut': c['triangulated_cut'],
                    'action': 'triangulate_mesh_or_set_allow_concave_true',
                },
            }
    return dict(
        reason=None,
        contours=len(analyzed),
        width_min=full_min,
        width_max=full_max,
        actual_half_width=full_half,
        diagnostic={
            'category': 'multiple_disconnected_contours',
            'kind': 'measured_full_section_span',
            'contour_mode': 'full_span',
            'components_cut': components_cut,
            'mesh_components': mesh_components,
            'contour_spans': spans,
        },
    )


def scan_into(result, vertices, faces, table, max_elements, check, fresh=True):
    data = result['data']
    points, eps = prepare(vertices, faces, max_elements, data['tolerance'], table, check)
    comp_of_vert, mesh_components = _mesh_components(len(points), faces, check)
    data['precision'] = eps
    axis, width = 'XYZ'.index(data['axis']), 'XYZ'.index(data['width_axis'])
    for row, item in zip(data['stations'], table):
        check()
        position, target = item[0], item[1]
        cfg = item[2] if len(item) > 2 and item[2] is not None else _DEFAULT_CFG
        observation = section(
            points, faces, position, axis, width, eps, check,
            cfg['allow_concave'], cfg['contour_mode'], cfg['contour_index'],
            cfg['allow_multi_component'], comp_of_vert, mesh_components,
        )
        check()  # a deadline during a station must not publish a verdict
        row.update(observation)
        result['summary']['stations_scanned'] += 1
        if row['actual_half_width'] is not None:
            result['summary']['stations_measured'] += 1
            deviation = row['actual_half_width'] - target
            row['deviation'] = deviation
            if 'target_width' in cfg:
                row['target_width'] = cfg['target_width']
                row['actual_width'] = row['actual_half_width'] * 2.0
                row['width_deviation'] = row['actual_width'] - cfg['target_width']
            if fresh:
                row['verdict'] = 'within_tolerance' if abs(deviation) <= data['tolerance'] else 'out_of_tolerance'
            else:
                row.update(reason='evaluation_freshness_unknown')
    complete = fresh and all(r['reason'] is None for r in data['stations'])
    result['summary'].update(scan_complete=True, observation_complete=complete,
                             status=('within_tolerance' if all(r['verdict'] == 'within_tolerance' for r in data['stations'])
                                     else 'out_of_tolerance') if complete else 'partial')
    result['truncated']['complete'] = complete


def scan_lines(vertices, faces, stations, *, axis, width_axis, space,
               tolerance=1e-6, budget_s=2.0, max_elements=MAX_ELEMENTS,
               allow_concave=None, contour_mode='single', contour_index=None,
               allow_multi_component=False):
    """Supplied geometry is already in the declared LOCAL/WORLD frame; JSON out."""
    result = envelope([], None, None, None, None)
    started = time.monotonic()
    try:
        table = options(stations, axis, width_axis, space, tolerance, budget_s, max_elements,
                        allow_concave=allow_concave, contour_mode=contour_mode,
                        contour_index=contour_index, allow_multi_component=allow_multi_component)
        result = envelope(table, axis, width_axis, space, float(tolerance))
        check = checker(started, budget_s)
        check()
        scan_into(result, vertices, faces, table, max_elements, check)
    except Stop as exc:
        fail(result, exc.args[0], exc.args[1] if len(exc.args) > 1 else None)
    except Exception:
        fail(result, 'backend_error')
    return pack(result)


_REF_SECTION_KEYS = frozenset({
    'axis', 'width_axis', 'position', 'position_bu', 'position_m', 'position_normalized',
    'station_target', 'target', 'interpolate', 'target_metric',
    'allow_concave', 'contour_mode', 'contour_index', 'allow_multi_component',
})

_INTERP_KEYS = frozenset({
    'from_target', 'to_target',
    'from_station_target', 'to_station_target',
    'from_position_normalized', 'to_position_normalized',
    'from_position_m', 'to_position_m',
    'from_position_bu', 'to_position_bu',
})


def _check_reference_spec(spec):
    if type(spec) is not dict or spec.get('schema') != 'aiball3d.reference_spec' or spec.get('version') != 1:
        raise Stop('invalid_input')
    for req in ('reference', 'coordinates', 'physical_scale', 'tolerance',
                'views', 'measurements', 'observations', 'conflicts', 'issues'):
        if req not in spec:
            raise Stop('invalid_input')
    if (type(spec['reference']) is not dict or type(spec['reference'].get('id')) is not str
            or type(spec['physical_scale']) is not dict
            or type(spec['tolerance']) is not dict
            or type(spec['views']) is not list
            or type(spec['measurements']) is not dict
            or type(spec['observations']) is not list
            or type(spec['conflicts']) is not list
            or type(spec['issues']) is not list):
        raise Stop('invalid_input')
    try:
        from .reference_measurement import build_spec
    except ImportError:
        build_spec = None
    if build_spec is not None:
        try:
            obs_in = [{k: v for k, v in o.items() if k != 'normalized_value'} for o in spec['observations']]
            choices = {
                t: {'observation': rec['selected_observation'], 'rationale': rec['rationale']}
                for t, rec in spec['measurements'].items()
                if type(rec) is dict and rec.get('selected_observation') is not None
            }
            src = dict(
                schema='aiball3d.reference_observations', version=1,
                object_class=spec.get('object_class'), reference=spec['reference'],
                views=spec['views'], owner_length_m=spec['physical_scale'].get('owner_length_m'),
                tolerance=spec['tolerance'], observations=obs_in, choices=choices,
                issues=spec['issues'], plausibility_profiles=spec.get('plausibility_profiles', []),
            )
            if 'target_semantics' in spec:
                src['target_semantics'] = spec['target_semantics']
            if 'hidden_topology' in spec:
                src['hidden_topology'] = spec['hidden_topology']
            if json.dumps(build_spec(src), sort_keys=True) != json.dumps(spec, sort_keys=True):
                raise Stop('invalid_input')
        except Stop:
            raise
        except Exception:
            raise Stop('invalid_input') from None


def _spec_target_state(spec, raw_target, alias_map, views_by_id, obs_by_id,
                       conflicts, issues, unresolved_obs, unresolved_topo,
                       min_confidence, allow_inferred):
    if type(raw_target) is not str or not raw_target:
        raise Stop('invalid_input')
    target = alias_map.get(raw_target, raw_target)
    measurements = spec['measurements']
    if target not in measurements:
        return {
            'ok': False, 'target': target, 'raw_target': raw_target,
            'reason': 'reference_missing', 'value': None, 'status': 'unresolved',
            'confidence': None, 'provisional': False, 'source_view': None,
            'view_kind': None, 'view_length_source': None, 'selected_observation': None,
            'observations': [], 'uncertainty': ['missing_target'],
        }
    rec = measurements[target]
    sel_id = rec.get('selected_observation')
    sel_obs = obs_by_id.get(sel_id) if sel_id is not None else None
    view_id = sel_obs.get('view') if sel_obs is not None else None
    view_obj = views_by_id.get(view_id) if view_id is not None else None
    view_len = view_obj.get('length_source') if view_obj is not None else None
    conf = sel_obs.get('confidence') if sel_obs is not None else None
    status = rec.get('status', 'unresolved')
    provisional = bool(rec.get('provisional', False))
    val = rec.get('value')
    uncert = []
    reason = None
    if target in conflicts or provisional:
        uncert.append('conflicting_or_provisional')
        reason = reason or 'reference_conflicting_or_provisional'
    if target in issues or target in unresolved_topo:
        uncert.append('issue_or_hidden_topology')
        reason = reason or 'reference_ambiguous_or_issue'
    if (val is None or status == 'unresolved' or target in unresolved_obs
            or (view_id is not None and (view_obj is None or view_len is None))):
        uncert.append('uncalibrated_or_unresolved')
        reason = reason or 'reference_uncalibrated_or_unresolved'
    if status == 'inferred':
        uncert.append('inferred')
        if not allow_inferred:
            reason = reason or 'reference_inferred_not_allowed'
    if conf is None or real(conf) < min_confidence or not (sel_obs and sel_obs.get('evidence')):
        uncert.append('low_confidence')
        reason = reason or 'reference_low_confidence'
    return {
        'ok': reason is None,
        'target': target,
        'raw_target': raw_target,
        'reason': reason,
        'value': real(val) if val is not None else None,
        'status': status,
        'confidence': real(conf) if conf is not None else None,
        'provisional': provisional,
        'source_view': view_id,
        'view_kind': view_obj.get('kind') if view_obj is not None else None,
        'view_orientation': view_obj.get('orientation') if view_obj is not None else None,
        'view_length_source': view_len,
        'selected_observation': sel_id,
        'observations': list(rec.get('observations', ())),
        'uncertainty': uncert,
    }


def _prepare_reference_requests(
    spec, sections, axis, width_axis, space, origin_world_bu, scene_scale_length,
    normalized_units_per_bu, expected_object_names, object_name, tolerance,
    min_confidence, allow_inferred, allow_concave, contour_mode, contour_index,
    allow_multi_component,
):
    _check_reference_spec(spec)
    if (type(axis) is not str or axis not in ('X', 'Y', 'Z')
            or type(width_axis) is not str or width_axis not in ('X', 'Y', 'Z')
            or axis == width_axis or type(space) is not str or space not in ('LOCAL', 'WORLD')
            or type(origin_world_bu) not in (list, tuple) or len(origin_world_bu) != 3
            or type(allow_inferred) is not bool
            or not 0.0 <= real(min_confidence) <= 1.0
            or type(sections) not in (list, tuple) or not 1 <= len(sections) <= MAX_STATIONS):
        raise Stop('invalid_input')
    origin = tuple(real(v) for v in origin_world_bu)
    scale_len = real(scene_scale_length)
    if scale_len <= 0.0:
        raise Stop('invalid_input')
    norm_per_bu_explicit = None
    if normalized_units_per_bu is not None:
        norm_per_bu_explicit = real(normalized_units_per_bu)
        if norm_per_bu_explicit <= 0.0:
            raise Stop('invalid_input')
    if expected_object_names is not None:
        if (type(expected_object_names) not in (list, tuple) or not expected_object_names
                or any(type(n) is not str or not n for n in expected_object_names)
                or len(set(expected_object_names)) != len(expected_object_names)):
            raise Stop('invalid_input')
    base_cfg = _section_cfg(allow_concave, contour_mode, contour_index, allow_multi_component)

    tol_spec = spec['tolerance']
    if tolerance is None:
        abs_norm_tol = real(tol_spec['absolute_normalized'])
        rel_tol = real(tol_spec['relative'])
        scalar_half_bu_tol = None
    elif type(tolerance) is dict:
        if set(tolerance.keys()) != {'absolute_normalized', 'relative'}:
            raise Stop('invalid_input')
        abs_norm_tol = real(tolerance['absolute_normalized'])
        rel_tol = real(tolerance['relative'])
        scalar_half_bu_tol = None
    else:
        scalar_half_bu_tol = real(tolerance)
        if scalar_half_bu_tol <= 0.0:
            raise Stop('invalid_input')
        abs_norm_tol = None
        rel_tol = None
    if abs_norm_tol is not None and (abs_norm_tol < 0.0 or rel_tol < 0.0 or rel_tol >= 1.0):
        raise Stop('invalid_input')

    physical = spec['physical_scale'].get('metres_per_normalized_unit')
    physical_m_per_norm = real(physical) if physical is not None else None
    if norm_per_bu_explicit is not None:
        norm_per_bu = norm_per_bu_explicit
        bu_per_norm = 1.0 / norm_per_bu_explicit
        m_per_norm = physical_m_per_norm if physical_m_per_norm is not None else scale_len / norm_per_bu_explicit
    elif physical_m_per_norm is not None and physical_m_per_norm > 0.0:
        m_per_norm = physical_m_per_norm
        bu_per_norm = physical_m_per_norm / scale_len
        norm_per_bu = scale_len / physical_m_per_norm
    else:
        norm_per_bu = None
        bu_per_norm = None
        m_per_norm = None

    scope_ok = True
    if norm_per_bu_explicit is not None or expected_object_names is not None:
        scope_ok = (expected_object_names is not None and object_name is not None
                    and set(expected_object_names) == {object_name})

    semantics = spec.get('target_semantics', {})
    alias_map = {
        alias: canonical
        for canonical, sem in semantics.items()
        for alias in sem.get('aliases', ())
    }
    views_by_id = {v['id']: v for v in spec['views'] if type(v) is dict and 'id' in v}
    obs_by_id = {o['id']: o for o in spec['observations'] if type(o) is dict and 'id' in o}
    conflicts = {c['target'] for c in spec['conflicts'] if type(c) is dict and 'target' in c}
    issues = {
        alias_map.get(t, t)
        for issue in spec['issues'] if type(issue) is dict
        for t in issue.get('targets', ())
    }
    unresolved_obs = {
        alias_map.get(o['target'], o['target'])
        for o in spec['observations'] if type(o) is dict and o.get('normalized_value') is None
    }
    unresolved_topo = {
        alias_map.get(t, t)
        for ht in spec.get('hidden_topology', ()) if type(ht) is dict
        if ht.get('selected_option') is None or ht.get('status') in ('ambiguous', 'unsupported')
        for t in ht.get('targets', ())
    }

    def to_pos(sec_axis, *, pos_bu=None, pos_m=None, pos_norm=None):
        a_idx = 'XYZ'.index(sec_axis)
        sign = -1.0 if (sec_axis == 'Y' and space == 'WORLD') else 1.0
        orig = origin[a_idx] if space == 'WORLD' else 0.0
        if pos_bu is not None:
            can_bu = sign * (pos_bu - orig)
            p_m = can_bu * scale_len
            p_norm = can_bu * norm_per_bu if norm_per_bu is not None else None
            return pos_bu, p_m, p_norm
        if pos_m is not None:
            can_bu = pos_m / scale_len
            p_bu = orig + sign * can_bu
            p_norm = pos_m / m_per_norm if m_per_norm is not None else None
            return p_bu, pos_m, p_norm
        if pos_norm is not None:
            if bu_per_norm is None:
                return None, None, pos_norm
            can_bu = pos_norm * bu_per_norm
            p_bu = orig + sign * can_bu
            p_m = pos_norm * m_per_norm if m_per_norm is not None else can_bu * scale_len
            return p_bu, p_m, pos_norm
        return None, None, None

    requests = []
    for idx, row in enumerate(sections):
        if type(row) is not dict or not set(row.keys()) <= _REF_SECTION_KEYS:
            raise Stop('invalid_input')
        sec_axis = row.get('axis', axis)
        sec_width_axis = row.get('width_axis', width_axis)
        if (type(sec_axis) is not str or sec_axis not in ('X', 'Y', 'Z')
                or type(sec_width_axis) is not str or sec_width_axis not in ('X', 'Y', 'Z')
                or sec_axis == sec_width_axis):
            raise Stop('invalid_input')
        pos_keys = [k for k in ('position', 'position_bu', 'position_m', 'position_normalized', 'station_target') if k in row]
        if len(pos_keys) != 1 or ('target' in row) == ('interpolate' in row):
            raise Stop('invalid_input')
        metric = row.get('target_metric', 'width')
        if metric not in ('width', 'half_width'):
            raise Stop('invalid_input')
        row_mode = row.get('contour_mode', base_cfg['contour_mode'])
        row_cidx = row.get('contour_index', base_cfg['contour_index'] if row_mode == 'contour_span' else None)
        cfg = _section_cfg(
            row.get('allow_concave', base_cfg['allow_concave']),
            row_mode,
            row_cidx,
            row.get('allow_multi_component', base_cfg['allow_multi_component']),
        )

        ref_reason = None
        station_state = None
        pk = pos_keys[0]
        if pk in ('position', 'position_bu'):
            pos_bu, pos_m, pos_norm = to_pos(sec_axis, pos_bu=real(row[pk]))
        elif pk == 'position_m':
            pos_bu, pos_m, pos_norm = to_pos(sec_axis, pos_m=real(row['position_m']))
        elif pk == 'position_normalized':
            pos_bu, pos_m, pos_norm = to_pos(sec_axis, pos_norm=real(row['position_normalized']))
            if pos_bu is None:
                ref_reason = 'reference_scale_unavailable'
        else:
            st_target = row['station_target']
            station_state = _spec_target_state(
                spec, st_target, alias_map, views_by_id, obs_by_id,
                conflicts, issues, unresolved_obs, unresolved_topo,
                min_confidence, allow_inferred,
            )
            if not station_state['target'].startswith('landmarks.') or station_state['target'].rsplit('.', 1)[-1] != sec_axis.lower():
                raise Stop('invalid_input')
            if not station_state['ok']:
                ref_reason = station_state['reason']
            if station_state['value'] is not None:
                pos_bu, pos_m, pos_norm = to_pos(sec_axis, pos_norm=station_state['value'])
                if pos_bu is None and ref_reason is None:
                    ref_reason = 'reference_scale_unavailable'
            else:
                pos_bu, pos_m, pos_norm = None, None, None

        if 'target' in row:
            t_state = _spec_target_state(
                spec, row['target'], alias_map, views_by_id, obs_by_id,
                conflicts, issues, unresolved_obs, unresolved_topo,
                min_confidence, allow_inferred,
            )
            if not t_state['ok'] and ref_reason is None:
                ref_reason = t_state['reason']
            val_norm = abs(t_state['value']) if t_state['value'] is not None else None
            exp_width_norm = (val_norm * 2.0 if metric == 'half_width' else val_norm) if val_norm is not None else None
            target_label = t_state['target']
            ref_status = t_state['status']
            confidence = t_state['confidence']
            provisional = t_state['provisional']
            source_view = t_state['source_view']
            view_kind = t_state['view_kind']
            view_len = t_state['view_length_source']
            sel_obs = t_state['selected_observation']
            all_obs = t_state['observations']
            uncert = list(t_state['uncertainty'])
            if station_state is not None:
                for u in station_state['uncertainty']:
                    if u not in uncert:
                        uncert.append(u)
            qualification = ('observed_calibrated' if ref_reason is None and ref_status == 'observed'
                             else ('inferred_calibrated' if ref_reason is None else 'unverified'))
        else:
            interp = row['interpolate']
            if type(interp) is not dict or not set(interp.keys()) <= _INTERP_KEYS:
                raise Stop('invalid_input')
            if 'from_target' not in interp or 'to_target' not in interp:
                raise Stop('invalid_input')
            fa = _spec_target_state(
                spec, interp['from_target'], alias_map, views_by_id, obs_by_id,
                conflicts, issues, unresolved_obs, unresolved_topo,
                min_confidence, allow_inferred,
            )
            fb = _spec_target_state(
                spec, interp['to_target'], alias_map, views_by_id, obs_by_id,
                conflicts, issues, unresolved_obs, unresolved_topo,
                min_confidence, allow_inferred,
            )
            bound_modes = [
                ('from_station_target', 'to_station_target'),
                ('from_position_normalized', 'to_position_normalized'),
                ('from_position_m', 'to_position_m'),
                ('from_position_bu', 'to_position_bu'),
            ]
            chosen_bounds = [pair for pair in bound_modes if pair[0] in interp or pair[1] in interp]
            if len(chosen_bounds) != 1 or chosen_bounds[0][0] not in interp or chosen_bounds[0][1] not in interp:
                raise Stop('invalid_input')
            b_from, b_to = chosen_bounds[0]
            sa_state = sb_state = None
            if b_from == 'from_station_target':
                sa_state = _spec_target_state(
                    spec, interp['from_station_target'], alias_map, views_by_id, obs_by_id,
                    conflicts, issues, unresolved_obs, unresolved_topo,
                    min_confidence, allow_inferred,
                )
                sb_state = _spec_target_state(
                    spec, interp['to_station_target'], alias_map, views_by_id, obs_by_id,
                    conflicts, issues, unresolved_obs, unresolved_topo,
                    min_confidence, allow_inferred,
                )
                xa = sa_state['value']
                xb = sb_state['value']
                x_cur = pos_norm
            elif b_from == 'from_position_normalized':
                xa, xb, x_cur = real(interp[b_from]), real(interp[b_to]), pos_norm
            elif b_from == 'from_position_m':
                xa, xb, x_cur = real(interp[b_from]), real(interp[b_to]), pos_m
            else:
                xa, xb, x_cur = real(interp[b_from]), real(interp[b_to]), pos_bu

            for st in (fa, fb, sa_state, sb_state):
                if st is not None and not st['ok'] and ref_reason is None:
                    ref_reason = st['reason']
            if not allow_inferred and ref_reason is None:
                ref_reason = 'reference_inferred_not_allowed'
            exp_width_norm = None
            if xa is not None and xb is not None and x_cur is not None and fa['value'] is not None and fb['value'] is not None:
                if abs(xb - xa) <= 1e-12:
                    raise Stop('invalid_input')
                t_fac = (x_cur - xa) / (xb - xa)
                if not -1e-6 <= t_fac <= 1.0 + 1e-6:
                    if ref_reason is None:
                        ref_reason = 'reference_uncalibrated_or_unresolved'
                else:
                    va = abs(fa['value']) * (2.0 if metric == 'half_width' else 1.0)
                    vb = abs(fb['value']) * (2.0 if metric == 'half_width' else 1.0)
                    exp_width_norm = va + t_fac * (vb - va)
            target_label = f"{fa['target']}..{fb['target']}"
            ref_status = 'inferred'
            confs = [s['confidence'] for s in (fa, fb, sa_state, sb_state) if s is not None and s['confidence'] is not None]
            confidence = min(confs) if confs else None
            provisional = any(s['provisional'] for s in (fa, fb, sa_state, sb_state) if s is not None)
            views = list(dict.fromkeys(s['source_view'] for s in (fa, fb) if s['source_view'] is not None))
            source_view = views[0] if len(views) == 1 else (views or None)
            v_kinds = list(dict.fromkeys(s['view_kind'] for s in (fa, fb) if s['view_kind'] is not None))
            view_kind = v_kinds[0] if len(v_kinds) == 1 else (v_kinds or None)
            v_lens = list(dict.fromkeys(s['view_length_source'] for s in (fa, fb) if s['view_length_source'] is not None))
            view_len = v_lens[0] if len(v_lens) == 1 else (v_lens or None)
            sel_obs = [s['selected_observation'] for s in (fa, fb) if s['selected_observation'] is not None]
            all_obs = list(dict.fromkeys(o for s in (fa, fb) for o in s['observations']))
            uncert = ['interpolated']
            for s in (fa, fb, sa_state, sb_state):
                if s is not None:
                    for u in s['uncertainty']:
                        if u not in uncert:
                            uncert.append(u)
            qualification = 'interpolated_calibrated' if ref_reason is None else 'unverified'

        if not scope_ok and ref_reason is None:
            ref_reason = 'reference_scope_mismatch'
        if bu_per_norm is None and ref_reason is None:
            ref_reason = 'reference_scale_unavailable'

        exp_width_bu = exp_width_norm * bu_per_norm if (exp_width_norm is not None and bu_per_norm is not None) else None
        exp_half_bu = exp_width_bu / 2.0 if exp_width_bu is not None else None
        exp_width_m = exp_width_norm * m_per_norm if (exp_width_norm is not None and m_per_norm is not None) else None
        exp_half_m = exp_width_m / 2.0 if exp_width_m is not None else None
        exp_half_norm = exp_width_norm / 2.0 if exp_width_norm is not None else None

        requests.append({
            'index': idx,
            'axis': sec_axis,
            'width_axis': sec_width_axis,
            'position_bu': pos_bu,
            'position_m': pos_m,
            'position_normalized': pos_norm,
            'target': target_label,
            'target_metric': metric,
            'expected_width_bu': exp_width_bu,
            'expected_half_width_bu': exp_half_bu,
            'expected_width_m': exp_width_m,
            'expected_half_width_m': exp_half_m,
            'expected_width_normalized': exp_width_norm,
            'expected_half_width_normalized': exp_half_norm,
            'source_view': source_view,
            'view_kind': view_kind,
            'view_length_source': view_len,
            'selected_observation': sel_obs,
            'observations': all_obs,
            'reference_status': ref_status,
            'qualification': qualification,
            'confidence': confidence,
            'provisional': provisional,
            'uncertainty': uncert,
            'ref_reason': ref_reason,
            'cfg': cfg,
        })

    meta = {
        'reference_id': spec['reference']['id'],
        'coordinate_frame': {'X': '+X', 'Y': '-Y', 'Z': '+Z'},
        'origin_world_bu': list(origin),
        'scene_scale_length_m_per_bu': scale_len,
        'owner_length_m': (spec['physical_scale']['owner_length_m'].get('value')
                           if type(spec['physical_scale'].get('owner_length_m')) is dict else None),
        'metres_per_normalized_unit': m_per_norm,
        'normalized_units_per_bu': norm_per_bu,
        'bu_per_normalized_unit': bu_per_norm,
        'expected_object_names': list(expected_object_names) if expected_object_names is not None else None,
        'tolerance': ({'half_width_bu': scalar_half_bu_tol, 'width_bu': scalar_half_bu_tol * 2.0}
                      if scalar_half_bu_tol is not None
                      else {'absolute_normalized': abs_norm_tol, 'relative': rel_tol}),
        'abs_norm_tol': abs_norm_tol,
        'rel_tol': rel_tol,
        'scalar_half_bu_tol': scalar_half_bu_tol,
    }
    return requests, meta


def reference_envelope(requests, meta, axis, width_axis, space, geometry='supplied'):
    tol_summary = (meta['scalar_half_bu_tol'] if meta['scalar_half_bu_tol'] is not None
                   else {'absolute_normalized': meta['abs_norm_tol'], 'relative': meta['rel_tol']})
    stations = []
    for req in requests:
        row = dict(
            index=req['index'],
            position=req['position_bu'],
            position_m=req['position_m'],
            target=req['target'],
            source_view=req['source_view'],
            view_length_source=req['view_length_source'],
            selected_observation=req['selected_observation'],
            reference_status=req['reference_status'],
            confidence=req['confidence'],
            uncertainty=req['uncertainty'],
            expected_width=req['expected_width_bu'],
            target_half_width=req['expected_half_width_bu'],
            actual_width=None,
            actual_half_width=None,
            width_min=None,
            width_max=None,
            deviation=None,
            abs_deviation_width=None,
            pct_deviation=None,
            tolerance_width=None,
            status='UNKNOWN',
            verdict='unknown',
            reason='not_scanned',
        )
        if req['axis'] != axis:
            row['axis'] = req['axis']
        if req['width_axis'] != width_axis:
            row['width_axis'] = req['width_axis']
        if req['provisional']:
            row['provisional'] = True
        stations.append(row)
    return dict(
        schema='blenderbot.result/0',
        tool='lines_scan_reference',
        ok=True,
        blender_version=None,
        library_version='0.2.0',
        elapsed_s=None,
        summary=dict(status='partial', scan_complete=False, observation_complete=False,
                     stations_scanned=0, stations_measured=0, whole_shape_certified=False),
        data=dict(
            axis=axis,
            width_axis=width_axis,
            space=space,
            units='blender_units',
            method='reference_calibrated_section_comparison',
            tolerance=tol_summary,
            precision=None,
            geometry=geometry,
            fresh=(geometry != 'evaluated_cached'),
            reference=dict(
                reference_id=meta['reference_id'],
                coordinate_frame=meta['coordinate_frame'],
                origin_world_bu=meta['origin_world_bu'],
                scene_scale_length_m_per_bu=meta['scene_scale_length_m_per_bu'],
                owner_length_m=meta['owner_length_m'],
                metres_per_normalized_unit=meta['metres_per_normalized_unit'],
                normalized_units_per_bu=meta['normalized_units_per_bu'],
            ),
            stations=stations,
        ),
        truncated=dict(shown=0, total=len(requests), complete=False, reasons=[],
                       narrow_by='Use fewer stations or a smaller closed triangle/quad mesh.'),
        error=None,
    )


def scan_reference_into(result, vertices, faces, requests, meta, max_elements, check, fresh=True):
    data = result['data']
    data['fresh'] = fresh
    bu_per_norm = meta['bu_per_normalized_unit']
    norm_per_bu = meta['normalized_units_per_bu']

    # Determine minimum positive tolerance in BU for prepare() precision guard.
    min_tol_bu = meta['scalar_half_bu_tol']
    if min_tol_bu is None:
        if bu_per_norm is not None and meta['abs_norm_tol'] > 0:
            min_tol_bu = (meta['abs_norm_tol'] * bu_per_norm) / 2.0
        else:
            min_tol_bu = 1e-6
    table_for_eps = [(req['position_bu'] if req['position_bu'] is not None else 0.0, 0.0) for req in requests]
    points, eps = prepare(vertices, faces, max_elements, min_tol_bu, table_for_eps, check)
    comp_of_vert, mesh_components = _mesh_components(len(points), faces, check)
    data['precision'] = eps

    for row, req in zip(data['stations'], requests):
        check()
        result['summary']['stations_scanned'] += 1
        pos_bu = req['position_bu']
        if pos_bu is None:
            row['reason'] = req['ref_reason'] or 'reference_uncalibrated_or_unresolved'
            row['diagnostic'] = {
                'category': 'reference_uncertainty',
                'kind': row['reason'],
                'target': req['target'],
                'uncertainty': req['uncertainty'],
                'action': 'supply_calibrated_station_position',
            }
            continue
        sec_axis = 'XYZ'.index(req['axis'])
        sec_width = 'XYZ'.index(req['width_axis'])
        cfg = req['cfg']
        observation = section(
            points, faces, pos_bu, sec_axis, sec_width, eps, check,
            cfg['allow_concave'], cfg['contour_mode'], cfg['contour_index'],
            cfg['allow_multi_component'], comp_of_vert, mesh_components,
        )
        check()
        if observation.get('reason') is None and 'diagnostic' in observation:
            d = observation['diagnostic']
            observation = dict(observation, diagnostic={
                k: d[k] for k in ('category', 'kind', 'shape', 'reflex_vertices', 'triangulated_cut',
                                  'contour_mode', 'contour_index', 'components_cut')
                if k in d
            })
        row.update(observation)
        if row['actual_half_width'] is None:
            continue
        result['summary']['stations_measured'] += 1
        act_half_bu = row['actual_half_width']
        act_width_bu = act_half_bu * 2.0
        act_width_norm = act_width_bu * norm_per_bu if norm_per_bu is not None else None
        row['actual_width'] = act_width_bu

        if req['ref_reason'] is not None or req['expected_half_width_bu'] is None:
            row['reason'] = req['ref_reason'] or 'reference_uncalibrated_or_unresolved'
            row['verdict'] = 'unknown'
            row['status'] = 'UNKNOWN'
            continue

        exp_half_bu = req['expected_half_width_bu']
        exp_width_bu = req['expected_width_bu']
        exp_width_norm = req['expected_width_normalized']
        dev_half_bu = act_half_bu - exp_half_bu
        dev_width_bu = act_width_bu - exp_width_bu
        abs_dev_width_bu = abs(dev_width_bu)
        pct_dev = (abs_dev_width_bu / abs(exp_width_bu) * 100.0) if exp_width_bu != 0.0 else None

        if meta['scalar_half_bu_tol'] is not None:
            tol_half_bu = meta['scalar_half_bu_tol']
            tol_width_bu = tol_half_bu * 2.0
        else:
            thresh_norm = max(
                meta['abs_norm_tol'],
                meta['rel_tol'] * max(abs(act_width_norm or 0.0), abs(exp_width_norm or 0.0)),
            )
            tol_width_bu = thresh_norm * bu_per_norm
            tol_half_bu = tol_width_bu / 2.0

        if tol_half_bu < eps:
            raise Stop('precision_unavailable', {
                'category': 'numerical_precision', 'kind': 'tolerance_below_eps',
                'tolerance': tol_half_bu, 'eps': eps,
                'action': 'increase_tolerance_or_rescale_coordinates',
            })

        row['deviation'] = dev_half_bu
        row['abs_deviation_width'] = abs_dev_width_bu
        row['pct_deviation'] = pct_dev
        row['tolerance_width'] = tol_width_bu

        if not fresh:
            row['reason'] = 'evaluation_freshness_unknown'
            row['verdict'] = 'unknown'
            row['status'] = 'UNKNOWN'
        elif abs(dev_half_bu) <= tol_half_bu:
            row['reason'] = None
            row['verdict'] = 'within_tolerance'
            row['status'] = 'PASS'
        else:
            row['reason'] = None
            row['verdict'] = 'out_of_tolerance'
            row['status'] = 'FAIL'

    complete = fresh and all(r['reason'] is None and r['status'] in ('PASS', 'FAIL') for r in data['stations'])
    result['summary'].update(
        scan_complete=True,
        observation_complete=complete,
        status=(('within_tolerance' if all(r['verdict'] == 'within_tolerance' for r in data['stations'])
                 else 'out_of_tolerance') if complete else 'partial'),
    )
    result['truncated']['complete'] = complete


def scan_reference_lines(
    vertices, faces, spec, sections, *, axis='X', width_axis='Y', space='WORLD',
    origin_world_bu=(0.0, 0.0, 0.0), scene_scale_length=1.0, normalized_units_per_bu=None,
    expected_object_names=None, object_name=None, tolerance=None, min_confidence=0.5,
    allow_inferred=True, allow_concave=None, contour_mode='single', contour_index=None,
    allow_multi_component=False, fresh=True, geometry='supplied', budget_s=2.0,
    max_elements=MAX_ELEMENTS,
):
    """Compare mesh cross-sections against an independently calibrated S2 reference spec."""
    result = envelope([], None, None, None, None)
    result['tool'] = 'lines_scan_reference'
    started = time.monotonic()
    try:
        if (type(max_elements) is not int or not 0 <= max_elements <= MAX_ELEMENTS
                or not 0 <= real(budget_s) <= 2 or type(fresh) is not bool):
            raise Stop('invalid_input')
        requests, meta = _prepare_reference_requests(
            spec, sections, axis, width_axis, space, origin_world_bu, scene_scale_length,
            normalized_units_per_bu, expected_object_names, object_name, tolerance,
            min_confidence, allow_inferred, allow_concave, contour_mode, contour_index,
            allow_multi_component,
        )
        result = reference_envelope(requests, meta, axis, width_axis, space, geometry=geometry)
        check = checker(started, budget_s)
        check()
        scan_reference_into(result, vertices, faces, requests, meta, max_elements, check, fresh=fresh)
    except Stop as exc:
        fail(result, exc.args[0], exc.args[1] if len(exc.args) > 1 else None)
    except Exception:
        fail(result, 'backend_error')
    return pack(result)

