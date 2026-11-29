# Rig an existing character

**Author:** Claude.

**Use when:** adding a rig to a character you already have.

**Word list:** (none needed) (see `prompts/vocabulary.md`). Paste it under the prompt.

```text
Build this in Blender with AIBALL 3D. Follow skills/blender-script-build/SKILL.md
(use docs/TOOLS_REFERENCE.md for tool details). Build with one bpy script, verify from
scene data, and report measurements, not impressions.

WHAT: [character]
FOR: [game asset / film / product shot / 3D print / blockout]
DETAIL: [blockout / mid / hero]

SIZE AND ORIENTATION (units: metres; up: +Z)
- Rest pose [A-pose / T-pose]
- Allowed route: [Rigify / installed MPFB / manual Mixamo]

PARTS (each a separate, named object)
- Armature, weighted mesh, test Action

HOW: Follow skills/blender-character-rigging/SKILL.md.

OUT OF SCOPE: facial rigging, sculpting

ACCEPTANCE CHECKS (measure every one)
1. Test Action plays bound (anim_audit).
2. Weights cover the whole mesh.
3. Rig size limits reported (motion_check dependency cap).
4. Every object named, tagged with its source line, in its own collection; rerunning replaces only this script's objects.

REPORT
Each check as PASS / FAIL / NOT MEASURED with the measured value. Script path.
Front, side and top captures saved outside the repository. Anything the tools
could not measure, said once.
```
