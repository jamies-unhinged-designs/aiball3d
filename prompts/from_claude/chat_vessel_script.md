# Vessel script from any chat LLM (no Blender access)

**Author:** Claude. Based on the [vessel script prompt](../reference_and_build/vessel_script_build.md)
and the [S9 hard-surface modelling](../../skills/hard-surface-modelling/SKILL.md) method.

**Use when:** you want any chat model (DeepSeek, ChatGPT, Gemini, Claude in a
browser) to write one Blender script from a reference sheet, with no AIBALL 3D
tools. You run the script yourself, send screenshots back, and the model fixes it.

**How to use:**

1. Pick the model's strongest reasoning mode. Attach the reference sheet image
   first, then paste **Prompt 1**. Fill in the `[ ]` values.
2. If the model runs out of space, reply `continue`. It delivers numbered parts;
   paste them one after another into one file.
3. In Blender: new file → **Scripting** tab → **Text → New** → paste → **Run Script**.
   On Windows, open **Window → Toggle System Console** first to see the printed report.
4. Take screenshots that match the sheet's panels: hover the 3D view, press
   **Numpad 3** (side), **Numpad 7** (top), **Numpad 1** (front), **Ctrl+Numpad 1**
   (back), then orbit to a 3/4 view. Use Solid view with **Viewport Shading →
   Color: Material** so the materials show.
5. Send the screenshots plus the console report with **Prompt 2**, in the same chat.
   Repeat Prompt 2 until it looks right (usually 1–3 rounds).

## Prompt 1: build

