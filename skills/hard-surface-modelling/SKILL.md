---
name: hard-surface-modelling
description: Model vehicles, vessels, machinery, buildings and props from reference images to a finished, recognizable standard with one bpy script; model first, then use AIBALL 3D tools to check.
---

# S9: Hard-surface modelling quality

Use whenever you build a recognizable object from reference images: a vessel, vehicle, aircraft, machine, building or prop. Read this before [S2](../blender-orthographic-reconstruction/SKILL.md) and [S7](../blender-script-build/SKILL.md). Those skills tell you how to measure and verify. This one tells you how to make the model good.

**Model first, check second.** The goal is a model that looks like the reference from every view. Measurements, assertions and mesh audits catch mistakes; they do not define "done". A build that passes every numeric check but has a box where the reference has a curved body has failed.

Evidence: in a live trial on one workboat sheet, a measurement-first run matched the proportions but produced a box-hull blockout with misplaced fenders and no finish. A single script written blind (no Blender, no screenshots) from the same sheet, with the method below, produced a far better model: a 28-station lofted hull, framed window openings, correct fittings and role-named materials.

## 1. Look at the whole reference before coding

1. Use every orthographic view (side, top, front, back) as geometric evidence, and the three-quarter or perspective views to understand form: curvature, flare, slopes, how parts attach. Never take measurements from perspective views.
2. Treat all views as one physical object. Cross-check each feature in at least two views. Where views disagree, choose one view as the authority for that dimension, say which, and move on.
3. Keep looking at the reference while you write the script. A spec or dimension table holds the primary sizes; shapes, sections and details still come from the drawing.
4. **Calibrate once, measure by scan.** Choose one scale (overall length in metres to pixels) and keep raw numbers in sheet pixels until a single conversion. Crop each view (see [image-cropping](../image-cropping/SKILL.md) for `split_sheet`, `crop_image`, and source-pixel recovery) and scan outlines in pixels (for example the top-view outline at each station for half-widths) rather than estimating by eye. Give each view a role: side view for heights and lengthwise positions, top view for widths and layout, end views for section shapes and cross-widths, three-quarter views as tie-breakers.
5. **Overlay-check before building.** Plot your table values (stations, outlines, key heights) back onto the cropped views and fix any that miss the drawing. This catches most errors before any 3D work.
6. Keep the measurement step light: overall dimensions plus the 10–30 landmarks that define the silhouette. Do not spend more effort on the spec than on the geometry. For a quick build, a dimension block at the top of the script is enough; use the full [Reference Measurement](../reference-measurement/SKILL.md) JSON when precise verification is required.

## 2. Inventory before geometry

Write a component list in priority order before any code:

1. Overall proportions.
2. The main body (hull, car body, fuselage, building mass).
3. Major superstructures (cabin, wheelhouse, cockpit, roof forms).
4. Silhouette-defining parts (masts, cranes, wings, towers, wheels).
5. Openings (windows, doors, hatches) and their frames.
6. Large secondary parts (fenders, rails, ladders, bumpers, equipment boxes).
7. Repeated small parts (posts, cleats, crates, vents, bolts).

Model everything in tiers 1–6 that the reference shows. A missing bolt is fine. A wrong main body, superstructure, opening layout or proportion is not. Do not start from a generic object of the class ("a workboat", "a car") and decorate it; reconstruct this one.

## 3. Construction techniques

