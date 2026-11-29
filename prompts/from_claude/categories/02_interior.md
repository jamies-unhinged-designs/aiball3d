# Interior / room layout

**Author:** Claude.

**Use when:** rooms, apartments, offices, ship or station interiors.

**Word list:** Architecture (+ Game environment if walkable) (see `prompts/vocabulary.md`). Paste it under the prompt.

```text
Build this in Blender with AIBALL 3D. Follow skills/blender-script-build/SKILL.md
(use docs/TOOLS_REFERENCE.md for tool details). Build with one bpy script, verify from
scene data, and report measurements, not impressions.

WHAT: [space type and mood]
FOR: [game asset / film / product shot / 3D print / blockout]
DETAIL: [blockout / mid / hero]

SIZE AND ORIENTATION (units: metres; up: +Z)
- Room or level outline [L x W], ceiling height [2.7 m]
- Walls 0.2 m, slabs 0.3 m
- The outer shell is fixed; never reshape it to fit rooms

PARTS (each a separate, named object)
- WALLS_L01, FLOOR_L01, DOORS_L01 ... per level
- Furniture as separate objects in a Furniture collection

HOW: Level plans register exactly over each other. Doors and windows match the exterior openings. No doors to nowhere.

OUT OF SCOPE: materials, lighting, decoration

ACCEPTANCE CHECKS (measure every one)
1. Every door opening clears 0.9 x 2.1 m.
2. Walkways keep 0.9 m clear between furniture and walls.
3. Every furniture item rests on the floor (spatial_map).
4. Nothing intersects walls (mesh_audit pair overlaps).
5. Every object named, tagged with its source line, in its own collection; rerunning replaces only this script's objects.

REPORT
Each check as PASS / FAIL / NOT MEASURED with the measured value. Script path.
Front, side and top captures saved outside the repository. Anything the tools
could not measure, said once.
```
