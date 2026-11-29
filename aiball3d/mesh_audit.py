# SPDX-License-Identifier: GPL-3.0-or-later
"""T2: bounded Blender 5.2 LTS / 5.3 mesh assessment with opt-in graph refresh on the main thread.

Evaluated reads default to the cached graph with unknown freshness. Explicit
refresh=True evaluates pending updates and may invoke Blender handlers.

Lengths/areas/volumes use world Blender units (not unit_settings conversion).
Symmetry uses the object's local axis=0 plane, including evaluated geometry.
Duplicate candidates use world distance; counts are vertices with a neighbour,
not duplicate pairs. Slivers have area / longest_edge_squared < 1e-5;
quad warp is fourth-point distance from the first triangle plane > tolerance.
Volumes use polygon triangle fans and describe solid volume only on closed,
consistently wound components. Pair checks detect non-coplanar surface crossings by
casting polygon edges against other objects' BVHs in both directions. Touching
can count; coplanar overlaps, containment and self-intersections are unknown.

Budgets are cooperative, including Blender conversion/KDTree/BVH calls which
cannot be preempted. Geometry caps are global, including vertices/edges/loops;
no operators, scene edits, original mesh validation, files or network are used.
"""

from contextlib import ExitStack
from itertools import islice
import json
import math
import threading
import time

from ._compat import is_supported_blender

MAX_BYTES = 3072
MAX_VERTICES = 400_000
MAX_EDGES = 600_000
MAX_LOOPS = 800_000
MAX_SCAN_OBJECTS = 100_000
CHECKS = ('counts', 'components', 'topology', 'orientation', 'degeneracy',
          'duplicates', 'transforms', 'dimensions', 'symmetry', 'interpenetration')
LIMITATIONS = ['no_self_intersection_or_containment', 'coplanar_overlap_unknown',
               'instances_not_expanded', 'cooperative_budget']
HINTS = {
    'loose_vertices': 'Inspect or remove unused vertices.',
    'wire_edges': 'Inspect edges without faces.',
    'loose_edges': 'Inspect isolated wire segments.',
    'multiple_components': 'Inspect disconnected parts; separate if intentional.',
    'boundary_edges': 'Keep intentional openings or fill unwanted holes.',
    'non_manifold_edges': 'Inspect edges shared by more than two faces.',
    'non_manifold_vertices': 'Inspect vertices joining separate surface fans.',
    'inconsistent_winding': 'Orient adjacent faces consistently.',
    'negative_volume': 'Inspect closed components for inward normals.',
    'zero_area_faces': 'Remove or rebuild collapsed faces.',
    'zero_length_edges': 'Merge coincident endpoints if appropriate.',
    'slivers': 'Improve narrow face proportions.',
    'nonplanar_quads': 'Flatten or triangulate warped quads.',
    'duplicate_vertices': 'Inspect nearby vertices before merging by distance.',
    'unapplied_scale': 'Apply scale when appropriate for the asset.',
    'nonuniform_scale': 'Check modifier and export behavior.',
    'negative_scale': 'Check reflected transforms and exported normals.',
    'unapplied_rotation': 'Check intended local axes before applying rotation.',
    'origin_outside': 'Place the origin appropriately for the asset.',
    'dimension_mismatch': 'Compare world bounds with intended dimensions.',
    'asymmetry': 'Inspect unmatched vertices about local axis=0.',
    'surface_intersection': 'Inspect crossing or touching object surfaces.',
}


class _Stop(Exception):
    pass


def _json(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(',', ':'))


def _num(value):
    return round(float(value), 8) if math.isfinite(value) else None


