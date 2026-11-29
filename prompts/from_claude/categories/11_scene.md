# Scene / diorama

**Author:** Claude.

**Use when:** small environments, dioramas, set layouts.

**Word list:** Whatever the scene contains (see `prompts/vocabulary.md`). Paste it under the prompt.

```text
Build this in Blender with AIBALL 3D. Follow skills/blender-script-build/SKILL.md
(use docs/TOOLS_REFERENCE.md for tool details). Build with one bpy script, verify from
scene data, and report measurements, not impressions.

WHAT: [scene]
FOR: [game asset / film / product shot / 3D print / blockout]
DETAIL: [blockout / mid / hero]

SIZE AND ORIENTATION (units: metres; up: +Z)
- Area [W x D m]
- Planned camera: [position or 'none yet']

PARTS (each a separate, named object)
- Ground
- Structures: [..]
- Props: [..]
- Guides

HOW: Ground first, then large forms, then props. Keep foreground, midground and background readable.

OUT OF SCOPE: lighting, materials, render

ACCEPTANCE CHECKS (measure every one)
1. Every prop that should rest on something measures zero gap (spatial_map per pair).
2. No unintended overlaps (mesh_audit).
3. Captures from the planned camera (capture_scene_views).
4. Every object named, tagged with its source line, in its own collection; rerunning replaces only this script's objects.

REPORT
Each check as PASS / FAIL / NOT MEASURED with the measured value. Script path.
Front, side and top captures saved outside the repository. Anything the tools
could not measure, said once.
```
