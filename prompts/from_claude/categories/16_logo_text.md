# Logo / 3D text

**Author:** Claude.

**Use when:** 3D titles, logos and signage.

**Word list:** (none needed) (see `prompts/vocabulary.md`). Paste it under the prompt.

```text
Build this in Blender with AIBALL 3D. Follow skills/blender-script-build/SKILL.md
(use docs/TOOLS_REFERENCE.md for tool details). Build with one bpy script, verify from
scene data, and report measurements, not impressions.

WHAT: [text or logo, font]
FOR: [game asset / film / product shot / 3D print / blockout]
DETAIL: [blockout / mid / hero]

SIZE AND ORIENTATION (units: metres; up: +Z)
- Height [..]; extrude depth [..]; bevel [..]
- Standing on Z = 0

PARTS (each a separate, named object)
- One object per letter or element on a common baseline

HOW: Convert to mesh at the end.

OUT OF SCOPE: animation, materials

ACCEPTANCE CHECKS (measure every one)
1. Overall dimensions reported (mesh_audit).
2. Even spacing between letters.
3. Clean mesh after conversion (mesh_audit).
4. Every object named, tagged with its source line, in its own collection; rerunning replaces only this script's objects.

REPORT
Each check as PASS / FAIL / NOT MEASURED with the measured value. Script path.
Front, side and top captures saved outside the repository. Anything the tools
could not measure, said once.
```
