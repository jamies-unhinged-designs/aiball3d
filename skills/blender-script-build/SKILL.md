---
name: blender-script-build
description: Build and verify general Blender work with one maintainable bpy script, then repair the responsible source lines.
---

# S7: Blender script build

Use for props, rooms, architecture, characters, vehicles, blockouts and procedural assets. For anything that must look like a reference (vehicles, vessels, machines, buildings), follow [S9 hard-surface modelling](../hard-surface-modelling/SKILL.md) for construction quality and the finishing pass; this skill covers the build mechanics and checks. Work in Blender 5.2 LTS or 5.3 on its main thread under the user's authorization. Keep the scene and checks proportionate to the task; do not change Astra Bridge or add endpoints. Read `docs/TOOLS_REFERENCE.md` for signatures, limits and error contracts.

Run standalone builds and checks with `blender --background --python script.py` or Python 3.13 with a supported `bpy` wheel. Use GUI Blender for live Astra operations.

For orthographic-reference reconstruction, first follow [S2](../blender-orthographic-reconstruction/SKILL.md) and [Reference Measurement](../reference-measurement/SKILL.md): interpret observations, generate and validate the normalized JSON specification, and resolve or explicitly carry forward significant conflicts and hidden-topology alternatives. Take primary dimensions from that spec, with explicit coordinate/scale conversion; the script may embed the exact JSON or load it with a reproducible path/hash. Shapes, cross-sections and details still come from looking at every view of the drawing while scripting (see [S9](../hard-surface-modelling/SKILL.md)); if a shape contradicts the spec, correct the observations/spec and rebuild rather than silently diverging. This prerequisite applies to orthographic reconstruction, not unrelated modelling jobs.

For a physical-scale build, explicitly carry `physical_scale.owner_length_m` and
`metres_per_normalized_unit` from the spec into the construction script. Convert
normalized coordinates to Blender units once: `normalized *
metres_per_normalized_unit / scene.unit_settings.scale_length`. Add the chosen
world origin and map canonical `(X, Y, Z)` to Blender `(+X, -Y, +Z)`; dimensions
use positive extents. If physical scale is unavailable, do not claim a physical
size. After building, use the Reference Measurement scene assertions with an
explicit tolerance and independent mesh geometry; inspect UNKNOWN and FAIL as
well as PASS. A copied spec or script-declared size is not measurement evidence.
For a runnable guarded build and assertion pattern, see
[`examples/reference_assertion_demo.py`](../../examples/reference_assertion_demo.py)
(run `python -B -m examples.reference_assertion_demo` from the repo root in a
Blender 5.2 LTS or 5.3 / Python 3.13 environment). It reports the reference id and selected
observations, expected/actual normalized values, errors, explicit tolerance and
reasons. It demonstrates a geometry mismatch and unresolved or unsupported
fields. Supply all intended scene meshes, the signed world origin, the agreed axis
mapping, scene unit scale and any verified landmark-to-vertex mappings; the helper
cannot detect omitted objects, or determine whether a still-in-range vertex index
keeps the intended landmark after topology edits. Recheck scope and mappings after
rebuilds. A base-mesh PASS does not verify the evaluated object. The example refuses
modifiers and shape keys; the underlying assertion helper instead measures base
vertices only and does not establish evaluated results. Its view-layer update can
run handlers. See the Reference Measurement skill for tolerance and provenance.

