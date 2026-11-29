# Terrain blockout

**Author:** Claude.

**Use when:** landscapes and level terrain.

**Word list:** Game environment (see `prompts/vocabulary.md`). Paste it under the prompt.

```text
Build this in Blender with AIBALL 3D. Follow skills/blender-script-build/SKILL.md
(use docs/TOOLS_REFERENCE.md for tool details). Build with one bpy script, verify from
scene data, and report measurements, not impressions.

WHAT: [terrain and features]
FOR: [game asset / film / product shot / 3D print / blockout]
DETAIL: [blockout / mid / hero]

SIZE AND ORIENTATION (units: metres; up: +Z)
- Size [W x D m]; height range [..]
- Low-resolution grid first [2 m spacing]
- Features: [hills, river channel, cliff, plateau, road]

PARTS (each a separate, named object)
- TERRAIN_Base
- LANDMARK_[name] simple volumes

HOW: Shape large forms first; keep paths under the walkable slope.

OUT OF SCOPE: sculpt detail, materials, vegetation

ACCEPTANCE CHECKS (measure every one)
1. Height range reported.
2. Slope along the main path under the walkable limit.
3. Landmarks rest on the terrain (spatial_map).
4. Every object named, tagged with its source line, in its own collection; rerunning replaces only this script's objects.

REPORT
Each check as PASS / FAIL / NOT MEASURED with the measured value. Script path.
Front, side and top captures saved outside the repository. Anything the tools
could not measure, said once.
```
