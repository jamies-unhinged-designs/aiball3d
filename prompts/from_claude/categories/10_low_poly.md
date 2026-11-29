# Low-poly game asset

**Author:** Claude.

**Use when:** stylised or mobile game assets with a polygon budget.

**Word list:** Game environment, Hard surface (see `prompts/vocabulary.md`). Paste it under the prompt.

```text
Build this in Blender with AIBALL 3D. Follow skills/blender-script-build/SKILL.md
(use docs/TOOLS_REFERENCE.md for tool details). Build with one bpy script, verify from
scene data, and report measurements, not impressions.

WHAT: [asset, style]
FOR: [game asset / film / product shot / 3D print / blockout]
DETAIL: [blockout / mid / hero]

SIZE AND ORIENTATION (units: metres; up: +Z)
- Triangle budget [500 / 2,000 / 10,000]
- Pivot at base centre; real-world scale

PARTS (each a separate, named object)
- [list parts]

HOW: Readable silhouette at play distance. No hidden interior faces (the tools can't prove their absence, so build without them).

OUT OF SCOPE: texturing, LODs

ACCEPTANCE CHECKS (measure every one)
1. Triangle count within budget, counted from the mesh after triangulation.
2. Clean mesh (mesh_audit).
3. Rests on Z = 0 (spatial_map).
4. Every object named, tagged with its source line, in its own collection; rerunning replaces only this script's objects.

REPORT
Each check as PASS / FAIL / NOT MEASURED with the measured value. Script path.
Front, side and top captures saved outside the repository. Anything the tools
could not measure, said once.
```
