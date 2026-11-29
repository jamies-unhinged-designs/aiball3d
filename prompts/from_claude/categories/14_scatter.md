# Scatter / array layout

**Author:** Claude.

**Use when:** trees, rocks, crates, lights or any repeated item over an area.

**Word list:** (match the items) (see `prompts/vocabulary.md`). Paste it under the prompt.

```text
Build this in Blender with AIBALL 3D. Follow skills/blender-script-build/SKILL.md
(use docs/TOOLS_REFERENCE.md for tool details). Build with one bpy script, verify from
scene data, and report measurements, not impressions.

WHAT: [items and area]
FOR: [game asset / film / product shot / 3D print / blockout]
DETAIL: [blockout / mid / hero]

SIZE AND ORIENTATION (units: metres; up: +Z)
- Count or density [..]; minimum spacing [..]
- Keep-clear zones: [paths, walls]
- Fixed random seed [42] so reruns match

PARTS (each a separate, named object)
- SCATTER_[item] collection of instances

HOW: Place items by raycast onto the surface.

OUT OF SCOPE: materials

ACCEPTANCE CHECKS (measure every one)
1. Final count reported.
2. Minimum spacing measured.
3. A sample of items rests on the surface (spatial_map).
4. No item inside a keep-clear zone.
5. Every object named, tagged with its source line, in its own collection; rerunning replaces only this script's objects.

REPORT
Each check as PASS / FAIL / NOT MEASURED with the measured value. Script path.
Front, side and top captures saved outside the repository. Anything the tools
could not measure, said once.
```