def _options(evaluated, checks, symmetry_axis, expected_dims, tolerance,
             max_objects, max_faces, budget_s, allow_boundary):
    if checks == 'default':
        groups = list(CHECKS)
    elif type(checks) in (list, tuple) and 0 < len(checks) <= len(CHECKS):
        if any(type(c) is not str or c not in CHECKS for c in checks):
            raise _Stop('unsupported_checks')
        if len(set(checks)) != len(checks):
            raise _Stop('invalid_input')
        groups = [c for c in CHECKS if c in checks]
    else:
        raise _Stop('unsupported_checks')
    if (type(evaluated) is not bool or type(allow_boundary) is not bool
            or type(symmetry_axis) not in (str, type(None))
            or symmetry_axis not in (None, 'X', 'Y', 'Z')
            or type(max_objects) is not int or not 0 <= max_objects <= 40
            or type(max_faces) is not int or not 0 <= max_faces <= 200_000
            or any(type(v) not in (int, float) or not math.isfinite(v)
                   for v in (tolerance, budget_s))
            or tolerance <= 0 or not 0 <= budget_s <= 10):
        raise _Stop('invalid_input')
    if expected_dims is not None and (
            type(expected_dims) not in (tuple, list) or len(expected_dims) != 3
            or any(type(v) not in (int, float) or not math.isfinite(v) or v < 0
                   for v in expected_dims)):
        raise _Stop('invalid_input')
    return groups


def _issue(issues, code, ids, severity='warning', count=None):
    # ids is always bounded at the caller or generated lazily.
    sample = list(islice(ids, 5))
    count = len(sample) if count is None else count
    if count:
        issues.append(dict(code=code, severity=severity, count=count,
                           sample_ids=sample, hint=HINTS[code]))


def _base_matrix(obj, check):
    """Current channels, including deltas and ordinary object-parent inverses.

    matrix_world is stale after RNA writes. matrix_basis reads current channels
    without evaluating; constraints, animation and other parenting need a graph.
    """
    chain, seen = [], set()
    while obj is not None:
        check()
        if (obj.session_uid in seen or len(chain) >= 128 or obj.constraints
                or obj.animation_data is not None or obj.rigid_body is not None
                or (obj.parent is not None and obj.parent_type != 'OBJECT')):
            raise _Stop('base_transform_unavailable')
        seen.add(obj.session_uid)
        chain.append(obj)
        obj = obj.parent

    def compose(a, b):
        # Do not lose a small child translation by adding it to a large parent
        # position in a float32 mathutils matrix.
        return tuple(tuple(math.fsum(a[r][k] * b[k][c] for k in range(4))
                           for c in range(4)) for r in range(4))

    matrix = tuple(tuple(r) for r in chain[-1].matrix_basis)
    for child in reversed(chain[:-1]):
        matrix = compose(compose(matrix, child.matrix_parent_inverse), child.matrix_basis)
    return matrix


def _has_rotation(obj, tol):
    # Decomposing a reflected/scaled matrix invents rotation. Inspect the actual
    # rotation channels, including delta rotation, without scale decomposition.
    if obj.rotation_mode == 'QUATERNION':
        rotations = (obj.rotation_quaternion, obj.delta_rotation_quaternion)
    elif obj.rotation_mode == 'AXIS_ANGLE':
        # Blender 5.2 LTS and 5.3 do not apply delta Euler/quaternion in axis-angle mode.
        return abs(math.remainder(obj.rotation_axis_angle[0], 2 * math.pi)) > tol
    else:
        rotations = (obj.rotation_euler.to_quaternion(),
                     obj.delta_rotation_euler.to_quaternion())
    return any(2 * math.atan2(math.sqrt(sum(v * v for v in q[1:])), abs(q[0])) > tol
               for q in rotations)


def _vertex_fans(mesh, check):
    """Find closed-edge vertices with disconnected face fans, on a private copy.

    Only split surface shells when such a vertex exists. This keeps ordinary
    audits cheap and prevents opposite shell volumes cancelling at a pinch.
    """
    import bmesh

    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        check()
        singular = []
        for i, vertex in enumerate(bm.verts):
            if i % 256 == 0:
                check()
            if (not vertex.is_manifold and vertex.link_faces
                    and all(e.is_manifold for e in vertex.link_edges)):
                singular.append(vertex.index)
        shells = []
        if singular:
            seen = set()
            for face in bm.faces:
                if face.index in seen:
                    continue
                pending, ids = [face], []
                seen.add(face.index)
                closed = coherent = True
                while pending:
                    if len(ids) % 256 == 0:
                        check()
                    current = pending.pop()
                    ids.append(current.index)
                    for edge in current.edges:
                        closed = closed and edge.is_manifold
                        coherent = coherent and (not edge.is_manifold or edge.is_contiguous)
                        for neighbour in edge.link_faces:
                            if neighbour.index not in seen:
                                seen.add(neighbour.index)
                                pending.append(neighbour)
                shells.append((ids, closed, coherent))
        return singular, shells
    finally:
        bm.free()


