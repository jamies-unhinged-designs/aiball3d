# Build brief

**Author:** Claude.

Use for any build. Fill in the brackets and delete lines you don't need. For common kinds of job, the
ready-made prompts in `categories/` are this brief already filled in.

```text
Build this in Blender with AIBALL 3D. Follow skills/blender-script-build/SKILL.md
(use docs/TOOLS_REFERENCE.md for tool details). Build with one bpy script, verify from
scene data, and report measurements, not impressions.

WHAT: [object or scene, one sentence]
FOR: [game asset / film / product shot / 3D print / blockout / still image]
DETAIL: [blockout / mid / hero]

SIZE AND ORIENTATION
- Units: metres [or millimetres for small parts and prints]
- Overall size: [L x W x H], or "pick a believable size and state it before building"
- Front faces: [-Y]. Up: +Z. Resting on: Z = 0 [or on OBJECT]
- Origin: [base centre / hinge / axle / grid corner]

PARTS (each a separate, named object)
- [PART_Name]: [what it is, size or proportion]
- ...
Moving parts and their pivot axis: [none / list]
Genuinely symmetric parts: [mirror these]

MUST TOUCH / MUST CLEAR
- [subject] rests on [support]
- [A] keeps at least [N m] clear of [B]

OUT OF SCOPE
[materials, lighting, rendering, interiors, small detail, ... ]

ACCEPTANCE CHECKS (measure every one; see prompts/from_claude/checks.md)
1. Overall dimensions within [2]% of target.
2. Every "rests on" pair above measures zero gap with spatial_map.
3. mesh_audit reports no flipped normals, duplicate faces or unapplied scale [and no
   open edges on closed parts].
4. Every object is named, tagged with its source line, and inside the
   [NAME] collection; rerunning the script replaces only its own objects.
5. [your own]

REPORT
Each check as PASS / FAIL / NOT MEASURED with the measured value. Script path.
Front, side and top captures from capture_scene_views saved outside the repository.
Anything the tools could not measure, said once.
```