- **Curved main bodies: build from cross-sections, driven by tables.** Hulls, car bodies, fuselages, bottles and pods are never boxes with a tapered end. Take 12–30 stations along the length. At each station, read the half-width from the top view, the bottom/keel, chine and top/sheer heights from the side view, and the section shape (deadrise, flare, tumblehome, roof slope) from the end views. Use the same vertex count on every station ring, loft the rings into one closed mesh with quads along the length, and close the ends (stem, transom, nose, tail). Denser stations where curvature changes fastest. Drive the rings from a small set of lengthwise control curves stored as tables (for a hull: keel/stem, chine height, sheer/deck height, half-width), interpolated per station, so a fix is one table edit.
- **Planar parts with slopes** (cabins, wheelhouses, machine housings): build from their real outline. Sides that taper toward the roof, raked windscreens, roof overhangs and visors are part of the identity; model them.
- **Faceted sloped shells** (wheelhouses, cabs, visors, hoppers, roof caps): build one connected mesh from shared corner vertices — a bottom ring and a top ring with the same vertex count, joined by quads (bilinear if a face is slightly warped) — not separate rectangular slabs. Separate slabs leave gaps or overlaps at every corner once the sides slope.
- **Collars, trims, frames and coamings** around a sloped or curved body: one continuous mitered loop that follows the body outline (offset the outline, extrude), not four boxes butted at the corners.
- **Openings:** build walls with real openings (a wall-grid generator that skips the cells inside each opening), then add reveals, glass panes and frames; or real cut-outs (Boolean only on watertight operands; see [S4](../blender-mesh-qa/SKILL.md#6-boolean-solver-qa)). A dark rectangle floating on a face is a last resort.
- **Rails, pipes, cables:** curve objects with a bevel depth, following outline functions from the main body.
- **Fenders, bumpers, tyres:** mount them where the reference puts them, usually hung on the side of the body; check their orientation in the front and back views.
- **Repeated parts:** model once, place copies as linked duplicates from a position list.
- **Symmetry:** build one side and mirror in code, unless the reference shows asymmetry.
- **Organisation:** separate logical objects, meaningful names, collections by group (Body, Superstructure, Fittings, Rails, Equipment), sensible origins, one root for the asset.

## 4. Finishing pass (mandatory)

Do not stop at blockout. Before reporting:

1. Bevel modifier on hard-surface parts: small width (a few millimetres to centimetres at real scale), `segments` 1–2, `limit_method='ANGLE'` (about 30°), `use_clamp_overlap=True`, `harden_normals=True`. On sharp or narrow lofted knuckles, lower the width or segments rather than accept overlapping bevels. Then audit base and evaluated geometry as in [S4 base vs evaluated](../blender-mesh-qa/SKILL.md#7-base-vs-evaluated-after-bevel-and-other-modifiers).
2. Shading (Blender 5.2/5.3 have no `use_auto_smooth`): call `mesh.shade_smooth()` then `mesh.set_sharp_from_angle(angle=math.radians(a))`, choosing `a` per part (roughly 25° for bodies, 50–60° for rails and fenders; leave mechanical parts flat), or set `face.smooth` and sharp edges directly in bmesh. Optionally add a Weighted Normal modifier (`keep_sharp=True`) after the Bevel. Flat panels should stay crisp and curved bodies read as curved.
3. Simple materials that separate the component classes visible in the reference: main body, lower body or anti-fouling, superstructure, glass, rubber, metal, equipment, accent colours. No photorealism needed. Also set each material's `diffuse_color` to the same RGBA as its Principled Base Color: Workbench MATERIAL shading, used by the Solid viewport and T3 captures, reads `diffuse_color` and ignores the node colour, so without it captures come out flat grey.
4. Names and collections tidy; no leftover helper or duplicate objects.

## 5. Write the script in one complete pass

- One self-contained `bpy` script with a dimension block and the measurement tables at the top (one shared place, not re-typed elsewhere), reusable helpers (section loft, box, prism, cylinder, frame-around-opening, curve rail) and one function per component group.
- Generate every component in the inventory. Never leave comments such as `# add railing here` in place of geometry.
- Use high reasoning effort for reconstruction work. Spend it on interpreting the shape, not on process.
- Follow S7 for ownership-safe reruns and source tags.

## 6. Check, then fix the biggest difference first

1. Capture the model from the same orthographic views as the sheet (T3 `capture_scene_views`, small resolution) and compare each capture side by side with its sheet panel. List the three biggest silhouette differences and fix them in the script before anything else.
2. Then run the numeric checks that apply: key dimensions with the Reference Measurement scene assertions, mesh health with T2 `mesh_audit`, contact with T11 `spatial_map`, sections with T8 `lines_scan`.
   - Assemblies: snap mounted parts to the evaluated surface and audit every mount with [assembly-fit](../assembly-fit/SKILL.md). Placements taken from 2D pixels float or sink by centimetres.
   - **Close-up junction captures:** whole-object captures cannot show centimetre gaps on a large asset. Capture junctions individually (fittings on tops and roofs, rail and post feet, wall-mounted parts, corners where shells meet) as described in [assembly-fit §6](../assembly-fit/SKILL.md#6-close-up-junction-captures).
   - T8 reports: never scan exactly at a loft ring position (the plane hits vertices and returns `unknown`); scan between rings, where a straight loft span makes the target the mean of the two table values. Send at most 16 stations per call and keep batches small (about 4–6): the report has a 3,072-byte cap. Check `truncated.complete` and that every requested station came back; if not, batch again rather than reading a partial table as the full result.
   - T8 on lofted bodies: `lines_scan` needs planar faces and never triangulates, so warped loft quads (and 2–3 segment bevels) return `nonplanar_face` / unknown. Scan the base mesh (`evaluated=False`) if it is planar, or a temporary owned triangulated copy that you delete afterwards. A single concave cut across triangles is accepted by default; across quads it needs `allow_concave=True`. When one connected part legitimately cuts into several separate contours (twin pontoons, frames, open-top channels), use `contour_mode="full_span"` for the overall span or `"contour_span"` with `contour_index` for one contour. Read each `unknown` diagnostic instead of substituting model bounds; details in `docs/TOOLS_REFERENCE.md` (T8).
3. Repeat until the captures read as the reference and the checks pass. Report both: what the captures show and what the numbers show.

## 7. Worked example: loft → capture → section scan → fit

A general body (pod, fuselage, bottle, hull) driven by one table. Verified headless with official `bpy` 5.2.4.

```python
import bpy, bmesh, json, math, tempfile

# 1. One table drives the loft: (station x, half-width, bottom z, top z)
TABLE = [(-2.0, 0.05, 0.45, 0.55), (-1.5, 0.30, 0.20, 0.85), (-0.5, 0.45, 0.10, 1.00),
         (0.5, 0.45, 0.10, 1.00), (1.5, 0.35, 0.18, 0.90), (2.0, 0.10, 0.40, 0.65)]
RING = 16                                         # same vertex count on every ring

def ring(x, hw, zb, zt, n=RING, p=2.6):           # superellipse section; p controls fullness
    zc, hz = (zb + zt) / 2, (zt - zb) / 2
    out = []
    for i in range(n):
        a = 2 * math.pi * i / n
        c, s = math.cos(a), math.sin(a)
        out.append((x, hw * math.copysign(abs(c) ** (2 / p), c),
                    zc + hz * math.copysign(abs(s) ** (2 / p), s)))
    return out

def loft(name, table):
    bm = bmesh.new()
    rings = [[bm.verts.new(p) for p in ring(*row)] for row in table]
    for r0, r1 in zip(rings, rings[1:]):
        for i in range(RING):
            bm.faces.new((r0[i], r0[(i + 1) % RING], r1[(i + 1) % RING], r1[i]))
    bm.faces.new(list(reversed(rings[0]))); bm.faces.new(rings[-1])   # close both ends
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free()
    ob = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(ob)
    return ob

body = loft("Pod_Body", TABLE)

# 2. Capture first and compare silhouettes with the reference panels
from aiball3d.in_session_capture import capture_scene_views
out_dir = tempfile.mkdtemp(prefix="pod_cap_")     # outside the repository
print(capture_scene_views([body], out_dir=out_dir, size=384))   # front, side, top
# Match each capture to its reference panel by the calibration's `right`/`up` axes, not by view name.

# 3. Section scan on an owned triangulated copy (warped loft quads are nonplanar)
from aiball3d.lines_scan import lines_scan
scan = body.copy(); scan.data = body.data.copy(); scan.name = "Pod_Body_SCAN_TMP"
bpy.context.scene.collection.objects.link(scan)
bpy.context.view_layer.update()                   # new objects must be in the view layer first
bm = bmesh.new(); bm.from_mesh(scan.data)
bmesh.ops.triangulate(bm, faces=bm.faces); bm.to_mesh(scan.data); bm.free()
try:
    stations = [{"position": (a[0] + b[0]) / 2, "target_half_width": (a[1] + b[1]) / 2}
                for a, b in zip(TABLE, TABLE[1:])]   # between rings, never on them
    rows = []
    for i in range(0, len(stations), 4):          # small batches stay inside the size cap
        report = json.loads(lines_scan(scan, stations[i:i + 4], axis="X", width_axis="Y",
                                       space="LOCAL", evaluated=False, tolerance=1e-4))
        assert report["truncated"]["complete"], report["truncated"]
        rows += report["data"]["stations"]
    assert len(rows) == len(stations)
    for r in rows:
        print(r["position"], r["actual_half_width"], r["deviation"], r["verdict"])
finally:
    me = scan.data; bpy.data.objects.remove(scan); bpy.data.meshes.remove(me)

# 4. Fit: snap and audit mounted parts with the assembly-fit recipes, then finish (section 4).
```

Fix silhouette differences by editing `TABLE` or `ring()`, never by moving vertices by hand. A failing station means the table or the loft is wrong. Fix it and rescan.

Done means: recognizable from every reference view, finished to the standard above, and key dimensions verified. Numbers alone are never done.
