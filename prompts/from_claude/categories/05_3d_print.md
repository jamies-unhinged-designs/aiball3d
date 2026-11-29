# 3D-print part

**Author:** Claude.

**Use when:** parts for FDM or resin printing.

**Word list:** Mechanical (see `prompts/vocabulary.md`). Paste it under the prompt.

```text
Build this in Blender with AIBALL 3D. Follow skills/blender-script-build/SKILL.md
(use docs/TOOLS_REFERENCE.md for tool details). Build with one bpy script, verify from
scene data, and report measurements, not impressions.

WHAT: [part, printer type FDM / resin]
FOR: [game asset / film / product shot / 3D print / blockout]
DETAIL: [blockout / mid / hero]

SIZE AND ORIENTATION (units: millimetres; up: +Z)
- Size [..mm]; minimum wall [2 mm FDM / 1 mm resin]; minimum feature [1 mm]
- Clearance between moving parts [0.3 mm]
- Flat face on the build plate at Z = 0

PARTS (each a separate, named object)
- One closed manifold mesh per printed part: [list]

HOW: Booleans with the MANIFOLD solver (skills/blender-mesh-qa/SKILL.md).

OUT OF SCOPE: supports, slicing, materials

ACCEPTANCE CHECKS (measure every one)
1. mesh_audit with allow_boundary=False passes on every part (no open edges, consistent normals).
2. Dimensions within 0.2 mm.
3. Moving-part clearance measured and at least the stated value.
4. Every object named, tagged with its source line, in its own collection; rerunning replaces only this script's objects.

REPORT
Each check as PASS / FAIL / NOT MEASURED with the measured value. Script path.
Front, side and top captures saved outside the repository. Anything the tools
could not measure, said once.
```
