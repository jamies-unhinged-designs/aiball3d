# Hard-surface machine / sci-fi object

**Author:** Claude.

**Use when:** machines, robots, sci-fi kit, industrial equipment.

**Word list:** Hard surface (see `prompts/vocabulary.md`). Paste it under the prompt.

```text
Build this in Blender with AIBALL 3D. Follow skills/blender-script-build/SKILL.md
(use docs/TOOLS_REFERENCE.md for tool details). Build with one bpy script, verify from
scene data, and report measurements, not impressions.

WHAT: [object and viewing distance]
FOR: [game asset / film / product shot / 3D print / blockout]
DETAIL: [blockout / mid / hero]

SIZE AND ORIENTATION (units: metres; up: +Z)
- Overall size [..]
- Viewing distance [..] (decides how much detail reads)

PARTS (each a separate, named object)
- Primary body
- Mounted parts: [brackets, flanges, pipes, panels]

HOW: Primary forms, then secondary forms (panel breakup, shut lines), then mounted parts, then greebles only where they read.

OUT OF SCOPE: materials

ACCEPTANCE CHECKS (measure every one)
1. Every mounted part touches its support (spatial_map).
2. No overlaps beyond deliberate mounting (mesh_audit).
3. Symmetric halves mirrored (mesh_audit symmetry_axis).
4. Every object named, tagged with its source line, in its own collection; rerunning replaces only this script's objects.

REPORT
Each check as PASS / FAIL / NOT MEASURED with the measured value. Script path.
Front, side and top captures saved outside the repository. Anything the tools
could not measure, said once.
```
