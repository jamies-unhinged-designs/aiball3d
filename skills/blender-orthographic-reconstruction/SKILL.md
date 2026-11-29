---
name: blender-orthographic-reconstruction
description: Reconstruct props, buildings, vehicles, machinery and other 3D subjects from calibrated orthographic drawings using Reference Measurement, S7 script builds, scene assertions and verification tools.
---

# S2: Blender orthographic reconstruction

Use for props, furniture, containers, buildings, vehicles, machinery and other 3D subjects reconstructed from calibrated orthographic drawings on Blender 5.2 LTS or 5.3's main thread. Build on [Reference Measurement](../reference-measurement/SKILL.md), [S7 script build](../blender-script-build/SKILL.md), [S4 mesh QA](../blender-mesh-qa/SKILL.md), [`aiball3d/reference_measurement.py`](../../aiball3d/reference_measurement.py) and [`aiball3d/reference_assertions.py`](../../aiball3d/reference_assertions.py). Do not let the build script contradict the measured spec (fix the spec instead), invent hidden geometry as observed fact, or treat low scalar error as proof of whole-shape accuracy. Keep confidential references, scoring targets and generated `.blend`/image files outside Git.

Evidence basis: five trust-based orthographic reconstruction trials (`table`: mean scalar error 0.216%, coverage 5/6; `bottle`: 0.082%, 5/6; `house`: 0.203%, 6/6; `car`: 0.128%, 5/6; `boat`: 0.664%, 6/6), plus the runnable demonstration in [`examples/reference_assertion_demo.py`](../../examples/reference_assertion_demo.py) and automated verification tests. Those trial scores measure only matched scalar dimensions and coordinates; hidden topology, unmapped features and cross-section ambiguities remained separate failure modes addressed by the workflow below.

**Model first, check second.** Read [S9 hard-surface modelling](../hard-surface-modelling/SKILL.md) before this skill. The measurement and assertion workflow below supports the modelling; it does not replace it. Keep the measured spec light (overall dimensions and the landmarks that define the silhouette), keep using every view of the drawing for shapes, sections and details while scripting, build curved main bodies from cross-sections, finish the model (bevels, shading, simple materials), and compare captures with the sheet before treating passing numbers as done.

## 1. Identify views, orientations, scales and calibration

1. Inventory every panel in the drawing before taking measurements (use [image-cropping](../image-cropping/SKILL.md) to split multi-view sheets and crop high-res details while recovering original sheet pixels): record `id`, `kind` (`PROFILE`, `PLAN`, `FRONT`, `REAR` or other sheet label), `projection` (`orthographic`, `perspective` or `unknown`), sheet `location`, axis `orientation`, `length_source` and endpoint `evidence`. Never measure perspective panels as orthographic dimensions.
2. Establish the canonical left-handed reference frame from [Reference Measurement](../reference-measurement/SKILL.md): `overall.length = 1000` normalized units, origin `(0, 0, 0)` at rear/stern and baseline/ground on the centreline, `+X` toward front/bow, `+Y` toward right/starboard, and `+Z` upward. Convert to right-handed Blender world coordinates once at build/assertion time via `(+X, -Y, +Z)`.
3. Calibrate each orthographic view independently:
   - Views spanning overall length (`PROFILE`, `PLAN`) calibrate directly from the rear-to-front pixel or drawing-unit span (`length_source`).
   - End views (`FRONT`, `REAR`) must transfer scale explicitly through a shared dimension measured in an already calibrated view (for example, `length_source_front = length_source_plan * (width_px_front / width_px_plan)`), citing the transfer calculation in `views[].evidence`. If no shared dimension is measurable, leave `length_source: null` so uncalibrated source observations stay `null` with `no_length_calibration` and `unscaled_observation` warnings.
   - Use `owner_length_m` as the single physical scaling factor (`metres_per_normalized_unit = owner_length_m / 1000`). Competing metric annotations are observations, never secondary scale factors.

## 2. Build a cross-view landmark and feature table with provenance