def _scan(obj, mesh, matrix, groups, axis, dims, tol, allow_boundary, check):
    from mathutils import Matrix
    from mathutils.kdtree import KDTree

    row = {'name': obj.name, 'uid': str(obj.session_uid), 'checks_run': [], 'issues': []}
    issues = row['issues']
    local, points = [], []
    linear = Matrix(tuple(tuple(row[:3]) for row in matrix[:3]))
    # Keep world translation out of float32 mathutils geometry/KDTree/BVH reads.
    # Rebase stored coordinates too; keep the world offset as Python doubles.
    anchor = mesh.vertices[0].co.copy()
    offset = tuple(math.fsum([matrix[k][3]] +
                            [matrix[k][j] * anchor[j] for j in range(3)])
                   for k in range(3))
    origin = -(linear @ anchor)
    if any(not math.isfinite(x) for x in (*offset, *origin)):
        raise _Stop('invalid_geometry')
    for i, v in enumerate(mesh.vertices):
        if i % 256 == 0:
            check()
        p = v.co.copy()
        w = linear @ (p - anchor)
        if any(not math.isfinite(x) for x in (*p, *w)):
            raise _Stop('invalid_geometry')
        local.append(p)
        points.append(w)
    edges, faces = [], []
    for i, e in enumerate(mesh.edges):
        if i % 256 == 0:
            check()
        edges.append(tuple(e.vertices))
    for i, f in enumerate(mesh.polygons):
        if i % 256 == 0:
            check()
        faces.append(tuple(f.vertices))
    n = len(points)
    parent = list(range(n))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    links = [0] * n
    usage = {}  # edge -> [face count, directed sum]; O(global loop limit).
    for i, (a, b) in enumerate(edges):
        if i % 256 == 0:
            check()
        parent[root(b)] = root(a)
        links[a] += 1
        links[b] += 1
    areas, volumes, face_volumes, ngon_max = [], {}, [], 0
    defects = {c: [0, []] for c in ('zero_area_faces', 'zero_length_edges', 'slivers',
                                   'nonplanar_quads')}

    def defect(code, index):
        item = defects[code]
        item[0] += 1
        if len(item[1]) < 5:
            item[1].append(index)

    for i, face in enumerate(faces):
        if i % 64 == 0:
            check()
        ngon_max = max(ngon_max, len(face) if len(face) > 4 else 0)
        p = points[face[0]]
        ref = points[root(face[0])]
        from_ref = p - ref
        area = 0.0
        volume = 0.0
        longest = 0.0
        # Oriented triangle fan: its cross-vector sum gives planar polygon
        # area, including concave polygons; warped faces use projected area.
        area_vector = p * 0
        for j, a in enumerate(face):
            if j % 256 == 0:
                check()
            b = face[(j + 1) % len(face)]
            key = (min(a, b), max(a, b))
            entry = usage.setdefault(key, [0, 0])
            entry[0] += 1
            entry[1] += 1 if a < b else -1
            longest = max(longest, (points[a] - points[b]).length_squared)
            if 0 < j < len(face) - 1:
                q, r = points[a], points[b]
                cross = (q - p).cross(r - p)
                area_vector += cross
                # The scalar triple product is unchanged by subtracting p
                # from q/r. Reuse the stable relative-area cross product.
                volume += from_ref.dot(cross) / 6
        area = area_vector.length / 2
        if not all(math.isfinite(v) for v in (area, volume, longest)):
            raise _Stop('invalid_geometry')
        areas.append(area)
        face_volumes.append(volume)
        component = root(face[0])
        volumes[component] = volumes.get(component, 0.0) + volume
        if area <= tol * tol:
            defect('zero_area_faces', i)
        elif longest and area / longest < 1e-5:
            defect('slivers', i)
        if len(face) == 4:
            normal = (points[face[1]] - p).cross(points[face[2]] - p)
            if normal.length and abs((points[face[3]] - p).dot(normal.normalized())) > tol:
                defect('nonplanar_quads', i)
    counts = dict(vertices=n, edges=len(edges), faces=len(faces),
                  triangles=sum(len(f) == 3 for f in faces),
                  quads=sum(len(f) == 4 for f in faces),
                  ngons=sum(len(f) > 4 for f in faces), max_ngon_size=ngon_max,
                  area={'min': _num(min(areas, default=0)),
                        'max': _num(max(areas, default=0)),
                        'mean': _num(sum(areas) / len(areas) if areas else 0),
                        'total': _num(sum(areas))})
    component_counts = {}
    for i in range(n):
        if i % 256 == 0:
            check()
        r = root(i)
        component_counts[r] = component_counts.get(r, 0) + 1
    bad_components, winding_components = set(), set()
    edge_ids = {c: [0, []] for c in ('wire_edges', 'loose_edges', 'boundary_edges',
                                    'non_manifold_edges', 'inconsistent_winding')}
    for i, (a, b) in enumerate(edges):
        if i % 256 == 0:
            check()
        used, direction = usage.get((min(a, b), max(a, b)), (0, 0))
        if used != 2:
            bad_components.add(root(a))
        if used == 2 and direction != 0:
            winding_components.add(root(a))
        tests = {'wire_edges': used == 0, 'loose_edges': used == 0 and links[a] == links[b] == 1,
                 'boundary_edges': used == 1, 'non_manifold_edges': used > 2,
                 'inconsistent_winding': used == 2 and direction != 0}
        for code, yes in tests.items():
            if yes:
                entry = edge_ids[code]
                entry[0] += 1
                if len(entry[1]) < 5:
                    entry[1].append(i)
        if (points[a] - points[b]).length <= tol:
            defect('zero_length_edges', i)
    loose = [i for i, degree in enumerate(links) if degree == 0]
    bad_components.update(root(i) for i in loose)
    singular, shells = ([], [])
    if any(c in groups for c in ('topology', 'components', 'orientation')):
        singular, shells = _vertex_fans(mesh, check)
    singular_components = {root(i) for i in singular}
    bad_components.update(singular_components)
    if 'counts' in groups:
        row['counts'] = counts
        row['checks_run'].append('counts')
    if 'components' in groups or 'orientation' in groups:
        components = []
        negative = []
        for i, (r, size) in enumerate(component_counts.items()):
            if i % 256 == 0:
                check()
            closed = r not in bad_components
            coherent = r not in winding_components
            volume = volumes.get(r, 0.0)
            if not shells and closed and coherent and volume < -tol ** 3:
                negative.append(i)
            if len(components) < 5:
                components.append({'id': i, 'vertices': size, 'watertight': closed,
                                   'winding_consistent': coherent,
                                   'signed_volume': None if r in singular_components else _num(volume)})
        row['components'] = {'total': len(component_counts), 'items': components,
                             'shown': len(components)}
        if shells:
            items = []
            for i, (ids, closed, coherent) in enumerate(shells):
                check()
                volume = math.fsum(face_volumes[j] for j in ids)
                if closed and coherent and volume < -tol ** 3:
                    negative.append(i)
                if len(items) < 5:
                    items.append(dict(id=i, faces=len(ids), watertight=closed,
                                      winding_consistent=coherent, signed_volume=_num(volume)))
            row['surface_shells'] = dict(total=len(shells), shown=len(items), items=items)
        if 'components' in groups:
            _issue(issues, 'loose_vertices', loose, count=len(loose))
            for code in ('wire_edges', 'loose_edges'):
                count, ids = edge_ids[code]
                _issue(issues, code, ids, count=count)
            _issue(issues, 'multiple_components', range(len(component_counts)),
                   count=len(component_counts) if len(component_counts) > 1 else 0)
            row['checks_run'].append('components')
        if 'orientation' in groups:
            count, ids = edge_ids['inconsistent_winding']
            _issue(issues, 'inconsistent_winding', ids, 'error', count)
            _issue(issues, 'negative_volume', negative, 'error', len(negative))
            row['checks_run'].append('orientation')
    if 'topology' in groups:
        _issue(issues, 'non_manifold_vertices', singular, 'error', len(singular))
        for code in ('boundary_edges', 'non_manifold_edges'):
            count, ids = edge_ids[code]
            _issue(issues, code, ids, 'info' if code == 'boundary_edges' and allow_boundary else 'error', count)
        row['checks_run'].append('topology')
    if 'degeneracy' in groups:
        for code, (count, ids) in defects.items():
            _issue(issues, code, ids, 'error' if code.startswith('zero_') else 'warning', count)
        row['checks_run'].append('degeneracy')
    if 'duplicates' in groups:
        tree = KDTree(n)
        for i, p in enumerate(points):
            if i % 256 == 0:
                check()
            tree.insert(p, i)
        check()
        tree.balance()
        hits, sample = 0, []
        for i, p in enumerate(points):
            if i % 128 == 0:
                check()
            # Fixed two neighbours: coincident clusters cannot allocate O(n^2).
            if any(j != i and d <= tol for _, j, d in tree.find_n(p, 2)):
                hits += 1
                if len(sample) < 5:
                    sample.append(i)
        _issue(issues, 'duplicate_vertices', sample, count=hits)
        row['checks_run'].append('duplicates')
    lo = [min((p[k] for p in points), default=0) for k in range(3)]
    hi = [max((p[k] for p in points), default=0) for k in range(3)]
    if 'transforms' in groups:
        scale = obj.scale
        flags = {'unapplied_scale': any(abs(v - 1) > tol for v in scale),
                 'nonuniform_scale': max(abs(v) for v in scale) - min(abs(v) for v in scale) > tol,
                 'negative_scale': any(v < 0 for v in scale),
                 'unapplied_rotation': _has_rotation(obj, tol),
                 'origin_outside': bool(points) and any(origin[k] < lo[k] - tol
                                                       or origin[k] > hi[k] + tol for k in range(3))}
        for code, yes in flags.items():
            _issue(issues, code, [], count=1 if yes else 0)
        row['checks_run'].append('transforms')
    if 'dimensions' in groups:
        actual = [hi[k] - lo[k] for k in range(3)]
        row['dimensions'] = [_num(v) for v in actual]
        if dims is not None:
            row['expected_dims'] = list(dims)
            mismatch = [i for i in range(3) if abs(actual[i] - dims[i]) > tol]
            _issue(issues, 'dimension_mismatch', mismatch, count=len(mismatch))
        row['checks_run'].append('dimensions')
    if 'symmetry' in groups and axis is not None:
        k = 'XYZ'.index(axis)
        tree = KDTree(n)
        for i, p in enumerate(local):
            if i % 256 == 0:
                check()
            tree.insert(p, i)
        tree.balance()
        unmatched, sample, deviation = 0, [], 0.0
        for i, p in enumerate(local):
            if i % 128 == 0:
                check()
            mirror = p.copy()
            mirror[k] *= -1
            _, _, distance = tree.find(mirror)
            deviation = max(deviation, distance)
            if distance > tol:
                unmatched += 1
                if len(sample) < 5:
                    sample.append(i)
        row['symmetry'] = dict(axis=axis, plane='local_zero', unmatched=unmatched,
                               max_deviation=_num(deviation))
        _issue(issues, 'asymmetry', sample, count=unmatched)
        row['checks_run'].append('symmetry')
    check()
    return row, (points, list(usage), faces, lo, hi, offset)