```text
TASK: Write ONE self-contained Blender Python script that reconstructs the vessel in the
attached reference sheet as a finished, editable 3D model. I will run it myself in
Blender [5.2 / 5.3]. You cannot see Blender; never claim the script has run.

INPUTS
- Reference sheet: attached. It shows ONE vessel. Orthographic views: [side/profile, plan/top,
  bow/front, stern/back]. Perspective views, if any: [front 3/4, rear 3/4].
- Overall length: [N] m. Take every other proportion from the drawing.
- Vessel name for collections and objects: [Name].

HOW TO READ THE SHEET
1. Treat every view as a projection of the same object. Orthographic views are the
   geometric evidence. Perspective (3/4) views explain form, curvature and how parts
   attach; never measure them.
2. Give each view a job: side view for heights and lengthwise positions (keel, chine,
   sheer, deck steps, cabin, mast); top view for widths and layout (beam distribution,
   bow taper, deck outline, cabin footprint, equipment positions); bow and stern views
   for section shapes (deadrise, flare, chine position, cabin side slope, fender
   projection).
3. Calibrate once: one scale from the overall length. If you can run code, crop each view
   and scan outlines in pixels; otherwise estimate carefully against a mental grid. Keep
   numbers in one place.
4. Where views disagree, pick one view as the authority for that dimension and say which.
   Never distort a correct part to fit a badly drawn view.
5. Check your numbers back against each view before writing geometry.

BEFORE THE SCRIPT, write a short plan (at most 40 lines):
- Key dimensions table (length, beam, hull depth, draught, deck heights, cabin size and
  position, mast height), each with the view it came from.
- Component list in priority order: hull; wheelhouse/cabin; silhouette parts (mast,
  crane, arches); windows and doors; fenders, rubbing strakes, rails, platforms;
  deck equipment; repeated small parts.
- View conflicts and the assumptions you made (waterline, hidden underwater shape,
  undrawn sides).

SCRIPT RULES
- Blender 5.2/5.3 Python 3.13: bpy, bmesh, mathutils, math only. No add-ons, no external
  files, no bpy.ops (build meshes with bmesh / mesh.from_pydata). No placeholder comments
  such as "# add railing here": generate every component in the list.
- Conventions: metres; X = centreline (port negative), bow toward -Y, Z = 0 at the
  design waterline; one root empty named [Name]_Root at the origin.
- At the top: a dimension block and the measurement tables. Everything else derives
  from them, so a fix is a table edit.
- Rerun-safe: delete and rebuild only the script's own collection [Name]; touch nothing
  else in the scene.
- Organisation: collections Hull, Superstructure, Deck_Fittings, Rails, Fenders,
  Equipment (plus any the vessel needs); meaningful object names; parts parented to the
  root; one side built and mirrored in code unless the vessel is asymmetric.

CONSTRUCTION
- Hull: never a box with a pointed end. Loft 20-30 stations along the length. At each
  station take half-breadth from the top view; keel, chine and sheer heights from the side
  view; section shape from the bow/stern views. Drive the stations from lengthwise control
  tables (keel/stem, chine height, sheer/deck height, half-breadth) interpolated per
  station. Same vertex count on every ring, quads along the length, closed stem and
  transom, one watertight mesh. Denser stations where the shape changes fastest.
- Superstructure: build from its real outline: sides tapering toward the roof, raked
  windscreen, roof overhang or visor, steps and levels as drawn.
- Windows and doors: real openings (wall built as a grid that skips cells inside each
  opening), with frames, reveals and glass panes. No dark rectangles stuck on faces.
- Rails, pipes, cables: curve objects with bevel_depth, following the deck-edge outline.
- Fenders: where the drawing puts them, usually hung on the hull side; check orientation
  in the bow/stern views.
- Repeated parts (stanchions, cleats, crates, tyres): one mesh, placed as linked
  duplicates from a position list.

FINISH (mandatory)
- Shading: mesh.shade_smooth() then mesh.set_sharp_from_angle(angle=math.radians(a)),
  a about 25 for hull/bodies, 50-60 for rails and fenders; mechanical parts flat.
  (Blender 5.x has no use_auto_smooth.)
- Bevel modifier on hard-surface parts: small width (0.005-0.03 m), segments 1-2,
  limit_method='ANGLE', use_clamp_overlap=True, harden_normals=True. Not on the hull
  if it causes overlaps.
- Simple materials per component class (hull topsides, hull bottom/anti-fouling,
  superstructure, glass, rubber, metal, deck, equipment, accent colour). For each,
  set the Principled BSDF Base Color AND material.diffuse_color to the same RGBA
  (the viewport's Solid mode reads diffuse_color).

SELF-REPORT
At the end the script prints a short report: object count per collection, overall
dimensions (length, beam, height) measured from the built geometry, hull vertex/face
counts, and any component that failed (wrap each component builder in try/except that
reports the name and error, then continues; the hull failing stops the build).

OUTPUT
1. The plan (short).
2. The complete script in ONE code block. If it will not fit, split it into numbered
   parts (PART 1 of N...) that I paste one after another into one file; stop at a clean
   line and wait for me to say continue.
Spend your effort on interpreting the shape and writing complete geometry, not on
explanations. Do not begin from a generic boat and decorate it; reconstruct THIS vessel.
```

## Prompt 2: fix from screenshots

```text
I ran your script. Attached: screenshots of the result in [side, top, front, back, 3/4]
view, and the console report below. Compare each screenshot with the matching panel of
the reference sheet.

1. List the differences, ranked by how much they change the silhouette or identity:
   wrong proportions or positions first, then wrong shapes (hull section, bow, cabin
   slopes), then missing or misplaced parts, then finish (shading, bevels, colours).
2. Fix the top differences by editing the dimension block, tables and the responsible
   functions. Keep all names, collections and the overall structure; do not rewrite
   from scratch or simplify parts that were already right.
3. Return the complete updated script in one code block (numbered parts if needed),
   with a short changelog at the top listing each fix.

Console report:
[paste]

Notes from me (optional):
[anything you noticed, e.g. "fenders should hang lower", "cabin too tall"]
```

## Making versions for other objects

Copy Prompt 1 and change the domain words: the view jobs (step 2 of "How to read"),
the component list, the conventions and the construction notes for the main body
(car body, fuselage, building mass). Keep the structure: read all views, calibrate
once, plan and inventory, tables at the top, lofted curved bodies, real openings,
mandatory finish, self-report, then screenshot fix rounds.
