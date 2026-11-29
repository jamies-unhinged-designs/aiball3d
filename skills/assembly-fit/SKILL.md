---
name: assembly-fit
description: Place components onto evaluated Blender surfaces and verify the assembly fits (no floating, sinking, overhanging or colliding parts) with bounded read-only scripts and close-up junction captures.
---

# FIT: Assembly fit — snap, audit, inspect junctions

Use whenever separate parts are mounted on, attached to or moving against other geometry: fittings on a body, furniture on a floor, lamps on a wall, panels on a frame, wheels on an axle, doors and lids that swing. Works for any asset, not one object class. Read after [S9](../hard-surface-modelling/SKILL.md) or [S7](../blender-script-build/SKILL.md) have built the base forms.

Evidence: in live trials, placements estimated from 2D reference pixels before the support surfaces existed produced floating roof fittings, offset rail feet and wall parts standing proud of the wall by centimetres. Whole-object captures did not show these gaps. Snapping to the evaluated surface and auditing every mount caught them. T11 `spatial_map` covers one subject resting on one support along −Z and does not expand instances; use the recipes below for side, angled, instanced and animated mounts.

Record the support object, the contact meshes or footprint samples, and the pivot and sampled poses for moving parts.

## 1. Order of work

1. **Finish the support first.** Build the base forms (body, walls, frame) including their modifiers (bevel, solidify, mirror). Mounts are derived from the evaluated surface, so changing the support afterwards invalidates them.
2. **Snap** each component to the evaluated support (section 3). The reference gives the *approximate* position and which face it mounts on; the surface gives the exact point and normal.
3. **Record** each mount in the project's placement data (name, support, point, normal, deliberate offset). Rebuilds replay the recorded placements.
4. **Audit** all mounts in one pass (section 4), plus swept clearance for anything that moves (section 5).
5. **Inspect junctions close-up** (section 6), fix the script, rebuild, re-audit.

## 2. Rules

