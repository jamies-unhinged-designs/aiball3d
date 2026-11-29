# Furniture and props

**Author:** Claude.

**Use when:** chairs, tables, shelves, crates, barrels, lamps and other set pieces.

**Word list:** Hard surface (+ Mechanical if it folds or opens) (see `prompts/vocabulary.md`). Paste it under the prompt.

```text
Build this in Blender with AIBALL 3D. Follow skills/blender-script-build/SKILL.md
(use docs/TOOLS_REFERENCE.md for tool details). Build with one bpy script, verify from
scene data, and report measurements, not impressions.

WHAT: [N pieces, style]
FOR: [game asset / film / product shot / 3D print / blockout]
DETAIL: [blockout / mid / hero]

SIZE AND ORIENTATION (units: metres; up: +Z)
- Seat 0.45 m, table 0.75 m, desk 0.73 m, counter 0.9 m, bed 0.5 m, door handle 1.0 m (edit)
- Declare overall bounding size AND per-part dimensions (e.g. leg section/height, top/seat thickness, apron/rail depth)
- Origin at the floor centre of each piece

PARTS (each a separate, named object)
- One collection per piece: [list pieces]

HOW: Legs, feet and bases meet the floor exactly. Joined sub-parts within a piece (e.g. legs to top/apron, stretchers to legs) meet cleanly with zero unintended floating gaps; declare any intentional flush or shallow tenon/joint overlap explicitly.

OUT OF SCOPE: materials, fabric simulation

ACCEPTANCE CHECKS (measure every one)
1. Overall piece size and each declared per-part dimension within 2% of target (mesh_audit).
2. Every leg or base touches the floor, and joined sub-parts touch their mating part with zero unintended gap (spatial_map per contact pair).
3. No unintended overlaps between separate pieces placed together or non-joining sub-parts (mesh_audit; list any declared intentional joint contact).
4. Every object named, tagged with its source line, in its own collection; rerunning replaces only this script's objects.

REPORT
Each check as PASS / FAIL / NOT MEASURED with the measured value. Script path.
Front, side and top captures saved outside the repository. Anything the tools
could not measure, said once.
```
