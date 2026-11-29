# Product model

**Author:** Claude.

**Use when:** consumer products, devices, packaging and anything for a product shot.

**Word list:** Hard surface, Mechanical (see `prompts/vocabulary.md`). Paste it under the prompt.

```text
Build this in Blender with AIBALL 3D. Follow skills/blender-script-build/SKILL.md
(use docs/TOOLS_REFERENCE.md for tool details). Build with one bpy script, verify from
scene data, and report measurements, not impressions.

WHAT: [product]
FOR: [game asset / film / product shot / 3D print / blockout]
DETAIL: [blockout / mid / hero]

SIZE AND ORIENTATION (units: millimetres; up: +Z)
- Overall [W x D x H mm]
- Rests on Z = 0
- Consistent edge bevel [1 mm] on visible edges

PARTS (each a separate, named object)
- Real assembly parts: [body, lid, buttons, screen, ...]

HOW: Separate parts the way the real product is assembled.

OUT OF SCOPE: materials, lighting, render

ACCEPTANCE CHECKS (measure every one)
1. Dimensions within 0.5 mm (mesh_audit).
2. Bevel width confirmed (node_modifier_dump).
3. Product rests on the ground plane (spatial_map).
4. Every object named, tagged with its source line, in its own collection; rerunning replaces only this script's objects.

REPORT
Each check as PASS / FAIL / NOT MEASURED with the measured value. Script path.
Front, side and top captures saved outside the repository. Anything the tools
could not measure, said once.
```
