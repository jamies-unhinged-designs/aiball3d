# Game greybox / modular kit

**Author:** Claude.

**Use when:** level blockouts and snap-together kits.

**Word list:** Game environment (see `prompts/vocabulary.md`). Paste it under the prompt.

```text
Build this in Blender with AIBALL 3D. Follow skills/blender-script-build/SKILL.md
(use docs/TOOLS_REFERENCE.md for tool details). Build with one bpy script, verify from
scene data, and report measurements, not impressions.

WHAT: [environment type]
FOR: [game asset / film / product shot / 3D print / blockout]
DETAIL: [blockout / mid / hero]

SIZE AND ORIENTATION (units: metres; up: +Z)
- Grid [4 m]; pivot on the grid corner at floor level; sizes exact multiples of the grid
- Player metrics from vocabulary.md (edit)

PARTS (each a separate, named object)
- Wall, corner, wall with door, wall with window, floor, ceiling, stair (one storey), ramp, railing, column
- UCX_<piece>_01 box collision proxy for each

HOW: Then assemble a 20 x 20 m test room from linked duplicates.

OUT OF SCOPE: materials, lighting

ACCEPTANCE CHECKS (measure every one)
1. Pieces snap with zero gap and no overlap (spatial_map, mesh_audit).
2. Doorways and stairs meet the player metrics.
3. Every object named, tagged with its source line, in its own collection; rerunning replaces only this script's objects.

REPORT
Each check as PASS / FAIL / NOT MEASURED with the measured value. Script path.
Front, side and top captures saved outside the repository. Anything the tools
could not measure, said once.
```