def _intersections(geometry, rows, tol, check):
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    trees = []
    for points, _, faces, _, _, _ in geometry:
        check()
        trees.append(BVHTree.FromPolygons(points, faces, epsilon=0) if faces else None)
        check()
    tested = 0
    for a in range(len(geometry)):
        for b in range(a + 1, len(geometry)):
            check()
            ga, gb = geometry[a], geometry[b]
            tested += 1
            if any(math.ulp(x) > tol for geo in (ga, gb) for x in geo[5]):
                raise _Stop('intersection_precision_unavailable')
            if any(ga[4][k] + ga[5][k] < gb[3][k] + gb[5][k] - tol
                   or gb[4][k] + gb[5][k] < ga[3][k] + ga[5][k] - tol for k in range(3)):
                continue
            hit = False
            for source, target in ((a, b), (b, a)):
                tree = trees[target]
                if tree is None:
                    continue
                points, edges = geometry[source][:2]
                shift = [geometry[source][5][k] - geometry[target][5][k] for k in range(3)]
                for i, (u, v) in enumerate(edges):
                    if i % 64 == 0:
                        check()
                    delta = points[v] - points[u]
                    length = delta.length
                    if length <= tol:
                        continue
                    start = Vector(tuple(points[u][k] + shift[k] for k in range(3)))
                    location, _, _, _ = tree.ray_cast(start, delta / length, length)
                    if location is not None:
                        hit = True
                        break
                if hit:
                    break
            if hit:
                _issue(rows[a]['issues'], 'surface_intersection', [rows[b]['uid']], 'error')
                _issue(rows[b]['issues'], 'surface_intersection', [rows[a]['uid']], 'error')
    for row in rows:
        row['checks_run'].append('interpenetration')
    return tested


