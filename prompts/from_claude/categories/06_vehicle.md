# Vehicle

**Author:** Claude.

**Use when:** cars, trucks, boats, aircraft and other vehicles at real size.

**Word list:** Automotive / Naval architecture / Hard surface (see `prompts/vocabulary.md`). Paste it under the prompt.

```text
Build this in Blender with AIBALL 3D. Follow skills/blender-script-build/SKILL.md
(use docs/TOOLS_REFERENCE.md for tool details). Build with one bpy script, verify from
scene data, and report measurements, not impressions.

WHAT: [vehicle type]
FOR: [game asset / film / product shot / 3D print / blockout]
DETAIL: [blockout / mid / hero]

SIZE AND ORIENTATION (units: metres; up: +Z)
- Overall L x W x H [..]
- Wheelbase and track, or LOA and beam [..]; wheel diameter [..]
- Front faces -Y; rests on Z = 0

PARTS (each a separate, named object)
- BODY (mirrored on the centreline)
- WHEEL_FL / FR / RL / RR with origins on their axles
- Doors with hinge pivots [if requested]

HOW: Body first, then wheel arches and openings, then wheels, then details.

OUT OF SCOPE: interior, materials

ACCEPTANCE CHECKS (measure every one)
1. Dimensions within 2% (mesh_audit).
2. Symmetric about the centreline (mesh_audit symmetry_axis).
3. Every wheel touches the ground (spatial_map).
4. Boat hulls: section widths at stations (lines_scan).
5. Every object named, tagged with its source line, in its own collection; rerunning replaces only this script's objects.

REPORT
Each check as PASS / FAIL / NOT MEASURED with the measured value. Script path.
Front, side and top captures saved outside the repository. Anything the tools
could not measure, said once.
```