1. Measure every visible bounding coordinate and component span across all calibrated views, converting pixel positions into signed distances from the canonical origin before recording `observations`.
2. Preserve source-view provenance on every observation: `id`, `target`, `value`, `unit` (`source`, `normalized` or `m`), `view`, `status`, `confidence` (`0..1` evidence judgement, not probability) and endpoint `evidence`.
3. Prevent missing-target coverage drops (which reduced `table`, `bottle` and `car` trial coverage to 5/6):
   - Whenever a feature has both a span and bounding positions (for example, a table leg's thickness `features.leg.width` and inner face `landmarks.front_leg_rear.x`, a bottle's neck span `features.neck.length` and transition `landmarks.neck_rear.x`, or a vehicle's cabin span `features.cabin.length` and roof break `landmarks.roof_rear.x`), record **both** the `landmarks.<name>.<axis>` coordinates and the `features.<name>.<dimension>` span in the spec.
   - Link feature spans to their bounding landmarks in `target_semantics` using `"endpoints": ["landmarks.<start>.<axis>", "landmarks.<end>.<axis>"]`. `build_spec` cross-checks `abs(end - start)` against the feature span and emits `endpoint_span_mismatch` or `endpoint_span_unverified` warnings when they disagree or remain incomplete.

## 3. Carry target semantics and canonical aliases into the spec

Orthographic sheets and downstream evaluators frequently name the same geometric quantity differently (for example, a door's horizontal extent along `X` called `features.door.width` vs `features.door.length`, `landmarks.top_underside.z` vs `landmarks.underside.z`, `landmarks.belt.z` vs `landmarks.body_top.z`, or station/beam synonyms). Declare optional `target_semantics` in `aiball3d.reference_observations` so [`aiball3d/reference_measurement.py`](../../aiball3d/reference_measurement.py) validates and carries them into `aiball3d.reference_spec`:

```json
"target_semantics": {
  "features.leg.width": {
    "kind": "span",
    "axis": "X",
    "description": "Fore-aft thickness of the front leg in profile",
    "aliases": ["features.front_leg.length"],
    "endpoints": ["landmarks.front_leg_rear.x", "landmarks.front_leg_front.x"]
  },
  "landmarks.top_underside.z": {
    "kind": "coordinate",
    "axis": "Z",
    "description": "Underside elevation of the tabletop slab",
    "aliases": ["landmarks.underside.z"]
  }
}
```

- `kind` is `"coordinate"`, `"span"` or `"overall"`; `axis` is `"X"`, `"Y"` or `"Z"`. Landmark axes and overall axes (`length -> X`, `width -> Y`, `height -> Z`) must match their target names.
- `aliases` must be valid target names (`overall.*`, `landmarks.*`, `features.*`) that do not collide with primary measurement keys or other aliases. [`aiball3d/reference_assertions.py`](../../aiball3d/reference_assertions.py) and `resolve_target(spec, target)` resolve both canonical targets and declared aliases automatically.

## 4. Distinguish observed, inferred, ambiguous and unsupported geometry

1. Use observation `status` honestly:
   - `"observed"`: directly measured from a calibrated orthographic view.
   - `"inferred"`: derived from symmetry, geometric closure or an explicit construction rule (with lower confidence and stated evidence).
   - `"ambiguous"`, `"unsupported"` or `"unresolved"`: value must be `null`. Use `"ambiguous"` when silhouettes permit multiple incompatible 3D interpretations, `"unsupported"` when the available views cannot determine the dimension, and `"unresolved"` when evidence has not yet been reconciled.
2. Record hidden-topology alternatives explicitly in `hidden_topology` whenever orthographic silhouettes do not uniquely determine 3D connectivity or interior structure:
   - **Car hidden wheel lesson:** in the `car` trial, scalar dimensions had 0.128% mean error, yet the reconstruction modeled four thin outer wheels (`|y| = 0.703..0.90 m`) from a vehicle prior while the hidden original used two full-width axle blocks (`y = -0.9..0.9 m`, `z = 0..0.55 m`) intersecting the body (`z = 0.30..1.00 m`). Always inspect `FRONT` and `REAR` silhouettes below the body baseline (`z < body_bottom`) across the full `Y` span before choosing separate outer wheels over a full-width lower block.
   - **Table leg lesson:** verify in `FRONT`/`REAR` and `PLAN` whether supports are four corner legs, two full-width trestle end panels, or recessed aprons before extruding.

```json
"hidden_topology": [
  {
    "id": "wheel_assembly",
    "feature": "underbody_wheels",
    "status": "inferred",
    "targets": ["features.wheel.width", "overall.width"],
    "selected_option": "four_split_outer_wheels",
    "rationale": "Provisional split-wheel build; inner underbody silhouette in front/rear view is occluded",
    "options": [
      {"id": "four_split_outer_wheels", "status": "inferred", "confidence": 0.55,
       "description": "Four separate outer wheels with open central underbody",
       "evidence": ["outer wheel faces visible at |y|=250 in front/rear; inner gap assumed from vehicle class"]},
      {"id": "full_width_axle_blocks", "status": "ambiguous", "confidence": 0.45,
       "description": "Two continuous full-width axle blocks spanning -Y to +Y",
       "evidence": ["front/rear lower silhouette could be a continuous axle block across y=-250..250"]}
    ]
  }
]
```

- Every non-observed or unselected `hidden_topology` entry emits a `hidden_topology_uncertainty` warning in the spec.
- If `selected_option` is `null` or `status` is `"ambiguous"`/`"unsupported"`, [`aiball3d/reference_assertions.py`](../../aiball3d/reference_assertions.py) returns `UNKNOWN` for affected targets instead of claiming `PASS`. When an `"inferred"`/`"observed"` option is selected for construction, its `hidden_topology` id is recorded in each affected target's assertion provenance and in `summarize_reference_verification(...)["uncertainty"]["hidden_topology"]`.

## 5. Reconcile cross-view conflicts without inventing certainty

Run `python -B -m aiball3d.reference_measurement /external/observations.json /external/spec.json` and inspect `conflicts`, `issues`, `warnings` and `hidden_topology`. Never average conflicting measurements or widen `tolerance` to hide a cross-view disagreement. First check for sign/mirroring errors in `FRONT`/`REAR` or mis-transferred end-view scales; if a genuine drawing conflict remains and construction requires a number, record a provisional selection in `choices` with an explicit `rationale`. Conflicting, provisional and issue-affected targets remain `UNKNOWN` in scene assertions.

## 6. Construct via S7 from the validated spec

Follow [S7](../blender-script-build/SKILL.md): build one deterministic `bpy` script that reads primary dimensions and coordinates from the validated `aiball3d.reference_spec` (or embeds its exact normalized constants), converts normalized units to Blender units once via `normalized * metres_per_normalized_unit / scene.unit_settings.scale_length`, tags every created mesh object with `aiball3d_source_script`, `aiball3d_source_function` and `aiball3d_source_line`, and executes inside `with guard("s2 build", checkpoint="none") as g:`. Choose primitive/extrusion, station-section lofting or Boolean recess construction according to the subject's geometry, keeping components separate or cleanly joined so multi-part contact can be audited.

## 7. Map named targets to scene geometry and verify

1. Supply **both** `landmarks` and `features` mappings to `assert_reference`, then summarize coverage with `summarize_reference_verification`:

```python
from aiball3d.reference_assertions import assert_reference, summarize_reference_verification

results = assert_reference(
    spec, objects, origin_world_bu=(0.0, 0.0, 0.0),
    tolerance={"absolute_normalized": 5.0, "relative": 0.02},
    landmarks={
        "landmarks.front_leg_rear.x": (front_leg_obj, 0),
        "landmarks.top_underside.z": {"object": top_obj, "bound": "min"},
    },
    features={
        "features.leg.width": {"object": front_leg_obj, "axis": "X"},
        "features.door.width": {"vertices": [(door_obj, 0), (door_obj, 1)], "axis": "X"},
    },
)
summary = summarize_reference_verification(spec, results, include_aliases=True)
```

   - `landmarks` accepts `(obj, vertex_index)` or bound selectors `{"object"|"objects": ..., "bound": "min"|"max"}` along the landmark's axis.
   - `features` accepts `{"object"|"objects": ..., "axis": "X"|"Y"|"Z"}` (world-axis span across base vertices of the component) or `{"vertices": [(obj, idx), ...], "axis": ...}` (span between explicit base vertices on one or more objects).
   - Never copy expected spec values into `actual`; when a measurement is unsupported or unmapped, leave it `UNKNOWN` and inspect `summary["coverage"]["unmapped_targets"]`.
2. Run complementary verification tools:
   - **T5 `scene_digest`**: confirm object inventory and source tags.
   - **T2 `mesh_audit`** ([S4](../blender-mesh-qa/SKILL.md)): check `counts`, `components`, `topology`, `orientation`, `degeneracy`, `symmetry` (`symmetry_axis="Y"` where applicable) and `interpenetration` across all multi-part objects (which catches wheel/body or component crossings such as those in the `car` trial).
   - **T11 `spatial_map`**: verify support contact, alignment and gaps between separate parts (for example, tabletop on legs, wheels on ground plane, cabin on hull/chassis) where supported.
   - **T8 `lines_scan` / `lines_scan_reference`**: compare closed convex or valid triangulated concave cross-sections (or explicit `contour_mode="full_span"|"contour_span"` multi-contour cuts) against independent calibrated S2 reference targets via `lines_scan_reference`, `compare_reference_sections(...)` or `assert_reference(..., features={...: {"kind": "section", ...}})`. When a station returns `UNKNOWN`, inspect its structured `diagnostic` (for example `vertex_or_edge_on_plane`, `multiple_disconnected_components`, or `self_intersecting_section`) rather than substituting self-measured model bounds.
   - **T3 `capture_scene_views`**: capture calibrated orthographic views into an external temporary directory when visual silhouette corroboration is needed.

## 8. Report coverage, unknowns and whole-shape limits

Always report: (1) view calibration and scale provenance, (2) `summary["coverage"]` (`passed_targets`, `failed_targets`, `unknown_targets`, `measured_non_scale_count`, `non_scale_targets`, `non_scale_coverage_ratio`, `unmapped_targets`), (3) `summary["uncertainty"]` (`conflicts`, `issues`, `inferred_targets`, `hidden_topology`, distinguishing `observed`, `inferred`, `ambiguous`, `unsupported` and `unresolved`), (4) T2/T11/T8/T3 findings (including `summary["section_comparisons"]` when section checks are run), and (5) remaining whole-shape limitations. Passing scalar or section assertions verify only the mapped base-mesh coordinates, spans and sampled stations; they never prove whole-shape accuracy, hidden interior topology, unmapped features or modifier-evaluated appearance.