def _pack(result):
    """Keep summary totals; flag every omitted row, issue or object detail."""
    trunc = result['truncated']
    trunc['shown'] = len(result['data']['objects'])
    trunc['issues_total'] = len(result['data']['top_issues'])
    trunc['issues_shown'] = trunc['issues_total']
    trunc['output_complete'] = not any(
        r.get(key, {}).get('total', 0) > 5 for r in result['data']['objects']
        for key in ('components', 'surface_shells'))
    if not trunc['output_complete']:
        trunc['reasons'].append('component_details_limit')
        trunc['complete'] = False
        result['summary']['status'] = 'partial'
    trunc['reasons'].append('bytes')  # reserve room before testing
    if len(_json(result).encode('utf-8')) > MAX_BYTES:
        trunc['output_complete'] = False
        trunc['complete'] = False
        result['summary']['status'] = 'partial'
        pending_rows = result['data']['objects']
        pending_issues = result['data']['top_issues']
        rows = result['data']['objects'] = []
        issues = result['data']['top_issues'] = []
        trunc['shown'] = trunc['issues_shown'] = 0

        def append(item, destination, counter):
            destination.append(item)
            trunc[counter] += 1
            if len(_json(result).encode('utf-8')) <= MAX_BYTES:
                return True
            destination.pop()
            trunc[counter] -= 1
            return False

        # Retain one object, then highest-ranked issues, then more object rows.
        # After the initial bounded-size scan report, serialization only visits
        # the <=3 KB retained payload plus one candidate, never O(issues^2).
        if pending_rows:
            append(pending_rows[0], rows, 'shown')
        for issue in pending_issues:
            if not append(issue, issues, 'issues_shown'):
                break
        for row in pending_rows[1:]:
            if not append(row, rows, 'shown'):
                break
    else:
        trunc['reasons'].remove('bytes')
    return _json(result)


