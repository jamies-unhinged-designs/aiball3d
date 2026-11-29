# Rebuild from orthographic drawings

**Author:** Claude.

Use when you have front/side/top drawings: a blueprint, a turnaround sheet, a
general arrangement (GA) or a three-view. If you only have a single concept image,
first ask an image model for an orthographic reference sheet of the same object
(all views of one object, true orthographic, no perspective, neutral background),
then use this prompt on that sheet. For vessels, the
[vessel script prompt](../reference_and_build/vessel_script_build.md) is a good alternative.

Run it at high reasoning effort.

```text
Rebuild the [OBJECT] in the attached drawing as a finished, editable Blender asset
with AIBALL 3D. Overall [length] is [N m]; take every other proportion from the
drawing.

Read skills/hard-surface-modelling/SKILL.md first and follow it: model first, check
second. Then use skills/blender-orthographic-reconstruction/SKILL.md and
skills/blender-script-build/SKILL.md for measuring, rerun safety and checks.

All views show ONE fixed object. The orthographic views ([SIDE, TOP, FRONT, BACK])
are the geometric evidence; three-quarter views explain form and how parts attach,
and are never measured. Keep looking at all views while you write the script.

1. Measure lightly: overall dimensions and the landmarks that define the silhouette.
   Where views disagree, pick one view as authority for that dimension and say which.
2. List every component the drawing shows, in priority order: main body,
   superstructure, silhouette parts, openings, large secondary parts, repeated parts.
3. Write one complete bpy script that builds all of them: curved main bodies from
   cross-sections (not boxes), sloped and tapered superstructures as drawn, framed
   openings, curve rails, repeated parts as linked duplicates, logical collections
   and names. No placeholder comments instead of geometry.
4. Finishing pass: small bevels, smooth shading with sharp edges or Weighted
   Normal, simple materials per component class.
5. Check: capture the same views as the drawing and compare each side by side with
   its panel; fix the three biggest silhouette differences first. Then verify key
   dimensions with the reference scene assertions and mesh health with mesh_audit.

Report: the captures next to the drawing, the dimension checks (PASS, FAIL,
UNKNOWN), the view conflicts and how you resolved each, and what is still missing.
```
