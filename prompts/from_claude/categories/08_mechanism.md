# Mechanism / moving assembly

**Author:** Claude.

**Use when:** hinges, hatches, cranes, landing gear, linkages.

**Word list:** Mechanical (see `prompts/vocabulary.md`). Paste it under the prompt.

```text
Build this in Blender with AIBALL 3D. Follow skills/blender-script-build/SKILL.md
(use docs/TOOLS_REFERENCE.md for tool details). Build with one bpy script, verify from
scene data, and report measurements, not impressions.

WHAT: [mechanism]
FOR: [game asset / film / product shot / 3D print / blockout]
DETAIL: [blockout / mid / hero]

SIZE AND ORIENTATION (units: metres; up: +Z)
- Each moving part with its pivot axis and range, e.g. hatch 0-110 deg about its rear edge
- Origins exactly on pivots; parent chain [..]

PARTS (each a separate, named object)
- [list parts in the chain]

HOW: Animate one full range-of-motion cycle (skills/blender-animation-workflow/SKILL.md).

OUT OF SCOPE: materials, physics simulation

ACCEPTANCE CHECKS (measure every one)
1. Every Action and slot bound (anim_audit).
2. Attached parts stay attached and nothing drifts (motion_check).
3. Captures at both ends of travel (capture_scene_views).
4. Every object named, tagged with its source line, in its own collection; rerunning replaces only this script's objects.

REPORT
Each check as PASS / FAIL / NOT MEASURED with the measured value. Script path.
Front, side and top captures saved outside the repository. Anything the tools
could not measure, said once.
```