def mesh_audit(objects=None, evaluated=True, checks='default', symmetry_axis=None,
               expected_dims=None, tolerance=1e-6, max_objects=40,
               max_faces=200_000, budget_s=10, allow_boundary=True, *, refresh=False):
    """Return blenderbot.result/0 JSON, always <=3,072 UTF-8 bytes.

    Explicit objects: list/tuple of distinct bpy.types.Object in this scene and
    view layer. None: selected meshes only, never an implicit scene-wide audit.
    Unsupported non-mesh, Edit Mode, instancing and empty meshes are explicit.
    By default evaluated geometry is cached, potentially stale and incomplete;
    hidden/disabled or uncached objects are unavailable, never base fallbacks.
    Base transforms use current channels and ordinary parenting, rejecting
    graph-dependent transforms. refresh=True requires evaluated=True, refreshes
    via evaluated_depsgraph_get(), and may run handlers. Handlers are not suppressed.
    Unknown check names are errors. Symmetry without an axis is skipped explicitly.
    max_objects 0..40, max_faces 0..200000, budget_s 0..10; tolerance positive.
    Global auxiliary caps: 400k vertices, 600k edges, 800k polygon loops.
    Results omit whole over-limit objects, never imply those objects are clean.
    """
    started = time.monotonic()
    result = dict(schema='blenderbot.result/0', tool='mesh_audit', ok=True,
                  blender_version=None, library_version='0.1.0', elapsed_s=0,
                  checks_run=[], checks_skipped=[], summary={},
                  data={'objects': [], 'top_issues': [], 'limitations': LIMITATIONS},
                  truncated={'shown': 0, 'total': 0, 'complete': True, 'reasons': [],
                             'narrow_by': 'Select fewer objects/checks; use base meshes or raise budget within limits; use isolated headless tests for heavy meshes.'},
                  error=None)
    reasons = result['truncated']['reasons']
    rows = result['data']['objects']
    complete = True
    groups = []
    total = 0
    face_count = 0
    pair_count = 0

    def check():
        if time.monotonic() - started >= budget_s:
            raise _Stop('budget')

    try:
        if type(refresh) is not bool or (refresh and not evaluated):
            raise _Stop('invalid_input')
        groups = _options(evaluated, checks, symmetry_axis, expected_dims, tolerance,
                          max_objects, max_faces, budget_s, allow_boundary)
        if objects is not None:
            if isinstance(objects, str):
                raise _Stop(
                    'invalid_objects',
                    'objects must be a list or tuple of Blender objects, not a string; '
                    'pass objects=[bpy.data.objects["Name"]] or None for selected meshes.',
                )
            if type(objects) not in (list, tuple) or len(objects) > 100_000:
                raise _Stop('invalid_objects')
            if any(isinstance(obj, str) for obj in objects):
                raise _Stop(
                    'invalid_objects',
                    'objects must contain Blender objects, not string names; '
                    'resolve names first, e.g. objects=[bpy.data.objects["Name"]].',
                )
        if threading.current_thread() is not threading.main_thread():
            raise _Stop('main_thread_required')
        import bpy

        if not is_supported_blender(bpy.app.version):
            raise _Stop('unsupported_blender')
        result['blender_version'] = bpy.app.version_string
        context = bpy.context
        candidates = []
        seen = set()
        source = context.view_layer.objects if objects is None else objects
        for index, obj in enumerate(source):
            check()
            if index >= MAX_SCAN_OBJECTS:
                raise _Stop('selection_scan_limit')
            if objects is None:
                if obj.type != 'MESH' or not obj.select_get(view_layer=context.view_layer):
                    continue
            elif (not isinstance(obj, bpy.types.Object)
                  or context.scene.objects.get(obj.name) != obj
                  or context.view_layer.objects.get(obj.name) != obj
                  or obj.session_uid in seen):
                raise _Stop('invalid_objects')
            seen.add(obj.session_uid)
            total += 1
            if len(candidates) < max_objects:
                candidates.append(obj)
        result['truncated']['total'] = total
        if total == 0:
            raise _Stop('no_objects')
        if total > max_objects:
            complete = False
            reasons.append('object_limit')
        if 'symmetry' in groups and symmetry_axis is None:
            result['checks_skipped'].append('symmetry:axis_required')
            groups.remove('symmetry')
        # The default depsgraph property does not refresh pending updates or
        # invoke depsgraph_update_post handlers in 5.2 LTS or 5.3. Refresh is opt-in.
        graph = None
        if evaluated and candidates:
            graph = (context.evaluated_depsgraph_get() if refresh
                     else context.view_layer.depsgraph)
        if graph is not None and not refresh:
            reasons.append('evaluation_freshness_unknown')
        check()
        geometry = []
        usage = [0, 0, 0]
        for obj in candidates:
            check()
            if obj.type != 'MESH' or obj.mode != 'OBJECT' or obj.is_instancer:
                raise _Stop('unsupported_geometry')
            with ExitStack() as cleanup:
                if evaluated and (obj.hide_viewport or not obj.visible_get(view_layer=context.view_layer)):
                    raise _Stop('evaluated_geometry_unavailable')
                owner = obj.evaluated_get(graph) if evaluated else obj
                if evaluated:
                    if not owner.is_evaluated:
                        raise _Stop('evaluated_geometry_unavailable')
                    cleanup.callback(owner.to_mesh_clear)
                    mesh = owner.to_mesh(preserve_all_data_layers=False, depsgraph=graph)
                else:
                    mesh = obj.data
                check()
                if mesh is None or not len(mesh.vertices):
                    raise _Stop('unsupported_geometry')
                nf = len(mesh.polygons)
                sizes = [len(mesh.vertices), len(mesh.edges), len(mesh.loops)]
                if face_count + nf > max_faces:
                    raise _Stop('face_limit')
                if any(u + s > cap for u, s, cap in zip(usage, sizes, (MAX_VERTICES, MAX_EDGES, MAX_LOOPS))):
                    raise _Stop('geometry_limit')
                usage = [u + s for u, s in zip(usage, sizes)]
                face_count += nf
                matrix = owner.matrix_world.copy() if evaluated else _base_matrix(obj, check)
                row, geo = _scan(obj, mesh, matrix, groups,
                                 symmetry_axis, expected_dims, tolerance, allow_boundary, check)
            rows.append(row)
            if 'interpenetration' in groups:
                geometry.append(geo)
        if 'interpenetration' in groups:
            pair_count = None  # Unknown if a cooperative stop interrupts pairs.
            pair_count = _intersections(geometry, rows, tolerance, check)
        check()
    except _Stop as exc:
        code = exc.args[0]
        complete = False
        reasons.append(code)
        if code not in ('budget', 'object_limit', 'face_limit', 'geometry_limit', 'selection_scan_limit'):
            result['ok'] = False
            error = {'type': code}
            if len(exc.args) > 1:
                error['message'] = exc.args[1]
            result['error'] = error
    except ImportError:
        complete = False
        result['ok'] = False
        result['error'] = {'type': 'blender_unavailable'}
        reasons.append('blender_unavailable')
    except Exception:
        complete = False
        result['ok'] = False
        result['error'] = {'type': 'backend_error'}
        reasons.append('backend_error')
    result['truncated']['total'] = total
    fresh = not evaluated or refresh
    result['truncated']['complete'] = complete and fresh
    # Global checks_run is the intersection of completed per-object groups;
    # scan_complete separately says whether every requested object was covered.
    result['checks_run'] = [c for c in CHECKS if rows and all(c in r['checks_run'] for r in rows)]
    severity = {'error': 0, 'warning': 1, 'info': 2}
    top = []
    counts = dict(error=0, warning=0, info=0)
    for row in rows:
        row_issues = sorted(row.pop('issues'), key=lambda i: (severity[i['severity']], i['code']))
        row['issues'] = [[i['code'], i['count']] for i in row_issues]
        for issue in row_issues:
            counts[issue['severity']] += issue['count']
            top.append(dict(issue, object_uid=row['uid']))
    top.sort(key=lambda i: (severity[i['severity']], i['code'], i['object_uid']))
    result['data']['top_issues'] = top
    result['summary'] = dict(status='partial' if not complete or not fresh else
                             ('issues_found' if counts['error'] or counts['warning'] else 'no_issues_found'),
                             scan_complete=complete, observation_complete=complete and fresh,
                             objects_scanned=len(rows),
                             faces_consumed=face_count, pairs_tested=pair_count,
                             severity_counts=counts,
                             geometry=('evaluated_refreshed' if refresh else 'evaluated_cached')
                             if evaluated else 'base')
    result['elapsed_s'] = _num(time.monotonic() - started)
    return _pack(result)