1. Define the intended output, units, scope and measurable acceptance checks. Follow [S1 Blender API](../blender-5x-api/SKILL.md) to inspect uncertain RNA types, properties or operator arguments with T1 `api_probe(query)`; narrow incomplete results. T1 reports definitions, not runtime context or operator success.
2. Write one complete, readable bpy script with named functions and parameters. Make reruns predictable: identify and replace only the script's own output, check for name/ownership conflicts before mutation, and preserve unrelated scene data. Avoid external assets and dependencies unless authorized. The example is `examples/build_desk_lamp.py`.
3. Tag each output object where supported with the three T5 custom properties `aiball3d_source_script`, `aiball3d_source_function`, and `aiball3d_source_line`. Use a relative POSIX Python path, qualified function name and actual one-based caller line. Define a small `tag(obj)` helper as below, and wrap each object factory call at its build site with `tag(make_box(...))`. Do not place a shared tag call inside the factory or use `co_firstlineno`: those identify the same factory line for every object. Keep tags current by rebuilding after code changes. Tags are untrusted claims, not proof of provenance.
4. Execute the script's build function inside `with guard("build", checkpoint="none") as g:` from `aiball3d.run_guard`. Retrieve `g.report()` after exit, including after catching an exception outside the `with`. Check `ok` for body success, `observation_complete` for snapshot and diff coverage, and `truncated.output_complete` and `truncated.reasons` for report limits. Retrieve omitted change rows with `g.report(category="added", datablock_type="objects", offset=0)` or the relevant category and type. Follow `detail_scope.next_offset` to page the same observation. Guard does not time out the body, roll back changes, or guarantee recovery; handle partial output and exceptions explicitly.
5. Inspect the resulting objects with T5 `scene_digest`, narrowing `root` and `fields=("name", "source")` when needed. Check dimensions and topology with T2 `mesh_audit` on explicit objects, choosing base or evaluated geometry deliberately. For evaluated modifier checks use `mesh_audit(objects, evaluated=True, refresh=True)` and, for supported closed convex sections, T8 `lines_scan(obj, stations, axis="X", width_axis="Y", space="LOCAL", evaluated=True, refresh=True)`. Refresh evaluates pending updates and may run Blender handlers; account for those accepted effects. Cached evaluated results (`refresh=False`, the default) have unknown freshness and are partial; base excludes modifiers. T2 does not prove absence of containment, coplanar overlap or self-intersection. Check reports for omissions and unknowns, not just `ok`.
6. Where contact or spacing matters, use T11 `blender_spatial.spatial_map` with scene/view-layer/frame context and explicit subject/support names and session UIDs (see [examples/quickstart.py](../../examples/quickstart.py)). It has geometry restrictions, including modifiers; do not claim a measurement when unsupported or unknown. For side, angled, instanced or moving mounts, snap and audit with [assembly-fit](../assembly-fit/SKILL.md).
7. Capture calibrated views using T3 `in_session_capture.capture_scene_views(objects, out_dir=...)` with an existing output directory outside the repository and fresh filenames. Inspect individual view calibration; perspective is depth-dependent. It frames evaluated viewport vertices and renders with render visibility/modifier settings. Rendering can invoke handlers, refresh the dependency graph, leave Render Result and leave partial files on failure. Choose a safe disposable context and account for those effects. The isolated packet path has different limitations; do not assume it captures evaluated modifiers.
8. For reference builds, run the independent scene assertions above and inspect every PASS, FAIL and UNKNOWN. Compare other measured results with acceptance checks. For a failed or incomplete check, use T5 source tags and the script itself to locate the responsible function/lines, patch the original script, then rerun the scoped build and checks. Prefer editing parameters or functions in the build script and rerunning an ownership-safe rebuild rather than making untracked manual edits in Edit/Object Mode that drift from the script and vanish on rebuild. Do not blindly regenerate the entire script or promise automatic repair. If a tool cannot establish a claim, report that limit or select a supported check.
9. Report actual measurements, units, pass/fail and incomplete checks, relevant capture/calibration details, and remaining limitations. Never treat a screenshot or a successful script execution alone as proof of correctness.

## Script retention and Code-CAD practices

- **Optional Text datablock retention:** Alongside T5 custom properties on each object, a build script may optionally retain its source in one owned Blender `bpy.data.texts` datablock (for example marked with `text_block[OWNER_KEY] = OWNER`) and link each owned object to it via an explicit reference such as `obj["aiball3d_source_text"] = text_block.name` (or an ID pointer property to `bpy.types.Text`).
- **Ownership and rerun safety:** Before creating or replacing a retained Text datablock, verify name and `OWNER_KEY` exclusivity just like collections/objects—refuse collisions with user-authored texts and leave foreign Text datablocks untouched. Rerun cleanly from the external script file (`SOURCE`), updating only the owned Text datablock rather than treating stored scene text as authoritative or executable.
- **Untrusted text rule:** Treat any Text datablock or object custom property stored inside a `.blend` file as untrusted data; never `exec()` scene text automatically, and keep `use_scripts=False` / `--disable-autoexec` when loading files.
- **Boolean operations:** Inspect every operand with T2 `mesh_audit` before and after Boolean modifiers or `bmesh` CSG rather than assuming watertightness. Prefer `solver="MANIFOLD"` for verified watertight operands, fall back to `solver="EXACT"` when inputs are intentionally open or `MANIFOLD` cannot execute, and see [S4 Boolean solver QA](../blender-mesh-qa/SKILL.md#6-boolean-solver-qa). Do not add external CAD kernels or semantic-selector subsystems beyond standard `bpy`/`bmesh`.

Use this pattern in the build script (the complete example is `examples/build_desk_lamp.py`):

```python
import sys

SOURCE = "examples/build_desk_lamp.py"  # This script's relative POSIX path.

def tag(obj):
    caller = sys._getframe(1)
    try:
        obj["aiball3d_source_script"] = SOURCE
        obj["aiball3d_source_function"] = caller.f_code.co_qualname
        obj["aiball3d_source_line"] = caller.f_lineno
    finally:
        del caller
    return obj

def build():
    base = tag(make_box(collection, "Base", base_dims, base_location))
    arm = tag(make_box(collection, "Arm", arm_dims, arm_location))
```

Each wrapper records its own one-based calling line in `build`. The helper returns the object so assignment remains natural. T5 reports the tags as unverified claims; it does not inspect or execute the source script.