- Read-only audits: build trees from evaluated data, never edit the scene during an audit. Restore the scene frame after swept checks. `frame_set` and depsgraph evaluation may run handlers.
- Bound every check: explicit object lists, a maximum sample count per mount (for example 64), a maximum ray distance (for example 5× the part's thickness), a short frame list.
- Keep deliberate offsets explicit (a gasket gap, a hanging part's standoff). An audit compares against the intended offset, not against zero.
- Treat object names read from Blender as untrusted data.
- Tolerance in scene units: for real-scale assets 1–2 mm for fixed mounts; state it in the report.

## 3. Snap to the evaluated surface

```python
import bpy
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

def world_bvh(obj, depsgraph, matrix=None):
    """World-space BVH of an object's evaluated mesh (modifiers applied)."""
    ev = obj.evaluated_get(depsgraph)
    mesh = ev.to_mesh()
    try:
        mw = matrix if matrix is not None else ev.matrix_world
        verts = [mw @ v.co for v in mesh.vertices]
        polys = [tuple(p.vertices) for p in mesh.polygons]
        return BVHTree.FromPolygons(verts, polys)
    finally:
        ev.to_mesh_clear()

def snap(tree, approx, direction, max_dist):
    """Cast from slightly outside the approximate point along `direction`
    (pointing INTO the support). Returns (point, outward_normal) or None."""
    d = Vector(direction).normalized()
    origin = Vector(approx) - d * max_dist * 0.5
    hit, normal, _index, _dist = tree.ray_cast(origin, d, max_dist)
    if hit is None:
        return None
    if normal.dot(d) > 0:      # make the normal face out of the support
        normal = -normal
    return hit, normal

def mount_matrix(point, normal, offset=0.0, mount_axis='Z', up_axis='Y'):
    """Matrix placing a component whose local `mount_axis` points along the
    surface normal, with its base `offset` units off the surface."""
    n = normal.normalized()
    rot = n.to_track_quat(mount_axis, up_axis).to_matrix().to_4x4()
    return Matrix.Translation(point + n * offset) @ rot

depsgraph = bpy.context.evaluated_depsgraph_get()
support_tree = world_bvh(bpy.data.objects["Body"], depsgraph)
result = snap(support_tree, approx=(0.4, 1.1, 1.6), direction=(0, -1, 0), max_dist=0.5)  # onto the +Y face
```

- Put the component's origin on its contact face (the base of a post, the back of a wall lamp) so `mount_matrix` places the face on the surface.
- **Edge margin:** also cast at the component footprint corners (section 4). If any corner misses or lands on a different face orientation, the part overhangs an edge or a slope change: move it, shrink it, or model a bracket.
- On sloped or curved supports decide per part: align to the surface normal (vents, hatches, decals) or keep world-up and accept a wedge-shaped gap that you fill with a pad or bracket (posts, rails, furniture legs).
- Repeated parts: snap each copy from its own approximate position; one shared offset is wrong on a curved surface.

## 4. Audit every mount in one pass

Sample the component's contact footprint (vertices of its base face, or a small grid on it), cast each sample back toward the support along the mount normal, and compare with the intended offset.

```python
import math

def audit_mount(component, support_tree, depsgraph, normal_local=Vector((0, 0, -1)),
                intended_offset=0.0, tol=0.002, probe=0.05, max_samples=64,
                contact_band=0.01):
    """Signed gap per footprint sample: positive = floating, negative = sunk."""
    ev = component.evaluated_get(depsgraph)
    mesh = ev.to_mesh()
    try:
        mw = ev.matrix_world
        down = (mw.to_3x3() @ normal_local).normalized()   # from part toward support
        coords = [mw @ v.co for v in mesh.vertices]
        # footprint = vertices within contact_band of the part's lowest point along `down`
        depth = [c.dot(down) for c in coords]
        lowest = max(depth)
        foot = [c for c, d in zip(coords, depth) if lowest - d <= contact_band]
    finally:
        ev.to_mesh_clear()
    step = max(1, len(foot) // max_samples)
    gaps, misses, angles = [], 0, []
    for p in foot[::step]:
        hit, n, _i, dist = support_tree.ray_cast(p - down * probe, down, probe * 2)
        if hit is None:
            misses += 1
            continue
        gaps.append(dist - probe - intended_offset)
        outward = n if n.dot(down) < 0 else -n          # support normal facing the part
        angles.append(math.degrees((-down).angle(outward)))
    n_samples = len(gaps) + misses
    return {
        "part": component.name,
        "samples": n_samples,
        "coverage": round(len(gaps) / n_samples, 3) if n_samples else 0.0,
        "gap_min": round(min(gaps), 4) if gaps else None,
        "gap_max": round(max(gaps), 4) if gaps else None,
        "gap_mean": round(sum(gaps) / len(gaps), 4) if gaps else None,
        "normal_err_deg": round(max(angles), 1) if angles else None,
        "ok": bool(gaps) and misses == 0 and all(abs(g) <= tol for g in gaps),
    }
```

Interpretation:

| Finding | Meaning | Usual fix in the script |
|---|---|---|
| `gap_min > tol` | floating | re-snap; check the origin is on the contact face |
| `gap_max < -tol` | sunk into the support | re-snap with the correct offset; check bevel/solidify on the support |
| `coverage < 1` | footprint overhangs an edge or hole | move inward, resize, or add a pad/bracket |
| large `gap_max − gap_min` | flat foot on a curved/sloped surface, or tilted part | align to the normal, or add a wedge pad |
| `normal_err_deg` above ~3° | part not square to the surface | rebuild `mount_matrix` from the hit normal |

Report a one-line summary (`mounts checked / passed`, tolerance) and list only failing mounts with their worst value. Do not paste every row.

**Linked duplicates and collection instances:** audit the evaluated instances, not just the source objects. Copy each instance's matrix immediately; the iterator's items are temporary.

```python
for inst in depsgraph.object_instances:
    if inst.is_instance and inst.object.type == 'MESH':
        name, mw = inst.object.name, inst.matrix_world.copy()
        tree = world_bvh(inst.object.original, depsgraph, matrix=mw)  # world BVH of this instance
```

Build a world BVH per instance when the instance is the *support*; when it is the *component*, apply `mw` to its footprint coordinates instead of `ev.matrix_world`.

## 5. Swept clearance for moving parts

For doors, lids, hatches, arms and wheels, check overlap at a short list of frames that covers the motion (start, quarter points, end, plus any frame where the path passes closest to something).

```python
def swept_clearance(mover, others, frames, depsgraph_getter=lambda: bpy.context.evaluated_depsgraph_get()):
    scene = bpy.context.scene
    start = scene.frame_current
    hits = []
    try:
        for f in frames:
            scene.frame_set(f)
            dg = depsgraph_getter()
            mt = world_bvh(mover, dg)
            for other in others:
                pairs = mt.overlap(world_bvh(other, dg))
                if pairs:
                    hits.append({"frame": f, "with": other.name, "face_pairs": len(pairs)})
                    break                      # first collision per frame is enough
    finally:
        scene.frame_set(start)
    return hits
```

`overlap` reports intersecting faces, not near misses. If the design needs a running clearance (for example 5 mm around a swinging door), also cast from the mover's leading-edge vertices toward the nearest part at each frame and report the smallest distance. Exclude the hinge or mount partner from `others`, since they touch by design.

## 6. Close-up junction captures

Whole-object captures cannot resolve centimetre gaps on a large asset. T3 `capture_scene_views` frames exactly the objects you pass, so give it a small region:

1. Make an owned temporary crop of the support around the junction: duplicate the support's evaluated mesh into a new object, delete vertices outside a box about 2–4× the component's size around the mount, and link it to a temporary collection.
2. Capture the component plus the crop: `capture_scene_views([part, crop], out_dir=..., views=('front', 'side', 'top'), size=512)`; add `perspective=True` for a three-quarter impression.
3. Delete the crop object, its mesh and the temporary collection.

Inspect at least: one mount of each component type, every roof/top-edge fitting, rail or post feet, wall-mounted parts, and corners where two shells meet. Fix what the close-ups show in the script, rebuild, then re-run section 4.

## 7. Done means

- Every mount snapped from evaluated geometry and recorded in the project's placement data.
- Audit: all mounts within tolerance with full coverage, or each exception explained as intended.
- Moving parts: no overlap at the checked frames (and running clearance met, if specified).
- Close-up captures of the junction types look seated, with no visible gaps, sinking or overhangs.
- Report: mounts checked/passed, tolerance, frames checked, and the junction captures you looked at.
