# Building / architecture

**Author:** Claude.

**Use when:** a building, house, tower or any architectural structure.

**Word list:** Architecture (see `prompts/vocabulary.md`). Paste it under the prompt.

```text
Build this in Blender with AIBALL 3D. Follow skills/blender-script-build/SKILL.md
(use docs/TOOLS_REFERENCE.md for tool details). Build with one bpy script, verify from
scene data, and report measurements, not impressions.

WHAT: [building type, style in 3-5 words]
FOR: [game asset / film / product shot / 3D print / blockout]
DETAIL: [blockout / mid / hero]

SIZE AND ORIENTATION (units: metres; up: +Z)
- Footprint [L x W m]; [N] storeys; floor-to-floor [3.0 m homes / 3.5-4.5 m offices]
- Structural grid [8 x 8 m], gridlines A, B, C... / 1, 2, 3...
- Front faces -Y; ground floor finished floor level at Z = 0

PARTS (each a separate, named object)
- FLOOR_L00, FLOOR_L01 ...: one slab per level
- CORE_Stair, CORE_Lift: vertical cores
- FACADE_<side>_Bay_NN: facade bays
- ROOF: [flat with parapet / pitched / stepped]
- Openings: doors and windows cut into facade bays

HOW: Massing first, then slabs on the grid, then cores, then facade bays, then openings.

OUT OF SCOPE: materials, interiors, landscaping

ACCEPTANCE CHECKS (measure every one)
1. Footprint and total height within 1% of target (mesh_audit).
2. Each slab sits on the structure below at the stated floor-to-floor height (spatial_map / measured Z).
3. Cores line up through every level (same XY within 1 cm).
4. Every door opening at least 1.0 x 2.2 m clear.
5. Every object named, tagged with its source line, in its own collection; rerunning replaces only this script's objects.

REPORT
Each check as PASS / FAIL / NOT MEASURED with the measured value. Script path.
Front, side and top captures saved outside the repository. Anything the tools
could not measure, said once.
```
