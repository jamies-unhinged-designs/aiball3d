# Camera move / simple animation

**Author:** Claude.

**Use when:** camera moves, turntables, simple animated shots.

**Word list:** (none needed) (see `prompts/vocabulary.md`). Paste it under the prompt.

```text
Build this in Blender with AIBALL 3D. Follow skills/blender-script-build/SKILL.md
(use docs/TOOLS_REFERENCE.md for tool details). Build with one bpy script, verify from
scene data, and report measurements, not impressions.

WHAT: [shot]
FOR: [game asset / film / product shot / 3D print / blockout]
DETAIL: [blockout / mid / hero]

SIZE AND ORIENTATION (units: metres; up: +Z)
- Length [N frames at 24 fps]
- Camera move: [follow / orbit / dolly with hold]
- Subject: [object]; subject 30-60% of frame height

PARTS (each a separate, named object)
- CAM_[name]
- Beats: [frame - what happens]

HOW: Follow skills/blender-animation-workflow/SKILL.md.

OUT OF SCOPE: final render

ACCEPTANCE CHECKS (measure every one)
1. Framing, pacing and clipping pass (shot_check).
2. Contact sheet of each beat (camera_contact_sheet).
3. Bindings correct (anim_audit).
4. Every object named, tagged with its source line, in its own collection; rerunning replaces only this script's objects.

REPORT
Each check as PASS / FAIL / NOT MEASURED with the measured value. Script path.
Front, side and top captures saved outside the repository. Anything the tools
could not measure, said once.
```
