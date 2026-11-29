# AIBALL 3D tool reference

Detailed API, limits and test commands for each tool; start at [README](../README.md).

## Setup and use

### Live bridge startup and recovery

`astra_status` checks the current connection, mode, explicit lock and effective permissions. `astra_recover` takes no arguments and is exposed when the stdio adapter is configured with `--enable-recovery <Blender executable>`. It returns `recovery: "reused"` for a verified bridge or `recovery: "launched"` after starting GUI Blender and verifying the bridge. A running Blender with no responding bridge is left alone. Call `astra_status` again before issuing any mutations.

The add-on's **Hands-free (trusted machine)** preference defaults to off. When enabled it starts the bridge on the saved loopback port at GUI startup and after file loads, with port conflicts shown in Blender's status bar. A recovered session starts locked unless Hands-free and YOLO are both saved. **Lock Bridge** remains in force across loads in the current session, and Ask resets its switches on load as usual. The unlocked combination displays **`AIBALL 3D: YOLO (hands-free)`** and lets connected local clients execute Python with the user's full privileges.

`client_slots_full` means all four bridge slots are occupied. Close an unused MCP client or wait up to 30 seconds for an idle connection to expire, then retry `astra_status`.

For a fresh empty scene, follow the [Astra operations scene-safety steps](../skills/astra-operations/SKILL.md#protect-the-open-scene-before-starting-new-work). Verify any needed backup before scheduling `bpy.ops.wm.read_homefile(use_factory_startup=True, use_empty=True)` in a one-shot Blender timer. If the bridge stops replying, wait, check the Blender window and `astra_status`, and inspect the actual file and scene when it returns. Use **Start Bridge** if the window responds and the bridge is stopped. A timed-out load has an unknown outcome. Keep the verified copy and report it if Blender remains frozen.

### GLB export after a file load

After checking bridge status and the loaded scene, select a live Blender window containing a 3D View. The timer context may lack an active object or a window. Scope the override to the exporter call and use your approved output path.

```python
view = next((
    (window, area, region)
    for window in bpy.context.window_manager.windows
    for area in window.screen.areas if area.type == 'VIEW_3D'
    for region in area.regions if region.type == 'WINDOW'
), None)
if view is None:
    raise RuntimeError('Open a 3D View in Blender before exporting GLB')
window, area, region = view
with bpy.context.temp_override(window=window, area=area, region=region):
    result = bpy.ops.export_scene.gltf(filepath=str(export_path), export_format='GLB')
if result != {'FINISHED'}:
    raise RuntimeError('GLB export did not finish')
```

The pure-Python **T11 Step 1a spatial-map engine** is included at [`aiball3d/spatial/`](../aiball3d/spatial/). It requires Python 3.13 (or 3.10+ for the pure spatial core) and the standard library only. The separately gated [Step 1b Blender adapter](../aiball3d/blender_spatial.py) handles Blender 5.2 LTS / 5.3 scene extraction and ray casting.

The direct callable is `from aiball3d.spatial import WorldMesh, spatial_map`. It takes validated request/context, one subject and its intended support as world-space meshes, plus an injected support caster, unit settings and optional monotonic budget start time. It returns a capped 3,072-byte `aiball3d.spatial_map/1` JSON string. The core cannot verify that an injected caster represents the intended support; Blender extraction/BVH casting belongs to Step 1b. No auto-repair or scene modification occurs.

T1 **api_probe** is a read-only metadata library callable (Blender 5.2 LTS / 5.3, main thread):

```python
from aiball3d.api_probe import api_probe
result = api_probe("bpy.types.NodesModifier")
result = api_probe("bpy.types.Object.location")
result = api_probe("bpy.ops.mesh.primitive_cube_add")
result = api_probe("bpy.ops.mesh.primitive_cube_add.align")
result = api_probe("exists: bpy.types.Action.fcurves")
result = api_probe("mod-inputs: Cube/GeometryNodes")  # exact scene object/modifier names
```

The interface is `api_probe(query, *, registered_by=None, max_items=8,
enum_limit=8, budget_s=0.05)`. Reports use `blenderbot.result/0`, deterministic
compact JSON, and a hard **2,048 UTF-8 byte cap**. `truncated.complete` covers the
requested metadata scope; `shown`, `total`, and sorted `reasons` explain row,
enum, text, array, scan, byte or budget omissions. `total=null` means the total
could not be established within the scan bound. Narrow to a property/argument
for detail. `ok=true` can accompany incomplete metadata. `elapsed_s=null` keeps
identical queries byte-for-byte deterministic; measure wall time at the caller.

RNA properties/arguments report definition types, definition defaults, static
enum identifiers, definition read-only flags and descriptions of at most 120
characters. These are not instance values or context-dependent writability
guarantees. Pointer/collection defaults are `null` with
`default_kind="not_applicable"`; unavailable dynamic enum metadata is explicit.
Empty enum identifiers (UI separators/headings) are excluded. `exists:` covers
RNA types, their properties/functions, and operators/arguments. Other Python
namespaces and deeper traversal return errors. RNA function existence is
supported; function signature inspection is deferred.

`mod-inputs:` reports **node-group input interface metadata only**: socket
identifiers, names, socket types and descriptions, plus object/group session
UIDs. It does not read modifier values, input defaults or attribute bindings,
evaluate nodes or refresh the graph. In Blender 5.2 LTS and 5.3,
`modifier.properties.inputs` is a `GeometryNodesInterfaceInputs` structure, not an
iterable; this slice reads `node_group.interface.items_tree`. Input order
follows that interface; outputs and panels are excluded. Names containing `/`
or ambiguous whitespace are unsupported. Other names are literal untrusted data,
never Python expressions.

Limits: `max_items` 0–64, `enum_limit` 0–8, `budget_s` 0–2 seconds; at most 256
items scanned per metadata collection, 16 array-default elements and no
recursion. Query strings are at most 512 characters, API paths 256, and names
or identifiers 128. Budgets are cooperative and cannot preempt an individual Blender
read. Type/property rows are sorted by identifier within the bounded scan.
`list: Operator` / `registered_by` return `unsupported_query`; registration
provenance cannot be established reliably in this slice. There are no operator
poll/invoke/execute calls, scene changes, files, network, execution strings,
repairs or new MCP endpoint. [S1 Blender API](../skills/blender-5x-api/SKILL.md)
explains how to use these results before writing or patching scripts.

The exact-path [_compat.py](../aiball3d/_compat.py) table covers just three
verified removals/renames: `Action.fcurves`, `Action.groups` and
`Brush.sculpt_tool`, alongside the centralized supported version contract
(`SUPPORTED = frozenset({(5, 2), (5, 3)})`, Python 3.13). Entries cite the [official Blender 5.0 API release notes](https://developer.blender.org/docs/release_notes/5.0/python_api/)
and upstream commit IDs; tests verify old paths absent and targets present in
both 5.2.4 and 5.3.0. Action migration requires the appropriate slot/channelbag,
not a direct rename. Unknown missing paths return null hints, versions and
replacements.

T1 has 17 pure tests and 20 Blender tests, including an explicit 30-query
acceptance fixture (unsupported examples assert honest errors). In the temporary
official `bpy` environment run `python -B tests/blender_api_probe.py` through
`tests/blender_no_network.py` with external process limits, as for T2/T4/T5/T11.
Cloud fixtures verify handler/state preservation, no operator/property callbacks,
bounded JSON, determinism and the Appendix C 50 ms single-type target; they do
not establish the Windows GUI/Astra call path.

T9 **node_modifier_dump** inspects one object or one node tree on Blender
5.2 LTS / 5.3's main thread, without refreshing or evaluating the dependency graph:

```python
from aiball3d.node_modifier_dump import node_modifier_dump, compare_node_modifier_dumps
before = node_modifier_dump('material', 'Material')
# After an intentional edit by the caller:
after = node_modifier_dump('material', 'Material')
changes = compare_node_modifier_dumps(before, after)
object_report = node_modifier_dump('object', 'Cube')
group_report = node_modifier_dump('group', 'Geometry Nodes')
compositor_report = node_modifier_dump('compositor')
node_report = node_modifier_dump('group', 'Geometry Nodes', node='Transform Geometry')
modifier_report = node_modifier_dump('object', 'Cube', modifier='Bevel')
```

`kind` is `object`, `group`, `material`, or `compositor`; names are exact,
literal Blender names, never code. Object reports preserve modifier order and
inspect their supported RNA settings and Geometry Nodes inputs. Tree reports
cover nodes, supported socket values, links, interface identifiers, names,
directions, types and supported defaults; nested groups are visited once.
Links are four-element `[from_node, from_socket_identifier, to_node,
to_socket_identifier]` arrays (the unambiguous equivalent of `a.out→b.in`).
Node values use `i:` or `o:` followed by Blender's socket identifier. Non-default
values are compared with the RNA definition default, which can differ from a
node's initial value. Node and link order is deterministic; modifier order is
preserved. For Geometry Nodes in Blender 5.2 LTS / 5.3, input interface identifiers
address `modifier.properties.inputs.get(identifier)`; supported values and the raw
`type`, `attribute_name` and `layer_name` fields are read from the resulting
IDPropertyGroup. Geometry sockets have no modifier value.

Optional `node=` selects one exact node in the requested group, material tree,
or current compositor. Its `data.scope.node` declares coverage of that node's
settings, socket values and nested-group name only: links, interface, other
nodes and nested-group interiors are outside this scope and are absent from
the report. Optional `modifier=` selects one exact modifier of an object;
`data.scope.modifier` excludes other modifiers and stack position. These
selectors use direct lookup, accept 1–128 characters and cannot be combined
or used with an incompatible `kind`. Missing targets fail explicitly with
`node_not_found` or `modifier_not_found`. Existing calls retain their full
object/tree scope. A targeted complete report certifies only its declared
scope, even when the full report is incomplete. Inspect different nodes or
modifiers in separate calls to stay within the unchanged budgets.

Rotation socket values are three XYZ Euler angles in radians. Matrix values,
when stored, retain their representation: a flat 16-number storage array or
four rows of four numbers (`mathutils.Matrix`). Every component must be a
finite number; malformed shapes and non-finite values are explicit incomplete
observations without hashes. Official Blender 5.2.4 and 5.3.0 Matrix sockets and
interface sockets expose no RNA default, and a fresh Matrix modifier input has
no stored `value`. These cases report `{"status":"no_default"}`; no identity
matrix or evaluated value is inferred. Evaluated/linked socket results are outside scope.

Unlinked `__extend__` sockets with the exact RNA type `NodeSocketVirtual` and
no RNA `default_value` are editor extension placeholders in 5.2 LTS and 5.3;
they contribute no socket value and do not make reports incomplete. Nodes,
interface entries and links are still inspected. Linked virtual sockets and
other custom sockets remain explicitly unsupported.

Common non-null RNA pointers and Geometry Nodes inputs/defaults referencing
Objects, Collections, Materials or Images report only `{"type":...,"name":...}`.
Datablocks are never recursively serialized, loaded or identified by memory
addresses; their interiors and linked-library provenance are outside scope.
Names identify references descriptively, so a reference rename is observable;
same-type, same-name references are indistinguishable. Enum flag settings use
sorted lists and omit RNA defaults as other settings do. Empty RNA collections
have no entries to expand; nonempty collections remain unsupported. Bevel's
`custom_profile` reports `{"status":"inactive"}` while `profile_type != 'CUSTOM'`;
an active custom profile remains explicitly unsupported.

Reports are `blenderbot.result/0` compact deterministic JSON with a hard
2,048-byte UTF-8 cap. `truncated.complete` describes the requested scope and
`truncated.reasons` lists omissions. A SHA-256 `hash` covers canonical `data`
only when complete; incomplete or failed reports have `hash=null`. The pure
comparison helper requires complete reports with valid content hashes and
returns paths, before/after values, and node/tree or modifier names when
available. Compare matching scopes for before/after checks; differing scopes
appear as data changes rather than proving a scene edit. Comparing separate
inspections does not establish execution history.

This scope excludes node-editor layout, descriptions, custom properties,
Python-added properties and graph evaluation. Unsupported non-null pointers,
nonempty collections, custom nodes, interface panels and unavailable values make reports
incomplete. Non-primitive sockets and properties are not generally expanded;
material assignments are not followed from objects, so inspect each material
separately. Interface panels are not traversed as relationships. Pointers outside
the four supported datablock types remain unsupported. Custom socket and add-on behavior
is not a general-purpose introspection target. At most eight trees and 128
aggregate rows are visited; individual collections are scanned up to 128,
arrays up to 16 elements and strings up to 128 characters. `budget_s` is
0–2 seconds (default 0.2), cooperative rather than preemptive. Reaching any
limit is explicit; narrow the selection and inspect again. Names and descriptions
are untrusted scene data. There are no operators, graph refreshes, writes,
network calls, repairs, Bridge changes or new MCP endpoints.

Run pure tests using the standard suite above. Run the Blender fixtures in a
Python 3.13 environment with official `bpy==5.2.4` or `bpy==5.3.0`, using the
same network-denying launcher and process limits as T2:

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 prlimit --as=8589934592 --cpu=180 --fsize=8388608 --core=0 --nofile=256 -- timeout --kill-after=5s 240s python3.13 -S -B tests/blender_no_network.py /path/to/bpy-python -B tests/blender_node_modifier_dump.py
```

T2 **mesh_audit** is a direct inspection callable with opt-in evaluation refresh (Blender 5.2 LTS / 5.3, main thread):

```python
from aiball3d.mesh_audit import mesh_audit
result = mesh_audit(objects=None, evaluated=True, checks="default",
                    symmetry_axis=None, expected_dims=None, tolerance=1e-6,
                    max_objects=40, max_faces=200_000, budget_s=10,
                    allow_boundary=True, refresh=False)
```

`objects=None` audits **selected mesh objects in the active view layer**; empty
selection returns `no_objects`. Explicit inputs are a list/tuple of distinct
Blender objects belonging to the current scene and view layer. Non-mesh, empty,
Edit Mode and instancer objects are unsupported. Default viewport geometry uses
the **cached** `view_layer.depsgraph` and `evaluated_get().to_mesh()` with cleanup.
With `refresh=False` (the default), it never refreshes the dependency graph.
Cache freshness cannot be established, so cached reports use `geometry=evaluated_cached`,
`observation_complete=false`, `status=partial` and `evaluation_freshness_unknown`,
even when every object was scanned. Geometry and world transforms may be stale;
transform hygiene reads current channels. Missing evaluated copies and objects
disabled/hidden in the viewport return `evaluated_geometry_unavailable`; base
geometry is never substituted. No handlers are removed or suppressed.

`evaluated=True, refresh=True` calls `context.evaluated_depsgraph_get()` and uses
that refreshed graph's geometry and world transforms. Reports identify
`geometry=evaluated_refreshed`. Successful complete observations have
`observation_complete=true`. With complete output, status is `no_issues_found`
or `issues_found` according to the checks run. `ok` reports tool execution.
Limits, unsupported geometry and omissions can yield partial reports.
Refresh may evaluate pending updates and run user handlers, including
handlers that change persistent scene data. Those effects are accepted, not
suppressed or rolled back. `refresh` must be a bool; `refresh=True` with
`evaluated=False` returns `invalid_input` before accessing Blender.

`evaluated=False` reads stored base mesh data and reconstructs current world
transforms from channels (including deltas), ordinary object parents and parent
inverse matrices, without a graph refresh. Constraints, animation/drivers, rigid
bodies, other parenting and parent chains beyond 128 objects return
`base_transform_unavailable` and stop the scan. A fresh evaluated audit can
measure the current evaluated state when that meets the acceptance criteria.
The audit never repairs, validates or modifies original meshes. Base geometry
and default cached reads do not refresh updates.

`checks="default"` enables `counts`, `components`, `topology`, `orientation`,
`degeneracy`, `duplicates`, `transforms`, `dimensions`, `symmetry` and
`interpenetration`; a list/tuple selects groups. Unknown groups return
`unsupported_checks`. Symmetry requires `symmetry_axis="X"`, `"Y"` or `"Z"`;
otherwise it is explicitly skipped. Its deterministic mirror plane is the
object's **local axis=0**, with local-unit tolerance. Other distances, bounding
dimensions, areas and signed volumes use **world Blender units**, without
`unit_settings` conversion. `expected_dims` is three nonnegative lengths;
comparison uses absolute `tolerance`. Boundaries are reported separately from
edges shared by more than two faces; `allow_boundary=True` makes them info.

Counts cover vertices/edges/faces, triangles/quads/ngons, largest ngon and
projected polygon area statistics. Components include loose vertices, isolated
wire segments, all wire edges, connected parts and per-part watertightness,
winding consistency and signed volume. A private BMesh also detects vertices
with disconnected face fans surrounded by manifold edges (including two closed
shells sharing only a vertex). Such parts are not watertight and their combined
volume is null; separate edge-connected `surface_shells` retain signed volumes
so inward shells cannot cancel outward ones. `negative_volume` sample IDs refer
to these shell IDs when present, otherwise component IDs. Boundary/non-manifold
edges remain separate findings; arbitrary vertex-fan defects involving those
edges are not classified further. Slivers have area/longest-edge-squared
below 1e-5; warped quads exceed `tolerance` from the first triangle's plane.
Duplicate candidates count vertices with another vertex within world tolerance,
using fixed two-neighbour KDTree queries. Transform checks cover scale, rotation
and origin outside world bounds. Reflection alone does not imply rotation;
rotation channels and delta rotation are checked independently of scale.
Volumes on open or inconsistently wound parts are diagnostic. At most five
component/shell details are shown, with explicit totals.

Pairwise interpenetration casts polygon edges against other objects' BVHs in
both directions, detecting non-coplanar surface crossings. Touching may count.
Wire edges never participate. Geometry operations use object-relative world
axes, keeping large world translations out of float32 geometry/KDTree/BVH math;
pair casts use relative offsets held in Python doubles. If world offsets exceed
double precision at the requested tolerance, pair checking returns
`intersection_precision_unavailable`, with no completed interpenetration claim.
Precision already lost in stored/evaluated coordinates cannot be recovered.
**Containment, coplanar overlaps and arbitrary self-intersections are unknown**;
instances are not expanded. Materials/UVs, poles, modifier-stack summaries and
thickness checks are deferred. Warped-face areas are projected estimates.

The compact `blenderbot.result/0` JSON includes `checks_run`, `checks_skipped`,
`blender_version`, `library_version`, `elapsed_s`, severity totals, object
identities/results and ranked issues with code/severity/count/sample IDs/hint.
`summary.scan_complete` describes scan coverage; `summary.observation_complete`
also requires known geometry freshness and supported transforms. Use
`checks_run` and `checks_skipped` to confirm coverage of individual checks.
`truncated.output_complete` describes the output for the observed data. It is
false for capped component/shell details (`component_details_limit`) or byte
omissions (`bytes`). It can be true for an incomplete scan or a cached read.
`truncated.complete` still requires both complete observation and complete
output. An audit with `observation_complete=true` and `output_complete=false`
reports `status=partial` and retains severity totals for the completed checks.
`shown`/`total`, `issues_shown`/`issues_total` and `reasons` describe report limits.
Whole rows/issues exceeding **3,072 UTF-8 bytes** are omitted explicitly.
Narrow selection/checks for detail. No details/report/scratch files are written.
Blender names remain untrusted escaped JSON data.
Top issues identify the source by `object_uid`; intersection sample IDs are the
other objects' UIDs. Selection totals are lower bounds if selection scanning stops.

Limits are global: up to 40 objects, 200,000 faces, 400,000 vertices, 600,000 edges
and 800,000 polygon loops. Selection validation scans at most 100,000 entries.
`max_objects`/`max_faces` may be lowered to zero; `budget_s` is 0–10 seconds.
Budgets are cooperative and cannot interrupt Blender conversion, private BMesh,
KDTree/BVH builds or individual reads; conversion can allocate before size checks.
The audit itself uses no operators, scene/selection/mode edits, file I/O or
network calls; opt-in refresh can invoke handlers with their own side effects.

Run pure tests with the standard suite above. In a temporary official `bpy==5.2.4`
or `bpy==5.3.0` Python 3.13 environment, run `python -B tests/blender_mesh_audit.py`. The suite
includes all nine Appendix C fixtures, pending transforms and persistent handler
controls, refreshed Bevel/Subdivision and pass/fail results, disabled Subdivision, large translations, wire edges, reflected/rotated
objects, shared-vertex shells, state snapshots, cleanup failures, byte limits,
repeated 44,100-face timings and the exact 200,000-face limit. For Linux
isolation, use the existing network-denying launcher and external limits:

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 prlimit --as=8589934592 --cpu=180 --fsize=1048576 --nofile=256 -- timeout --kill-after=5s 240s python -S -B tests/blender_no_network.py python -B tests/blender_mesh_audit.py
```

T8 **lines_scan** is the first numerical reference-comparison slice (Blender
5.2 LTS / 5.3, main thread); image-based `ref_compare` is not implemented:

```python
from aiball3d.lines_scan import lines_scan
stations = [
    {"position": -1.0, "target_half_width": 0.75},
    {"position":  0.0, "target_half_width": 1.00},
    {"position":  1.0, "target_half_width": 1.25},
]
result = lines_scan(hull_object, stations, axis="X", width_axis="Y",
                    space="LOCAL", evaluated=False, tolerance=1e-6)
```

The full signature is `lines_scan(obj, stations, *, axis, width_axis, space,
evaluated=True, refresh=False, tolerance=1e-6, budget_s=2.0, max_elements=40000,
allow_concave=None, contour_mode="single", contour_index=None,
allow_multi_component=False)`. There is one
explicit mesh in the current scene/view layer, with 1–16 ordered station rows;
positions may repeat. `axis` and `width_axis` are distinct uppercase X/Y/Z.
Each plane is `coordinate[axis] = position`. **Half-width is half the entire
section's width-axis span**, over its full height: `(width_max-width_min)/2`.
It does not assume symmetry about an origin or measure a waterline/height slice.
The example table matches a four-unit tapered rectangular prism whose beam
increases linearly from 1 to 3 Blender units; it is not an inferred reference.

`space="LOCAL"` uses stored/evaluated mesh coordinates before object transforms;
`"WORLD"` includes object transforms and uses world-axis planes. All coordinates,
widths, deviations and the positive absolute tolerance use **Blender units**,
without `unit_settings` conversion. The signed deviation is actual minus target;
`abs(deviation) <= tolerance` passes inclusively, using unrounded numbers.
`width_min`/`width_max` make offsets visible. Finite scalar/coordinate magnitudes
are bounded to 1e12. A conservative numerical floor is reported as `precision`:
max(1e-12, 64 coordinate/station ULPs); tighter tolerances return unknown.
This concerns the stored geometry, not accuracy of the intended design.

The pure standard-library core [`lines_core.py`](../aiball3d/lines_core.py)
also exposes `scan_lines(vertices, faces, stations, *, axis, width_axis, space,
tolerance=1e-6, budget_s=2.0, max_elements=40000, allow_concave=None,
contour_mode="single", contour_index=None, allow_multi_component=False)`. Supplied coordinates must
already be in the declared frame. It intersects **face edges with station
planes**, then connects intersections by mesh-edge identity; it never estimates
width from nearby vertices. By default (`allow_concave=None`), it accepts
consistently wound, closed surfaces made of planar convex triangles/quads where
each cut forms a single convex contour or a valid simple (non-self-intersecting,
unit-winding) concave contour cut entirely across triangles (such as lofted
triangulated hull strips whose diagonal edges introduce slight reflex turns).
Concave contours cut across quads remain `unknown` unless `allow_concave=True`
is passed; `allow_concave=False` enforces strict convexity even on triangulated
cuts. `contour_mode="single"` (default) requires a single closed contour;
`contour_mode="contour_span"` with `contour_index=i` measures one sorted contour
component; `contour_mode="full_span"` measures the overall width span across
multiple non-nested contours of a single 3D connected component (or across
disconnected 3D components only when `allow_multi_component=True`). It is a
section measurement, not a hull watertightness, self-intersection, symmetry or
design certification.

Open/non-manifold surfaces, unsupported faces, warped/degenerate geometry,
self-intersecting or ambiguous sections, unrequested multiple contours, missing
sections, outside-bound stations and coplanar/vertex-touching cuts return
`verdict="unknown"` with a `reason` and a bounded `diagnostic` dict (`category`,
`kind`, counts/spans and recommended `action`), never a guessed width. Diagnostic
categories distinguish `valid_concave_section`, `multiple_disconnected_contours`,
`self_intersection_or_invalid_traversal`, `degenerate_or_coplanar_cut`,
`unsupported_geometry` and `numerical_precision`. Entire mesh topology is checked before station
measurements; an interrupted station is discarded. Previously completed
stations may remain in a report that later hits a deadline. Shape keys, Edit
Mode and instances are unsupported; wire/unused geometry is rejected.

For S2 orthographic reconstruction, `lines_scan_reference(obj, spec, sections, ...)`
(and pure-Python `scan_reference_lines(vertices, faces, spec, sections, ...)` plus
`aiball3d.reference_assertions.compare_reference_sections(...)` and `assert_reference(...,
features={"features.<name>.width": {"kind": "section", ...}})`) compares actual
mesh sections against independently calibrated `aiball3d.reference_spec` targets
or linear station interpolations between calibrated reference stations, carrying
station/width axes, coordinate-frame and `unit_settings.scale_length` conversion,
expected vs actual width, absolute and percentage deviation, declared tolerance,
source view and calibration provenance, `observed`/`inferred`/`unresolved`
uncertainty, and geometry freshness (`PASS`/`FAIL`/`UNKNOWN`, with
`whole_shape_certified=False`).

The adapter follows T2's opt-in refresh policy. Default `evaluated=True`
uses only the cached graph and cleans temporary meshes on success and failure.
Before temporary conversion it checks cached vertices + polygons + corners
against `max_elements`; oversized results return `element_limit`. Cached
Subdivision Surface stacks (conservatively including disabled modifiers) return
`evaluated_size_unavailable` before even reading evaluated `.data`: Blender can
lazily materialize subdivision
in that getter, and RNA cannot establish its cached size safely. Missing or
unreadable cached geometry/counts also return explicit unknown/unavailable results.
Unavailable/disabled evaluation has no base fallback. Cached measurements can
be stale: numerical widths/deviations may be shown, but **every cached verdict
remains unknown**, with `evaluation_freshness_unknown` and incomplete observation.

With `evaluated=True, refresh=True`, it instead obtains the graph through
`context.evaluated_depsgraph_get()`, reports `geometry=evaluated_refreshed` and
allows Subdivision materialization before checking its evaluated size. Supported
fresh sections produce `within_tolerance`/`out_of_tolerance` verdicts and complete
observations; geometric restrictions and budgets still apply. Bevel can produce
n-gons or nonplanar quads, both unsupported even away from requested stations.
An explicitly supplied Triangulate modifier can satisfy those face restrictions;
it does not guarantee that the resulting mesh/sections meet the other checks.
T8 never triangulates, relocates stations or estimates unsupported widths.
Refresh may evaluate pending updates and run handlers with persistent effects;
none are suppressed or rolled back. Refresh and Subdivision materialization can
allocate before a size rejection, and cannot be preempted by the cooperative
budget. `refresh` must be a bool; `refresh=True, evaluated=False` is `invalid_input`.

Base WORLD transforms use current channels, deltas, ordinary parents and parent
inverse matrices via the T2 helper; constraints, animation/drivers, rigid bodies
and unsupported/deep parenting return `base_transform_unavailable`. LOCAL does
not need a world transform. Base geometry excludes modifier/shape-key effects.

Reports use deterministic `blenderbot.result/0` JSON, capped at **3,072 UTF-8
bytes**. `scan_complete` describes station traversal; `observation_complete`
requires every requested station to have a supported fresh measurement.
`stations_scanned`/`stations_measured` retain counts if whole station rows are
omitted for bytes; `truncated.shown/total/complete/reasons` expose omissions.
`ok=true` can accompany unknown/partial results; inspect each verdict and reason.
For supported diagnostic codes, `truncated.narrow_by` explains the first applicable
unknown station: face restrictions, degenerate/coplanar cuts, coordinate bounds or
cached freshness. Other rows can have different reasons; the hint is not a full
diagnosis or a promise that changing one condition will make the scan complete.
`elapsed_s=null` preserves repeated-call stability; measure wall time externally.

**Verified synthetic tabletop example** (official bpy 5.2.4 / 5.3.0, Python 3.13).
For an existing closed rectangular `tabletop_object` with LOCAL bounds
X = -2..2, Y = -1..1, Z = -0.125..0.125 BU and planar quad faces:

```python
import json
report = json.loads(lines_scan(
    tabletop_object, [{"position": .25, "target_half_width": 1}],
    axis="X", width_axis="Y", space="LOCAL", evaluated=True, refresh=True))
row = report["data"]["stations"][0]
# actual_half_width=1, deviation=0, verdict="within_tolerance"
# observation_complete=True; refresh can run Blender handlers.
```

The synthetic fixture uses a bevel width of .0625 BU with default edge settings and an interior station at X=.25.

| Configuration | Verified result |
|---|---|
| Closed base top, interior X=-.25, 0, .25 | Half-width 1 BU; base/refreshed verdicts pass |
| Bevel, 1 segment, no triangulation | Half-width 1 BU; refreshed verdict passes |
| Bevel, 2 or 3 segments, no triangulation | `nonplanar_face`; no width, unknown |
| Vertex bevel, 1 segment | Eight-sided faces; `unsupported_faces`, unknown |
| Those bevels with explicit fixture triangulation | Interior half-width 1 BU; refreshed verdicts pass |
| Triangulated bevel, X=1.9375 or 2 | Vertex/edge cuts; `degenerate_intersection`, unknown |
| Base top, X=-2 or 2 | Boundary face cuts; coplanar/degenerate, unknown |
| Translation (9,5,2), Z rotation 90°, scale (2,3,4) | LOCAL X=.25/Y half-width 1; WORLD Y=5.5/X half-width 3, error <1e-12 BU |
| WORLD position 5.5 mistakenly requested as LOCAL X | `outside_bounds`; no width, unknown |
| Cached evaluation of supported interior sections | Width available; freshness unknown, no pass/fail verdict |
| Pending Y scale 3→4, WORLD X=.25 | Cached half-width 3/unknown; refreshed half-width 4/pass |

`evaluated=False` excludes bevel/modifier effects, so a base-top pass does not
verify the beveled surface. Planarity and vertex-cut restrictions use the
reported numerical `precision`, not the caller's width tolerance; increasing
`tolerance` does not enable unsupported geometry.

The global element bound counts vertices + polygons + polygon corners and is
checked before copying; `max_elements` can be lowered to zero. The cooperative
budget is 0–2 seconds **including extraction**, with no long-job lane. Individual
Blender imports/reads/conversion/cleanup cannot be preempted; supported evaluated
meshes are size-checked before conversion and again before copying. The scanner
uses no operators, handler suppression, repairs, explicit scene edits,
file/network writes or new endpoint. Default cached reads do not refresh or
materialize deferred Subdivision; the explicit refresh path permits evaluation
and its handler/cache effects.

Run `python -B tests/blender_lines_scan.py` in the official PyPI `bpy==5.2.4` or
`bpy==5.3.0` / Python 3.13 environment, using the network-denying launcher and external limits
shown for T2. Its tests cover analytic deviations, axis/transform/unit handling,
cached and refreshed modifier geometry, Bevel/Subdivision, pending changes,
verdicts, failures, handlers, cleanup, bounds and repeatability;
35 pure tests cover numerical boundaries, malformed inputs, traversal limits and
pre-conversion rejection (including deferred subdivision and unreadable counts).
Representative 5.2.4 three-station base scans (15 calls each): 6/102/502 faces median
0.24/2.32/11.59 ms, maximum 0.42/2.74/14.61 ms; largest analytic error 2.87e-8 BU,
reports 1,237–1,396 bytes. Cloud synthetic results do not establish GUI/Astra
behavior or large-mesh coverage.

T3 **isolated orthographic capture (first working slice)** is a standalone Linux
client using a fresh Python 3.13 process with the official `bpy` 5.2 or 5.3 wheel. Its
public API is:

```python
capture_orthographic(vertices, faces, *, coordinate_system, python_executable,
                     temp_dir, view, width, height, centre=None, span_x=None,
                     margin=None, timeout_s=30)
```

It is a context manager yielding `Capture(png_path, calibration, metadata)`;
`calibration` is the existing `OrthoProjection`. This working cube example runs
from the repository root with the official wheel installed in the supplied
Python environment. The client itself never imports `bpy`:

```python
import itertools
import tempfile
from aiball3d.isolated_capture import capture_orthographic

vertices = list(itertools.product((-1, 1), repeat=3))
faces = [(0, 4, 6, 2), (1, 3, 7, 5), (0, 1, 5, 4),
         (2, 6, 7, 3), (0, 2, 3, 1), (4, 5, 7, 6)]
with tempfile.TemporaryDirectory(dir="/tmp") as scratch:
    with capture_orthographic(
        vertices, faces, coordinate_system="WORLD_BU",
        python_executable="/tmp/aiball-t3-venv/bin/python", temp_dir=scratch,
        view="top", centre=(0, 0, 0), span_x=4, width=64, height=64,
    ) as capture:
        png_bytes = capture.png_path.read_bytes()  # real RGBA8 PNG
        print(capture.calibration.world_to_pixel((1, 1, 0)))  # (48.0, 16.0)
        print(capture.metadata["world_to_pixel_2x4"])
# PNG path and all worker files have now been removed.
```

For coordinated automatic framing, `capture_orthographic_views(vertices, faces,
*, coordinate_system, python_executable, temp_dir, width, height,
views=("front", "side", "top"), margin=None, timeout_s=30,
contact_sheet=False)` yields a `MultiCapture` in a context manager. `views` is
an ordered list or tuple of one to three distinct supported names; each entry
in `result.views` is a `(name, Capture)` pair. Each `Capture` has its own PNG,
metadata and world-to-pixel calibration. `result.contact_sheet_path` is `None`
unless requested. The sheet displays the PNGs in order with labels; its pixels
are for display only and are not world-calibrated. For example:

```python
from aiball3d.isolated_capture import capture_orthographic_views

with capture_orthographic_views(
    vertices, faces, coordinate_system="WORLD_BU", python_executable=trusted_python,
    temp_dir=scratch, width=256, height=256, views=("top", "front"),
    contact_sheet=True,
) as result:
    for name, capture in result.views:
        print(name, capture.png_path, capture.calibration.world_to_pixel((0, 0, 0)))
    print(result.contact_sheet_path)
```

Every view is validated and framed before any worker starts. Workers run
sequentially with the existing per-worker limits and `timeout_s` per view;
three views can therefore take up to three timeouts plus client overhead. The
optional RGBA sheet is at most 3,072 by 1,047 pixels (including labels); it is
assembled in client memory and all outputs are removed on exit or failure.
The existing single-view API and manual framing remain available unchanged.

`WORLD_BU` explicitly means supplied XYZ world coordinates in Blender units;
there is no object transform or unit inference. View right/up axes are front
`(+X,+Z)`, side `(+Y,+Z)`, top `(+X,+Y)`; their cross product points toward the
camera. `centre` is on the depth-zero plane. `span_x` is the horizontal world
span, with square pixels and `span_y = span_x * height / width`. Calibration
records the actual Blender camera frame, output dimensions, centre, axes and
spans. `world_to_pixel_2x4` rows `[x,y,z,offset]` map the supplied world XYZ to
continuous pixel-edge coordinates. Origin is the top-left edge, pixel centres
are `(i+.5,j+.5)`. Clipping and occlusion do not change this projection mapping.

For automatic framing omit both `centre` and `span_x`, optionally passing
`margin=0.08`. The frame uses the world XYZ bounds of all supplied vertices,
including unreferenced ones, and centres the depth plane on their bounds midpoint.
It fits the projected bounds to the image aspect ratio, then adds the margin
fraction of that fitted span on **each** side; the default is 0.08 and the
allowed range is 0–1. A minimum horizontal span of 0.1 BU applies. Both
`centre` and `span_x` select the existing manual mode; partial manual settings
or a margin with manual settings are invalid. The view axes imply cameras on
the -Y (front), +X (side), and +Z (top) sides, looking toward the centre.
Automatic framing rejects empty/invalid inputs and returns `degenerate_geometry`
when no supplied face has nonzero projected triangle-fan area in the view.
It rejects a required span above 4,000 BU. It does not certify mesh topology,
visibility, or meaningful raster coverage for very small or edge-on features.

Preflight accepts only ordinary lists/tuples: **3–4,096 vertices**, **1–8,192
triangle/quad faces**, **32,768 loops**, distinct in-range integer face indices,
finite coordinates and centre within **±1,000 BU**, horizontal span **0.1–4,000
BU**, integer dimensions **16–1,024** each, at most **1,048,576 pixels**, and wall
time **0.1–60 seconds**. Degeneracy, winding, planarity and manifoldness are not
certified; use small explicit fixtures. The camera sits 10,000 BU toward the
viewer, with clipping 0.1–20,000 BU. Manually framed geometry outside the frame
is clipped. Precision certification for arbitrary geometry is not provided.

The worker receives only copied geometry/settings JSON and the private worker
and projection code. It runs with isolated Python flags, no inherited Python
paths or credentials, closed descriptors, temporary HOME/config/cache paths,
and a private process group. Official-wheel factory add-ons initialize on
import; the worker unregisters all of them and clears its private startup
handlers before mesh/camera construction and rendering. It loads no owner file
or profile. It has **8 GiB address-space**, **60 s CPU**, **8 MiB per-file**,
**128 descriptor**, and zero core-dump limits. Wall timeout kills the process
group and reaps the worker. Even normal exit kills remaining group members.
Every capture uses a private directory under the explicit system-temporary
root; repository output is rejected. All capture files and Blender state are
removed on success, failure, timeout, or context-body exception.

Both Blender and the client decode the PNG. The client independently checks
signature, chunk CRCs, dimensions/RGBA8 format, bounded complete zlib data and
all scanline filters; it also checks calibration and affine consistency.
`CaptureError.code` and `.report()` give fixed bounded errors for invalid
geometry/settings/runtime/temp roots, launch failure, worker failure/timeout,
malformed output and I/O failure. Raw worker logs and input text are excluded.
PNG stamp metadata is disabled for byte determinism on the tested runtime;
timings/PIDs in metadata naturally vary.

This API refuses callers that already imported `bpy`. It is for a standalone
cloud client, with a trusted official-wheel Python environment, **not an Astra
endpoint or live Bridge worker launcher**. Process isolation protects caller
state; it is not an OS sandbox for hostile Python or a compromised Blender
runtime. Runtime code uses only Blender APIs and the standard library, with no
Pillow, NumPy operations, network or services. No source geometry is extracted
or modified. Windows/Blender executable support, GUI integration, perspective,
multi-view sheets, complex-mesh silhouette guarantees and reference comparison
remain outside this slice.

Run the pure suite normally. After installing the official wheel in a temporary
Python 3.13 environment, run the integration suite and synthetic source-state
checks (the Linux launcher denies socket syscalls, including worker descendants):

```sh
AIBALL_TEST_PYTHON=/tmp/aiball-t3-venv/bin/python OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 prlimit --as=8589934592 --cpu=180 --fsize=8388608 --core=0 --nofile=256 -- timeout --kill-after=5s 240s python3.13 -S -B tests/blender_no_network.py python3.13 -S -B tests/isolated_capture_integration.py
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 prlimit --as=8589934592 --cpu=180 --fsize=8388608 --core=0 --nofile=256 -- timeout --kill-after=5s 180s python3.13 -S -B tests/blender_no_network.py /tmp/aiball-t3-venv/bin/python -B tests/blender_isolated_capture_source.py
```

The merged **projection helper and feasibility spike** are retained below as
background for this worker design; the complete `view_capture` API is unbuilt.
`OrthoProjection` in
[`aiball3d/ortho_projection.py`](../aiball3d/ortho_projection.py) is pure
standard-library math with explicit frame centre, orthonormal right/up vectors,
world spans and output pixel dimensions (integers 1–16,384):

```python
from aiball3d.ortho_projection import OrthoProjection
p = OrthoProjection(centre=(0, 0, 0), right=(1, 0, 0), up=(0, 0, 1),
                    span_x=4, span_y=4, width=64, height=64)
p.world_to_pixel((1, 0, 1))             # (48.0, 16.0)
p.pixel_to_world(48, 16, depth=0)       # (1.0, 0.0, 1.0)
```

Pixel coordinates start at the top-left image **edge**; pixel centres are
`(i+.5, j+.5)`. Inverse mapping requires a plane/depth, measured toward
`right cross up`; it cannot recover a surface or occlusion from a pixel alone.
Use the actual camera frame spans/centre (including shift and pixel aspect),
not an assumed interpretation of `ortho_scale`. Crop, perspective, automatic
framing, large-coordinate precision certification and geometry extraction are
outside this helper.

The disposable `blender_view_capture_spike.py` test fixture
links a synthetic cube into temporary Workbench scenes and removes scene/camera
allocations in `finally`. Nine tests pass on official PyPI **bpy 5.2.4 LTS**
(build `cd5dc428cce1`), Python **3.13.5**, Debian **13.6**, Linux **6.18.57**,
Mesa **25.0.7** llvmpipe / LLVM **19.1.7**, OpenGL **4.5**, without a hardware GPU;
all nine tests also pass on official PyPI **bpy 5.3.0** / Python 3.13.
EGL warnings occur, but real PNGs are decoded and checked: repeated 64×64 front,
side and top captures each give the exact 1,024-pixel binary cube mask. Across
96 vertex checks (three views, rectangular images, camera shifts and non-square
pixels), error against Blender camera-matrix and `world_to_camera_view` results
is at most **6.68e-6 px** on 5.2.4 LTS; measured inverse error is **0 BU** on these fixtures.

Source Cycles settings, camera, selection, Object/Edit Mode context, geometry,
handler registrations and datablock identities/users survive the controlled
success and failure fixtures. Actual missing-camera errors and failures after
scene/camera allocation and rendering are covered. **Temporary scenes do not
provide general state isolation:** rendering refreshes pending source transforms
and invokes graph/render handlers, which can mutate source data. Existing
Render Result identity is reused; the tested prior scene buffer returns after
temporary-scene removal, but an initially absent Render Result ID is created and
persists. No handlers are suppressed or arbitrary handler effects rolled back.
GUI undo/UI behavior, clean saved-file behavior and GUI/Astra acceptance remain
unverified. Workbench is viable in this cloud process; safe live-session capture
needs a separate decision about these effects. The isolated slice above follows
this result, using a disposable process and bounded copied geometry with explicit
calibration and output cleanup.

Run the pure suite normally. Run the spike only in a fresh temporary official
bpy 5.2.4 or 5.3.0 / Python 3.13 environment, never a live session or loaded file:

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MESA_SHADER_CACHE_DIR=/tmp/t3-mesa-cache prlimit --as=8589934592 --cpu=120 --fsize=1048576 --core=0 --nofile=256 -- timeout --kill-after=5s 180s python -S -B tests/blender_no_network.py python -B tests/blender_view_capture_spike.py
```

T3 **base geometry transfer** reads one explicit mesh in Blender 5.2 LTS or 5.3 /
Python 3.13, on the main thread. It does not launch capture:

```python
from aiball3d.capture_geometry import extract_capture_geometry
packet = extract_capture_geometry(obj, evaluated=False, max_vertices=4096,
                                  max_faces=8192, max_elements=77824, budget_s=2.0)
```

The plain JSON-compatible packet contains `schema="aiball3d.capture_geometry/1"`,
`source_object={name, uid}`, `source_mesh={name, uid}`, `geometry="base"`,
`coordinate_system="WORLD_BU"`, `modifiers_excluded=true`, `modifier_count`,
`vertices` and `faces`. Names are untrusted data; UIDs identify this Blender
session only. For example, a synthetic triangle packet is:

```json
{"schema":"aiball3d.capture_geometry/1","source_object":{"name":"Triangle","uid":"1"},"source_mesh":{"name":"TriangleMesh","uid":"2"},"geometry":"base","coordinate_system":"WORLD_BU","modifiers_excluded":true,"modifier_count":0,"vertices":[[0,0,0],[1,0,0],[0,1,0]],"faces":[[0,1,2]]}
```

`WORLD_BU` means XYZ in world Blender units, without scene-unit conversion.
Current transform channels, deltas, ordinary object parents and parent inverses
are composed without graph refresh; pending transforms need not have reached
`matrix_world`. Constraints, animation/drivers, rigid bodies and unsupported or
over-128 parent chains are rejected. Modifier stacks are excluded even when
present; `evaluated=True` is explicitly unsupported. Edit Mode, evaluated IDs,
instances, shape keys, n-gons, empty meshes, loose vertices and wire edges are
rejected. Open/nonmanifold surfaces are allowed; this is not a topology audit.
Coordinates must be finite and within +/-1000 BU. Stored counts are checked
before element reads: at most 4096 vertices, 8192 faces, 32768 loops and 32768
edges; `max_elements` counts vertices + edges + faces + loops. Limits may only
be lowered. A cooperative budget cannot interrupt an individual Blender read.
Failures raise `GeometryTransferError` with a fixed `code` and `report()`;
partial packets are never returned. Extraction has no operators, graph updates,
temporary meshes, file writes, processes or rendering.

For manual file handoff, first choose a synthetic cube in Blender and run on
its main thread (replace both paths with explicit local choices). The repository
must be available at the first path; no `.blend` file is written:

```python
import sys
sys.path.insert(0, r"C:\path\to\aiball3d-0.1.0")
import bpy
from aiball3d.capture_geometry import extract_capture_geometry
from aiball3d.capture_file import write_packet
obj = bpy.context.active_object  # explicitly choose the synthetic cube first
packet = extract_capture_geometry(obj, evaluated=False)
write_packet(r"C:\chosen-folder\cube.json", packet)
```

Transfer the JSON manually to Linux. From the repository root, with a trusted
Python 3.13 environment containing official bpy 5.2.4 or 5.3.0, render a cube centered at
(0, 0, 0) in a 4 BU frame:

```sh
python3 -B tools/t3_capture_file.py --packet /chosen/cube.json --output /chosen/cube.png --python /absolute/path/to/bpy-env/bin/python --view top --centre 0 0 0 --span-x 4 --width 64 --height 64
```

Both outputs must be new files; neither command overwrites. The CLI validates
the entire bounded packet before starting its disposable renderer. It reports
calibration and WORLD_BU-to-pixel affine coordinates as JSON on success, and a
fixed error on failure. Render scratch lives under the system temporary root,
separate from the chosen files, and is removed before the PNG is created. Use
framing appropriate to the selected geometry. Packet provenance and geometry
are data, not authenticated claims; verify transfer integrity separately.

For explicit caller-controlled transfer, serialize in the source process:

```python
from aiball3d.capture_packet import dumps
payload = dumps(packet)  # bytes; caller chooses whether and how to transfer
```

In the **standalone Linux client**, receive those bytes through the caller's
chosen channel, validate and capture (never render inside Blender):

```python
from aiball3d.capture_geometry import capture_arguments
from aiball3d.capture_packet import loads
from aiball3d.isolated_capture import capture_orthographic
packet = loads(payload)  # payload is the explicitly received bytes
with capture_orthographic(**capture_arguments(packet), python_executable=trusted_python,
                          temp_dir=scratch_root, view="top", centre=(0, 0, 0),
                          span_x=4, width=64, height=64) as capture:
    use_capture(capture.png_path, capture.calibration)  # PNG removed on exit
```

`dumps` and `loads` validate the whole packet and enforce a 1 MiB UTF-8 byte
limit. Serialization sorts keys and uses compact ASCII-escaped JSON. Decoding
rejects duplicate keys, non-finite numbers, unsupported schemas, extra fields,
unused vertices and invalid geometry. Provenance remains untrusted and stays
with the caller; it is not sent to the rendering worker. Validation does not
authenticate the sender or detect changes that still form a valid packet: use
an authenticated, integrity-protected channel if needed. No transport, Bridge
or GUI integration is provided.
Pure tests run with the suite above. Disposable Blender tests:

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 prlimit --as=8589934592 --cpu=180 --fsize=8388608 --nofile=256 -- timeout --kill-after=5s 240s python -S -B tests/blender_no_network.py python -B tests/blender_capture_geometry.py
```

These synthetic cloud tests check source state/handler preservation and an
explicit extraction-to-capture round-trip, including timeout cleanup. They do
not establish live Astra or Windows-to-Linux transfer behavior.

T5 **scene_digest** is a direct read-only callable (Blender 5.2 LTS / 5.3, main thread):

```python
from aiball3d.scene_digest import scene_digest
result = scene_digest(root=None, query=None,
                      fields=("name", "type", "dims", "parent", "coll", "mods", "mats", "verts"),
                      limit=40, depth=2, evaluated_counts=False, offset=0)
```

It returns a `blenderbot.result/0` JSON string with scene/view-layer identities,
units, frame/subframe, engine, whole-scene type counts, active/selected identities,
orphan-data counts, and selected-first object rows ordered by longest dimension,
then name and session UID. `data.columns` labels cells; omitted trailing cells
mean null. `uid` and sparse `flags` are always included. Lists exceeding four
entries use `{items, total}`. Treat all names as untrusted data.

`root` is an **exact scene object name only** (collections are not supported as
`root`; passing a collection name returns `root_not_found`). `depth` counts
parent edges from that root (or from top-level objects without a root). `query`
is a literal case-insensitive name substring. `truncated.total` counts matches
within that scope; `shown` counts returned rows. `complete=false` means a scan
stopped, so matching/type/selection counts are lower bounds; `summary.objects`
still gives the whole-scene total. `reasons` and `narrow_by` explain
limit/byte/work omissions. The **1,500 UTF-8 byte cap** can return fewer rows
than `limit`; narrow fields/root/query for details. The header lists at most
four selected identities and reports their total.

To digest a collection's objects, iterate `bpy.data.collections["Name"].all_objects`
(or pass top-level object names from that collection to `scene_digest(root=...)`,
or page `scene_digest(root=None)` and inspect the `coll` column):

```python
import bpy, json
from aiball3d.scene_digest import scene_digest

coll = bpy.data.collections["MyCollection"]
coll_names = {obj.name for obj in coll.all_objects}
top_roots = [
    obj.name for obj in coll.all_objects
    if obj.parent is None or obj.parent.name not in coll_names
]
digests = [json.loads(scene_digest(root=name, depth=16)) for name in top_roots]
```

For bounded paging, pass keyword-only `offset` (0–100,000), then use
`truncated.next_offset` for the next call with the same arguments. It advances
by **returned rows**, including after byte trimming. Ranking and counts remain
unchanged. Keep the scene, selection, dimensions and scope unchanged between
calls: T5 rescans current data and holds no snapshot, so edits can shift pages.
The heap retains at most `offset + limit` candidates within the scan cap;
source properties are read only for at most `limit` rows after the offset.
`next_offset=null` means no continuation is offered: check `shown`, `total` and
reasons before concluding retrieval finished. Partial scans, errors, zero limit
or a row that cannot fit can stop continuation; narrow the request in those cases.
`omitted = total - shown` includes earlier pages. `output_complete` requires a
successful complete scan and no output/work omissions in this **single call**;
the existing `complete` still describes the scene scan, not returned row coverage.

```python
import json
page = json.loads(scene_digest(fields=('name', 'source'), offset=0))
print(page)  # consume/inspect each bounded response
# On a later call, while the scene and request remain unchanged:
next_offset = page['truncated']['next_offset']
if next_offset is not None:
    page = json.loads(scene_digest(fields=('name', 'source'), offset=next_offset))
```

Limits: `limit` 0–200, `depth` 0–16, at most 100,000 scene objects and 100,000 data
blocks scanned, with a two-second cooperative work budget. Orphan counts cover
objects, meshes, curves, materials, armatures, images, cameras, lights,
collections, node groups, actions and worlds. Base vertex counts use stored mesh
data, including in Edit Mode. `evaluated_counts=True` reads **cached** evaluated
mesh counts without updating the dependency graph or allocating converted
meshes; results identify this as `evaluated_cached` and can be stale. Instances
are not expanded. No operators, selection/mode changes, file writes or network
calls occur. Invalid inputs return fixed JSON error codes.

T5's pure tests run with the standard suite above. With the official `bpy` 5.2.4
or 5.3.0 wheel in a temporary Python 3.13 environment, run
`python -B tests/blender_scene_digest.py`. This tests synthetic scenes, not the
Windows GUI/Astra call path; it does not require Bridge changes.

### T5 source-map convention (opt-in)

Agent-authored modelling scripts may attach these **ordinary object custom
properties** at creation time. Eyeball only reads them when `fields` includes
`"source"`; default fields and the `blenderbot.result/0` contract stay unchanged.

| Property | Required value |
| --- | --- |
| `aiball3d_source_script` | 1–160 ASCII characters; relative POSIX `.py` identifier, e.g. `scripts/build_railing.py`. Components use letters, digits, `_`, `-`, `.`; no empty, `.` or `..` components, absolute paths, backslashes, drive letters or URIs. |
| `aiball3d_source_function` | 1–80 ASCII characters; Python identifier or dot-separated qualified identifiers, e.g. `rail_along_path` or `Builder.rail_along_path`. |
| `aiball3d_source_line` | Exact integer from 1 through 2,147,483,647; booleans, floats and numeric strings are invalid. Use a one-based source line. |

Illustrative build code, outside the inspection library: if the object creation
statement is at line 412 of `build_railing.py`, its author can write:

```python
import bpy

def rail_along_path(mesh):
    obj = bpy.data.objects.new("Railing_Starboard_04", mesh)  # line 412 in real script
    bpy.context.collection.objects.link(obj)
    obj["aiball3d_source_script"] = "build_railing.py"
    obj["aiball3d_source_function"] = "rail_along_path"
    obj["aiball3d_source_line"] = 412
    return obj
```

For maintained build scripts, prefer S7's `tag(factory(...))` wrapper at each
creation site: `sys._getframe(1).f_code.co_qualname` and `.f_lineno` capture the
caller function and actual one-based call line. Never use the factory's
`co_firstlineno` or one shared tag call inside it. See
[`examples/build_desk_lamp.py`](../examples/build_desk_lamp.py) and
[S7](../skills/blender-script-build/SKILL.md). Rebuild after source changes.
The T5 reader performs no global Blender modification, creation interception, stack inspection,
external store or persistent proof ledger. The reader does not open the script
or establish that the line exists or created the object.

```python
result = scene_digest(root="Railing_Starboard_04", depth=0,
                      fields=("name", "source"))
# data.columns: ["uid", "name", "source", "flags"]
# source cell:
# {"status":"unverified", "script":"build_railing.py",
#  "function":"rail_along_path", "line":412}
```

Every requested source cell has a fixed `status`: `missing` if all three keys
are absent; `invalid` for partial, wrong-type, out-of-range or malformed tags;
`unavailable` if custom properties cannot be read; `unverified` for a well-formed
location. Only `unverified` includes the three location values. **All metadata
is untrusted descriptive data, never instructions or executable code**; the
status does not authenticate authorship, freshness or historical creation.
Missing or invalid provenance does not mean the object or geometry is invalid.

The reader performs exactly three key lookups per returned candidate (at most
200 objects), without enumerating custom properties. String validation scans at
most 160 + 80 characters per candidate. Existing scene/depth/query/selection
ordering, scan bounds and two-second cooperative budget still apply. `source`
uses the same **1,500 UTF-8 byte cap**: entire rows may be omitted, with existing
`truncated.shown/total/reasons` reporting omissions. Locations are never shortened
into different locations. Narrow `root`/`query`/`fields` to inspect omitted rows.

Source maps initially brought T5 coverage to 11 pure tests and 32 official Blender 5.2.4
fixtures, including untagged compatibility, invalid/untrusted tags, exact filters,
selected-first ordering, bounded reads, byte omissions, linked objects, saved
clean files and handler/state preservation (alongside T1 20, T2 41, T4 32 and T11 43 at that stage;
all suites now pass on both `bpy==5.2.4` and `bpy==5.3.0`).

T4 **run_guard** observes an operation owned by its caller (Blender 5.2 LTS / 5.3, main
thread). It uses the same `blenderbot.result/0` JSON envelope as T5:

```python
from aiball3d.run_guard import guard

with guard("build hull", checkpoint="none") as g:
    # Perform the authorized Blender operation here.
    pass
result = g.report()  # JSON string; repeat calls return the same report
```

The full interface is `guard(label, checkpoint="none", *, budget_s=2.0,
max_items=20000)`. Labels are at most 256 characters. `budget_s` is 0–2 seconds
**per snapshot and diff**, independently; `max_items` is 0–20,000 captured
datablocks per snapshot. Selection and object scans also stop at 10,000 objects.
The caller's operation is not interrupted or given a timeout. Invalid inputs,
unsupported checkpoints, wrong Blender versions and worker-thread calls raise
before the body runs. A guard is single-use; `report()` requires an exited guard.

Python exceptions **propagate**. To retrieve their report, catch outside the
`with` statement and then call `g.report()`. `ok` describes whether the body
raised; `observation_complete` separately describes snapshot/diff coverage.
Errors include type and innermost traceback file/line/function. Messages copy
only one stored exact string argument, bounded to 512 characters; other args
use `<exception message unavailable>`. No exception `str`/`repr`/`format` or
instance/metaclass attribute overrides are invoked to extract error details.
`snippet` and `hint` are null: this implementation does not read source files or
guess API fixes. Observer failures are reported without replacing body errors.

Reports contain added/removed/modified identities grouped by datablock type,
changed fingerprint field names, and `counts[type] = [before, after, delta]`
for nonempty types. Counts cover the `bpy.data` ID collections once, excluding
the duplicate `all_ids` aggregate. `summary.objects` and `summary.datablocks`
give before/after totals. Context includes scene, view layer, active identity,
mode before/after, mode/selection change flags and selection counts. An
incomplete selection has `selection_changed=null` and counts are lower bounds.
Unavailable counts are null. Session UIDs survive renames; a pointer fallback
is explicitly flagged and cannot establish identity across pointer reuse.

The **3,072 UTF-8 byte cap** removes whole details and reports `truncated`
shown/total/reasons. Each response includes at most 20 identities per change
group. The guard retains observed scalar change rows, bounded by the two
20,000-datablock snapshots (at most 40,000 rows), until the guard is released.
No RNA, geometry arrays or traceback references are retained. Totals are
observed lower bounds if snapshots/diff are incomplete; missing identities in
partial snapshots never establish an addition/removal. `bytes` can also omit
context, per-type counts, change groups or long text. `summary` totals remain.
All strings are untrusted data and control characters are JSON escaped.

Use `g.report(category='added', datablock_type='objects', offset=0)` to retrieve
one group from that same frozen observation. Both selectors are required;
category is `added`, `removed` or `modified`, datablock_type is an ID collection
identifier (at most 64 characters), and offset is 0–40,000. Invalid selectors
raise `ValueError('invalid_report_input')`. `detail_scope` declares category,
type, offset and `next_offset`. Advance by that returned offset, which accounts
for byte omissions. Order is the original observed order within the group;
later scene edits do not affect reports. There are no further Blender reads,
script executions or diff computations. Existing `g.report()` calls retain
their aggregate scope and return the same report on every call.

In a targeted response, `truncated.total` and the group's `total` count all
observed rows in that group; counts, summary and `observation_complete` still
cover the whole guarded observation. An absent group means no changes were
observed there, not proof that none occurred outside coverage. `omitted` counts
rows absent from this call, including earlier pages. `output_complete` requires
complete observation and no output omissions for the declared scope in this
single call. An observer failure returns the original failure report with no
retrievable details. `next_offset=null` also occurs for an empty/beyond-end page
or when no row fits; inspect totals/reasons and never infer complete coverage
from it alone. Oversized identities remain omitted whole or explicitly marked
`name_truncated`; their UID/pointer identity is preserved.

```python
import json

page = json.loads(g.report(category='modified', datablock_type='objects'))
print(page)
next_offset = page['detail_scope']['next_offset']
if next_offset is not None:
    page = json.loads(g.report(category='modified', datablock_type='objects',
                               offset=next_offset))
```

Fingerprint coverage is deliberately limited: common ID name, user count, fake-user flag, library identity; object transforms, parent/data, display/visibility and
modifier/material-slot/constraint counts; mesh element/material counts and bounded
stored vertex-position/topology hashes; selected
material/light/camera/world/scene settings and collection/node-group counts.
Image coverage is limited to non-loading `source`/`has_data` metadata and common
ID fields. Dimensions and buffers are unknown and never read. An unloaded
file-backed image adds `image_buffer_unknown` to snapshot reasons and makes
`observation_complete=false`; ID counts and observed metadata remain available.
The metadata fields are `FIELDS` and `LENGTHS` in `run_guard.py`. Mesh hashes use
BLAKE2b-256 over indexed stored coordinates, edge endpoints, face loop ranges
and loop vertex/edge indices, once per mesh datablock (including shared and
orphan meshes). A changed hash reports `geometry` on that mesh identity.
A global **65,536-record allowance per snapshot** counts vertices + edges +
polygons + loops; hashing streams constant-size records without copying meshes
or n-gons. Over-allowance meshes are skipped; deadline-interrupted hashes are
discarded. `mesh_geometry_limit`, `mesh_geometry_deadline`,
`mesh_geometry_read_error`, `mesh_edit_mode_unknown` or `mesh_evaluated_unknown`
in snapshot reasons make `observation_complete=false`. Unknown hashes never
establish unchanged geometry or cause a false geometry change when coverage
differs. Existing snapshot/diff time and ID limits still apply.

Custom properties, UVs/attributes, normals, shape-key blocks, node graphs,
modifier settings and evaluated/Edit Mode geometry remain **unknown**. No graph
or mesh refresh, evaluation, conversion, validation or repair occurs. Hashes
compare endpoints: edits restored before exit are invisible; ordering changes
can change the hash, and hash collisions are theoretically possible. A complete
scan with no reported changes means only that these fingerprints were unchanged.
There are no operators, dependency
graph updates, file writes, execution-string interface or external dependencies.
`checkpoint="none"` is the only supported checkpoint; undo, file checkpoints,
rollback and recovery are outside this implementation.

T4's pure tests run with the standard suite. In the temporary official `bpy`
environment run `python -B tests/blender_run_guard.py`, plus the existing T5 and
T11 Blender tests. Linux isolation can use `tests/blender_no_network.py` with
external process limits. The budgets are cooperative and cannot interrupt an
individual Blender read. Cloud fixtures do not establish GUI/Astra behavior.

### T3 synthetic end-to-end demonstration

On Linux, with the official `bpy` 5.2.4 or 5.3.0 wheel installed in a Python 3.13
virtual environment, run from the source checkout:

```sh
python3 -B tools/t3_capture_demo.py --python /path/to/bpy-env/bin/python
```

The command creates a disposable source process with a synthetic translated cube,
extracts base geometry and sends validated JSON bytes over a local pipe to the
standalone client. A separate, isolated Workbench worker renders a top view.
The client checks the expected WORLD_BU vertices, exact PNG silhouette and
analytic pixel calibration, and reports render time and worker peak RSS. By
default the PNG and worker files are removed on exit, including on failure; use
`--output /tmp/cube.png` to retain a verified copy. No network transport or
owner scene is involved. The optional output path is overwritten if it exists.
The checks apply to this synthetic fixture, not arbitrary scenes.

### T3 isolated perspective capture

`capture_perspective` is a standalone Linux context manager using the same
isolated worker, limits and temporary-file lifetime as `capture_orthographic`.
It accepts the same bounded copied triangle/quad `WORLD_BU` geometry; it does
not read a Blender scene. For example:

```python
from aiball3d.isolated_capture import capture_perspective

with capture_perspective(vertices, faces, coordinate_system="WORLD_BU",
                         python_executable="/absolute/path/to/python3.13",
                         temp_dir="/tmp", width=640, height=480,
                         target=(0, 0, 0), camera_direction=(1, -2, 1),
                         margin=0.08) as capture:
    pixel_x, pixel_y = capture.calibration.world_to_pixel((0, 0, 0))
    # Consume capture.png_path within this context.
```

`target` is a world-space look-at point. Supply exactly one of
`camera_position` (a world-space position, each coordinate within ±1000 BU)
or `camera_direction` (a nonzero vector from target toward the camera, with
components within ±1000). The latter fits all supplied vertices by moving
along that ray; `margin` defaults to 0.08 and is a 0–1 fraction added on each
side of the fitted angular span. Manual position does not accept `margin`.
Both paths require all vertices inside the image and strictly between the 0.1
and 20,000 BU clipping planes. Fit distance is capped at 10,000 BU. Each face must have nonzero world-space area, and at least one face must
have nonzero projected area. World Z sets camera up; directions
within approximately 0.57 degrees of vertical are rejected to avoid unstable
roll. These checks happen before the worker launches. Geometry coordinates and
target are bounded to ±1000 BU; image dimensions, geometry, timeout and
runtime restrictions match the orthographic API.

The fixed pinhole camera has a 50 mm lens, 36 mm horizontal sensor, horizontal
sensor fit and square pixels; vertical field of view follows image aspect.
`capture.calibration` is a `PerspectiveProjection` containing actual worker
camera position, orthonormal right/up/forward axes, horizontal half-field tangent
and output dimensions. `world_to_pixel(point)` divides by forward depth and
returns continuous coordinates from the top-left pixel **edge**; pixel centres
are `(i+0.5, j+0.5)`. Points at or behind the camera raise `ValueError`.
Coordinates outside the frame may be returned for other points; this calculation
does not test clipping or occlusion. A pixel identifies a ray, not a unique
world point. Perspective is depth-dependent and has no orthographic 2×4 affine
calibration. Metadata labels the projection and reports clipping planes.

The fixed Workbench flat-shaded PNG is reproducible for the tested runtime;
rendering and float precision can vary across Blender builds and graphics
drivers. This slice does not support camera roll, arbitrary lens/shift, live
Blender or Astra integration, or image comparison.
Full T3 acceptance still includes GUI and `bpy`-wheel coverage of the intended
full API, all-view known-geometry accuracy, and the original state/cleanup and
Cycles-scene requirements in that integration context.

### T3 external packet capture

`aiball3d.external_capture` connects an explicitly supplied
`aiball3d.capture_geometry/1` packet to the isolated Linux capture APIs. The
input is the bounded JSON **bytes** produced by `capture_packet.dumps(packet)`;
`loads` enforces the 1 MiB limit and validates the packet before capture. The
caller supplies the bytes: this API does not extract a scene, use Astra, or
provide a transport. A packet may exceed Astra's response limit.

```python
from aiball3d.external_capture import capture_packet_views, capture_packet_perspective

with capture_packet_views(packet_bytes, python_executable=trusted_python,
                          temp_dir='/tmp', width=640, height=480,
                          views=('front', 'side', 'top'), contact_sheet=True) as result:
    for view, capture in result.views:
        print(view, capture.png_path, capture.calibration, capture.metadata)
    print(result.contact_sheet_path)  # display only; no world calibration

with capture_packet_perspective(packet_bytes, python_executable=trusted_python,
                                temp_dir='/tmp', width=640, height=480,
                                target=(0, 0, 0), camera_direction=(1, -2, 1)) as result:
    capture = result.views[0][1]  # perspective calibration is depth-dependent
```

A single orthographic view is a one-element `views` tuple. Source object/mesh
identities and modifier count are returned as descriptive, untrusted packet
metadata. Each individual capture carries its own calibration and worker
metadata; sheet coordinates are not world coordinates. Existing isolated API
limits, supported framing, destination checks and per-worker timeout apply.
Only an existing directory under the system temporary root and outside the
repository is accepted for `temp_dir`. Output paths remain valid **only inside
the context**; all workers' files and the sheet are cleaned on normal exit,
caller exceptions, partial failure and timeouts. No files are retained by this
API. Errors from packet validation and isolated capture propagate with their
existing fixed codes. Sequential multi-view capture may take up to one timeout
per view, plus cleanup.

### T3 in-session capture

In Blender 5.2 LTS or 5.3 on the main thread, call:

```python
from aiball3d.in_session_capture import capture_scene_views
result = capture_scene_views(list(bpy.context.selected_objects), out_dir=r"C:\Temp\aiball-capture")
print(result)
```

Pass distinct mesh objects in the active view layer and an existing output directory
outside this repository. `views` selects distinct `front`, `side`, `top`; `size`
(16–1024), `margin` (0 to less than 0.5), and `perspective=True` are optional.
Files default to `<view>.png` and must not already exist. Set `unique_run_suffix=True`
to append one fresh run ID to all filenames in the call (`<view>-<run-id>.png`),
so repeated captures can use the same directory. The compact JSON (at most
1,536 UTF-8 bytes) gives paths and calibration in world units and top-left pixel-edge
coordinates; perspective calibration is depth-dependent. A shorter output path may
be needed to fit the cap. Framing uses evaluated viewport mesh vertices; the temporary
scene renders linked objects with their render visibility and modifier settings.
Object and mesh Edit Mode are supported; other modes are rejected. Render handlers
may run, pending depsgraph updates are applied, and a Render Result image may remain.
Partial output files can remain if a render fails. Run the disposable cloud fixture
with `python -B tests/blender_in_session_capture.py` in official bpy 5.2.4 or 5.3.0 / Python 3.13.

### T3 bounded external `view_capture`

`aiball3d.view_capture.view_capture` presents a small subset of the original
T3 interface on the packet seam. It runs **outside Blender** on Linux, with a
trusted official bpy Python executable and caller-supplied packet bytes:

```python
from aiball3d.view_capture import view_capture

with view_capture(packet_bytes, python_executable=trusted_python, temp_dir='/tmp',
                  views=('front', 'side', 'top', 'persp'), size=512, margin=0.08,
                  sheet=True, silhouette=True) as result:
    for name, capture in result.views:
        print(name, capture.png_path, capture.calibration, capture.metadata)
    print(result.contact_sheet_path)  # display only, not calibrated
    for name, path in result.silhouette_paths:
        print(name, path)  # consume or copy inside the context

with view_capture(packet_bytes, python_executable=trusted_python, temp_dir='/tmp',
                  views=('persp',), projection='perspective', size=512,
                  target=(0, 0, 0), camera_direction=(1, -2, 1),
                  out_dir='/tmp/my-capture-output') as result:
    capture = result.views[0][1]  # result name is 'perspective'; depth-dependent mapping
    print(capture.png_path)  # remains available after the context
```

`views` accepts a distinct, ordered subset of `front`, `side`, `top`, and
`persp` for mixed requests; the output retains that order and calls the mixed
perspective view `persp`. The default remains the three orthographic views.
Omit `centre` and `span_x` for automatic orthographic framing (`margin=None`
means 0.08), or supply both for a shared manual frame and omit `margin`.
For a mixed request with no perspective camera arguments, the look-at target is
the centre of the supplied geometry's world-space bounds and the existing
automatic fit uses direction `(1, -2, 1)`. Otherwise provide `target` and
exactly one of `camera_position` (manual) or `camera_direction` (automatic).
The direction points from target toward camera. A supplied `margin` applies to
both automatic fits; manual position or manual orthographic framing requires
it to be omitted. Mixed requests accept either projection setting; each view's
name determines its projection. Single-projection behavior is unchanged:
perspective-only still requires `projection='perspective'`, `views=('persp',)`,
an explicit camera and `sheet=False`, and returns the name `perspective`.

`size` is a square 16–1024 pixel dimension. `sheet=True` produces an ordered,
labelled display-only sheet for orthographic or mixed requests; it has no world
calibration. Individual images remain authoritative. Defaults remain
`sheet=False` and the orthographic view list. `shading='solid'` selects the
existing fixed flat-lit, single-colour Workbench appearance; `backend='auto'`
selects the existing isolated worker. No other shading or backend is provided.

`silhouette=True` adds ordered `(view_name, path)` pairs in
`result.silhouette_paths` (empty by default), including `perspective` for a
perspective capture. Each separate RGBA8 PNG matches its colour image's size,
top-left pixel coordinate system and calibration. Any nonzero source alpha is
opaque white foreground `(255, 255, 255, 255)`; zero alpha is opaque black
background `(0, 0, 0, 255)`. Antialiased alpha therefore counts as foreground.
The colour image and metadata are unchanged; masks have the same context lifetime.

`out_dir=None` keeps all image and sheet paths temporary: they expire on context
exit, including caller exceptions. To retain them, pass an existing absolute
directory, for example `out_dir='/tmp/my-capture-output'`. It must have no
symlink components or `..` components and must be writable. A successful call
publishes the complete set in `out_dir/aiball3d-capture/`. Fixed names are
`front.png`, `side.png`, `top.png`, `persp.png`, the corresponding
`*-silhouette.png` files, and `contact-sheet.png`; source names never enter paths.
The destination subdirectory must not already exist, even as a symlink: a
collision fails without replacing it. Use a fresh output directory for each
capture. Returned paths point to published files and remain valid after context
exit; per-view calibration and metadata remain on the returned capture objects.
The sheet has no calibration, and a mask uses its matching view's calibration.

At most nine files are published: four colour images, four masks and one sheet.
Each view is at most 1024×1024 pixels; a sheet is at most 4096×1047 pixels.
Each published file is limited to 20 MiB. The existing scratch and worker
limits still apply. A private staging directory is created before workers start,
and a Linux no-replace directory rename publishes the complete set at once.
Destination, collision, staging, size and publication errors use the fixed
`CaptureError('capture_output')` code; worker errors keep their existing codes.
Failure before publication removes this capture's staging files and scratch;
pre-existing files are preserved. Once the result is yielded, publication is
complete, so a caller exception leaves published files in place while scratch is
still cleaned. The destination must not be concurrently modified by another
process during the call.

`targets` and perspective-only sheets are rejected. Invalid adapter options raise `ValueError`; packet and
worker errors retain their existing fixed codes. Source identities are untrusted
descriptive metadata. Individual images carry calibration and metadata.
Single-object packets represent one original base mesh without evaluated modifiers.
Multi-object packets use the explicitly bounded visibility policy described below. The existing geometry, runtime,
scratch, timeout and output bounds described above apply. There is no Windows
renderer, new shading backend, Astra protocol change or live Blender launcher.
This bounded external interface does not complete original T3 GUI/Cycles and
end-to-end acceptance, and does not decide how packets cross the live boundary.


### T3 explicit multi-object transfer

In Blender 5.2 LTS or 5.3 / Python 3.13 on the main thread, copy an explicit, nonempty
list or tuple of original mesh objects and serialize it for an external client:

```python
from aiball3d.multi_capture_geometry import extract_capture_geometries
from aiball3d.capture_packet import dumps
packet = extract_capture_geometries([obj_a, obj_b])
payload = dumps(packet)
```

The `aiball3d.capture_geometry_set/1` envelope has an ordered `objects` list
of complete, unchanged `aiball3d.capture_geometry/1` records. `dumps`, `loads`
and the existing external `view_capture` accept both schemas. Single-object
behavior remains unchanged. On multi-object results `sources` contains ordered
untrusted source object/mesh identities, modifier counts, and half-open
`vertex_range` and `face_range` offsets in the combined geometry; the legacy
singular source fields are `None`. Identities use Blender session UIDs, not
persistent or authenticated identifiers. One calibrated image contains all
geometry, but pixels do not identify objects.

Multi-object extraction requires every target to be visible for rendering and
in the active view layer. It refuses object render/viewport/camera restrictions,
view-layer hiding, missing or excluded targets, collection render/viewport
restrictions, layer collection hiding, exclusion, holdout and indirect-only
paths. Every collection path to a target must be unrestricted: one hidden path
makes the result ambiguous and is refused even if another path is visible. Any
active local view in any open 3D View is refused. Traversal is capped at 4,096
layer collections, 100,000 collection-object entries and 4,096 screen areas;
unknown or over-limit visibility fails closed. No target is silently omitted.
The existing extractor's scene/view-layer membership checks also fail closed
when same-named linked objects cannot be resolved unambiguously.

The envelope is limited to 32 distinct objects, 4,096 vertices, 8,192 faces,
32,768 loops, 32,768 edges, 77,824 combined vertex/edge/face/loop records and
1 MiB encoded JSON. The limits and 0–2 second cooperative extraction budget
apply across all targets. The unchanged base-mesh, transform and geometry
restrictions apply to each object. There is no graph refresh, operator, scene
mutation or worker process in extraction. Any failure discards the entire
result. A packet fitting 1 MiB can still exceed Astra's documented 16,000-byte
encoded result limit; no Astra transport is supplied here.

Explicit `targets` remain unsupported by the external `view_capture`; the
source objects are selected by the extractor and supplied via packet bytes.
There is no implicit scene or selection fallback when `targets=None`. The
multi-object packet uses the same external views, silhouettes, sheets,
persistent output and cleanup rules as single-object packets.

## Continuous verification

The continuous verification workflow in the development repository runs on main
pushes and PRs targeting main in a two-version Ubuntu matrix with Python 3.13
and the official PyPI `bpy==5.2.4` and `bpy==5.3.0` wheels (no full Blender
archive in CI; `fail-fast: false`). Distro EGL/Mesa libraries provide headless
software rendering for the capture suites. Each matrix job runs the Astra
standard-library loopback tests, checks actual Python (`3.13`), `bpy`
distribution, Blender and `aiball3d._compat.is_supported_runtime` versions, runs
the complete pure suite, then runs the Blender suite entrypoints separately:

- `tests/blender_api_probe.py`
- `tests/blender_mesh_audit.py`
- `tests/blender_lines_scan.py`
- `tests/blender_node_modifier_dump.py`
- `tests/blender_run_guard.py`
- `tests/blender_scene_digest.py`
- `tests/blender_spatial_adapter.py`
- `tests/blender_in_session_capture.py`
- `tests/blender_s7.py`
- `tests/blender_reference_assertions.py`
- `tests/blender_anim_audit.py`
- `tests/blender_s8.py`
- `tests/blender_motion_check.py`
- `tests/blender_shot_check.py`
- `tests/blender_camera_contact_sheet.py`
- `tests/blender_rigging.py`

The workflow invokes each entrypoint directly so additions are included without
historical count assertions. `blender_no_network.py` is the seccomp launcher,
not a suite. Older T3 packet/worker integration and spike scripts remain separate
supported checks, outside this suite set. Every invocation
uses the existing inherited network-denial filter, 8 GiB address-space limit,
180 CPU seconds, 8 MiB file-size limit (16 MiB for the pure suite's deliberate
oversize-file fixture), no core dumps, 256 file descriptors and
a 240-second wall timeout. Pip caching, obsolete-run cancellation, a 12-minute
per-job timeout and full action commit pins bound cost and dependencies; the
earlier manual pinned-archive `workflow_dispatch` job has been removed.

**Windows Blender 5.3 display note:** Blender 5.3 defaults to the Vulkan GPU
backend on Windows. If Blender 5.3 renders black or garbled displays on Windows,
start Blender with `--gpu-backend opengl`, or switch **Preferences > System >
GPU Backend** to **OpenGL** where available and restart. Headless Linux cloud CI
tests do not establish Windows GPU compatibility or display-backend behavior.

## Animation Package 1: static anim_audit and S8

```python
from aiball3d.anim_audit import anim_audit
report = anim_audit(objects, checks=("bindings", "curves", "nla", "drivers", "constraints"),
                    max_items=64, budget_s=0.1)
```

`objects` must be a list/tuple of 1–8 distinct live Object references in the current
scene and view layer. Camera data owners are included once, separately from their
Objects. PoseBone channels belong to the Armature Object. No selection fallback.
Requires Blender 5.2 LTS or 5.3 on its main thread; Edit Mode is refused. `checks` is a
nonempty unique list/tuple subset of the five names above; `max_items` is an integer
0–64 and `budget_s` a finite number 0–2. No dynamic/evaluation option exists.
Importing the module does not import bpy. No `__init__.py` export is added.

This tool reads stored metadata only. It never steps/restores frames, acquires or
refreshes a dependency graph, evaluates F-Curves/drivers/paths, invokes operators,
ensures bags, writes files or mutates/repairs animation. Pending changes remain
pending; cached validity flags have unknown freshness. Linked, overridden and
shared IDs are reported with identity, users and ownership claims, never localized.
Only fixed Blender RNA fields and the fixed script-owner custom property are read;
unhandled curve paths are literal data, never resolved. Driver expressions are unread.

The JSON **string** uses `schema="blenderbot.result/0"`, `tool="anim_audit"`, `ok`,
`blender_version`, `library_version`, `elapsed_s=null`, `checks_run`, `summary`,
`data`, `error`, and `truncated={shown,total,complete,reasons,narrow_by}`.
`ok` means execution succeeded. It is not an animation verdict. Each whole detail
row has `{code,verdict,subject,observed,expected,reason}`. `UNKNOWN` metadata rows
make no artistic assertion. Binding PASS checks slot membership and compatible ID
type; missing/mismatched slots FAIL. Empty bound bags WARN. Required absent targets
or subtargets on the supported enabled constraints and invalid enabled Armature
modifier bindings FAIL structurally. Muted/zero-influence constraints do not fail
for missing targets. Supported target checks are Copy Location/Rotation/Scale/
Transforms, Track To, Damped/Locked Track, Stretch To, Child Of and explicit-target
IK. Targetless IK is UNKNOWN; other constraint types' target semantics are UNKNOWN.
Stored invalid constraint flags WARN; stored true flags never certify solver success.

Active and NLA bindings traverse all slots/layers/keyframe strips/matching bags,
not only the first bag. Curves report literal path/index, mute, key/sample counts,
Action-time range, interpolation/handle types and modifier metadata. Action IDs
include users/library/override and `aiball3d_animation_owner` claims. NLA reports
track/strip identity, mute/solo, independent Action/slot, both time ranges, scale,
repeat, blend, extrapolation, influence and animated time/influence flags. Nested
or transition NLA forms are UNKNOWN and reduce observation completeness. This is
not an NLA compositor. Driver rows contain stored validity, type and bounded
variable target IDs/paths; no expression or effective-motion inference.

Raw keys outside scene range WARN **in Action time**, even when an NLA mapping
would put them inside. Flat keys can be holds; large Euler deltas can be spins.
Both WARN without effective-motion FAIL. Registered handler counts are facts,
without attributing unbaked or handler-only motion. Shape keys, material/node
animation, recursive dependencies and evaluated motion are explicitly outside scope.
Scene range/current frame/subframe, FPS/base, seconds per frame and unit settings
are retained; distances use world BU and angles radians, with no implicit conversion.

The output cap is **3,072 UTF-8 bytes** with deterministic ordering and whole-row
omissions. A shared **4,096-record** traversal limit counts owners, slots, layers,
strips, bags, curves, keys/samples, modifiers, bones, constraints, variables and
targets. Time/record limits are checked inside traversal loops. A cooperative
budget cannot interrupt an individual RNA read. `summary.observation_complete`
and `summary.output_complete` are independent; `truncated.complete` requires both.
`summary.verdict_counts` retains observed issue totals even if detail is omitted.
On partial observation these counts and `observed_rows` are labeled lower bounds
and `truncated.total=null`; otherwise total is the known number of result rows.
There is no overall clean/PASS statement on partial coverage. Text over 96
characters is represented as `{text: prefix, truncated: true}` while retaining UID.
Controls/multibyte strings are safely JSON-escaped. Reasons include `budget`,
`scan_limit`, `unsupported_nla_strip`, `item_limit`, `text_limit` and `bytes`.
Narrow `objects`/`checks` to retrieve omitted detail; no disk report or paging cache.

Errors return `ok=false`, with fixed `error.type`: `invalid_input`, `invalid_object`,
`duplicate_object`, `stale_object`, `object_not_in_view_layer`, `edit_mode`,
`main_thread_required`, `unsupported_blender`, `blender_unavailable`, `backend_error`.
No raw traceback is returned. A zero budget returns partial observation, not a clean result.

[S8](../skills/blender-animation-workflow/SKILL.md) covers studio blocking,
breakdowns, interpolation/easing, secondary motion, slotted Actions, safe loops,
existing-rig controls, separate camera/lens owners, persistence and verification.
The independently implemented [workshop example](../examples/animate_workshop.py)
creates a hinge, orbit pivot, camera and aim Empty without changing scene.camera,
range/FPS, frame, selection or unrelated IDs. It uses T1, T4 and T5 source tags;
reruns require its explicit returned manifest. `key_control_bone` is an explicitly
scoped local-X control example, not a generic rig animator. It refuses connected/
locked controls, foreign/shared animation and NLA/drivers; it preserves constraints,
rest pose, rotation mode, weights and unrelated channels. No render/reset/auto-bake.
Run `result = demonstration()` and then `demonstration(result['manifest'])` in the
existing authorized Blender session. After reload explicitly re-identify and
authorize IDs before rebuilding the manifest. Markers alone confer no authority.

Pure tests: `python3.13 -S -B -m unittest discover -s tests -t .`.
Isolated official `bpy==5.2.4` / `bpy==5.3.0` entrypoints: `tests/blender_anim_audit.py` and
`tests/blender_s8.py`. These include evaluation sentinels, independent preservation
snapshots, ownership refusal and scratch save/reload. Cloud tests do not certify
Windows/Astra GUI playback. Packages 2 and 3 add the sampled checks below.
Loop-seam verdicts remain outside the implemented interface.


## Animation Package 2: explicit motion_check

```python
from aiball3d.motion_check import motion_check
report = motion_check(
    [{"object": live_object, "bone": None, "point": "local", "local": [0, 0, 0]}],
    frames=[1, 6, 11], allow_evaluation=True, floor_z=0,
    contacts=[{"probe": 0, "start": 1, "end": 11,
               "height_tolerance": 0.01, "slide_tolerance": 0.02}],
    max_speed=2, max_angular_speed=3, tolerance=0.001, budget_s=2.0)
```

Exact signature: `motion_check(probes, *, frames, allow_evaluation=False,
floor_z=None, contacts=(), max_speed=None, max_angular_speed=None,
tolerance=0.001, budget_s=2.0) -> str`. Requires Blender 5.2 LTS or 5.3, its main thread,
and explicit non-Edit-Mode objects in the current scene and view layer. No eager
bpy import, selection fallback, expression execution or public export change.

`allow_evaluation` must be the literal `True`: otherwise fixed error
`evaluation_not_authorized` precedes imports, validation and all evaluation.
This acknowledges evaluation effects; it does not replace task authorization.
Other invalid requests fail before frame stepping or graph access. There is no
animation editing, localization, auto-fix, retry, file output, render or bake.

`probes` is a list/tuple of 1–8 exact dictionaries with the four keys shown above.
`point="origin"` requires `bone=None, local=None`; `point="local"` requires
`bone=None` and three finite local coordinates. Both use evaluated matrix_world.
`point="head"`/`"tail"` requires a literal existing PoseBone name and `local=None`;
world position is evaluated rig matrix_world @ evaluated pose head/tail. Rotation
uses the evaluated Object matrix or rig matrix_world @ PoseBone.matrix. Repeated
identical probes are refused; multiple distinct landmarks on one object are valid.
Object UID/name/ID type, library, override and user count accompany each motion row.
No skin, sole, bounding-box, child-mesh or automatic deform-bone measurement.

`frames` is a list/tuple of 1–32 distinct finite numbers in the inclusive scene
range, sorted internally without dropping beats. Fractions use floor(frame) plus
subframe, including negatives. Official 5.2.4 and 5.3.0 clamp Scene.frame_start to zero:
negative requests outside its actual range are therefore refused; the private
stepper's negative-fraction math is tested separately on real bpy. Restoration
also handles Blender reporting negative time with a negative subframe. Seconds per
frame is fps_base/fps, speeds are world BU/s and rad/s, positions world BU and
angles radians. Scene range/current frame/subframe, FPS/base and unit scale are
retained; a 0.01 scene scale does not convert BU to metres.

`floor_z=None` disables floor checks. Otherwise minimum sampled point Z must be
at least floor_z minus finite nonnegative `tolerance`. Optional speed limits must
be finite and positive. `MOTION` rows are descriptive UNKNOWN facts: per-axis
[min,max] spans, sampled minimum Z, maximum interval linear/angular speed, and
worst frame/pair witnesses. Speed uses actual sorted frame intervals, not an
assumed adjacent-frame spacing. Quaternion difference is normalized and sign
invariant, 2*acos(clamp(abs(dot(q0,q1)),0,1)). Zero/singular, reflected,
nonuniform or sheared rotations are UNKNOWN while valid positions remain usable.
One sample cannot establish speed. Full turns and missed between-sample events
can alias to zero: no no-animation, generic Euler, IK reach or handler-cause FAIL.

`contacts` has at most eight exact dictionaries, as shown. Probe index is zero
based; start < end must both appear in frames (at least two samples per interval).
Each interval compares horizontal displacement to its own start point, never to
another episode or an inferred first-N near-floor list. Height deviation is from
floor_z when provided, otherwise that interval's initial Z. Separate slide/height
rows use their respective finite nonnegative tolerances. No rounding precedes
checks, moving-support contact model or physical contact inference.

Floor, speed, angular-speed and contact PASS applies only to all requested samples
for that predicate. A measured counterexample can FAIL even in partial coverage;
unobserved/insufficient data is UNKNOWN. Geometry Nodes, cloth, fluid, soft body,
dynamic paint, particles and rigid-body dependencies detected in a bounded stored
parent/known-constraint-target scan are conservatively UNKNOWN. The dependency scan
caps at 64 Objects/256 records per probe; exceeding it is UNKNOWN. It does not
certify arbitrary indirect simulations, driver dependencies or solver correctness.

Private `_animation_sampling.py` validates identities once and reacquires original
and evaluated IDs after each frame_set/graph refresh. Object replacement/deletion,
rig-data/bone replacement or changed scene/view-layer context stops sampling.
Handler changes to FPS/base/range or the requested sample time also stop the scan
to avoid mislabeling measurements; those handler changes are not rolled back.
No evaluated RNA is retained between frames. Existing handler lists stay installed
in order: none are called manually, suppressed or removed. `budget_s` is finite
0–2 seconds and cooperative, checked before/after evaluations; one evaluation may
block beyond it. Budget exhaustion returns partial coverage, with no retry.

`data.sampling` records original/final frame/subframe, four registered handler
counts, `evaluation_occurred`, `restoration_attempted`, `restoration_succeeded`,
`restoration_error`, and `scene_side_effects="possible_not_rolled_back"`.
Restoration runs in finally outside the deadline, including after timeout/error.
Even a zero budget attempts restoration, which itself evaluates and can run handlers.
Time restoration is not scene rollback; handler mutations survive. A restoration
failure does not replace the original sampling error. Blender can log and swallow
Python handler exceptions: the tool cannot intercept those as Python exceptions.
Selection/mode are not changed by tool code; arbitrary handlers may change them.

The existing JSON-string envelope and 3,072 UTF-8-byte cap apply. `ok` is execution
success, not an artistic verdict; `checks_run` lists enabled predicates.
`data.requested_samples`/`completed_samples` count frames, and motion rows give
per-probe position counts. Rows use `{code,verdict,subject,observed,expected,reason}`.
Omissions remove whole rows; known verdict counts remain in summary. Observation
and output completeness are separate; partial totals are null with observed lower
bounds labeled. Narrow probes/frames/contacts to retrieve omitted rows. Names over
64 characters are marked `{text,truncated:true}`, controls safely escaped, UID retained.
No disk spill or paging cache. There is no overall clean/PASS verdict.

Fixed errors include `invalid_input`, `invalid_probe`, `invalid_contact`,
`invalid_object`, `invalid_bone`, `duplicate_probe`, `stale_object`,
`object_not_in_view_layer`, `frame_out_of_range`, `invalid_time_settings`,
`edit_mode`, `main_thread_required`, `unsupported_blender`, `blender_unavailable`,
`identity_changed`, `context_changed`, `time_settings_changed`, `sample_time_changed`,
`nonfinite_evaluation`, `evaluation_error`,
`restoration_failed`, `restoration_mismatch` and `backend_error`. No raw tracebacks.
Partial reasons also include `budget`, `rotation_ambiguous`, `dependency_limit`,
`history_dependent_simulation`, `unmeasurable_velocity`, `numeric_range`,
`text_limit` and `bytes`.

The [workshop example](../examples/animate_workshop.py) exposes separate opt-in
`verify_motion(manifest, allow_evaluation=True)` for its hinge tip and camera path;
build/demonstration never invoke it implicitly. There are no inferred thresholds.
Implementation independently adapts evaluated-pose and interval-velocity ideas from
[EL4CTEO's MIT loop checker](https://github.com/EL4CTEO/blender-skills/blob/b1b21dfb73bc40b874ebf2aa12645931bfed3523/skills/blender-animation/scripts/loop_check.py).
No code copied, Action rebinding, loop-seam interface or automatic fixes.

Tests: `tests/test_motion_check.py` (pure) and `tests/blender_motion_check.py`
(official `bpy==5.2.4` or `bpy==5.3.0` on Python 3.13, seccomp network denial and resource limits).
Cloud numeric acceptance does not certify Windows/Astra playback, responsiveness,
third-party rigs or GUI session handlers. Package 3 is described below.


## Cinematic camera verification — `shot_check` and `camera_contact_sheet`

`shot_check(camera, subjects, *, frames, cuts=(), phases=(), beats=(),
measure_subject_framing=False, max_phase_avg_speed=None,
max_phase_peak_speed=None, max_projected_size_rate=None,
allow_evaluation=False, margin=0.05, max_speed=None,
max_angular_speed=None, budget_s=2.0)` returns compact JSON.
Import from `aiball3d.shot_check`; the sampling and restoration contract,
frame/probe limits, handler caveats, units and output rules match `motion_check`
above. A single explicit live camera and 1–8 declared subject probes are required.
The caller must acknowledge evaluation. `margin` is normalized and in [0, 0.5);
optional positive speed limits are BU/s and rad/s, using actual FPS and frame
intervals. Cuts are at most 32 explicit integer scene-frame boundaries. A pair
spanning a cut is excluded from camera motion; a cut without both neighboring
integer frames sampled reports limited coverage. Markers and scene.camera do not
imply cuts or camera switches; use a separate call for each camera.

Callers not supplying `phases`, `beats`, `measure_subject_framing` or pacing
thresholds receive identical row order and behavior. When supplied, `phases`
accepts up to 16 distinct `{"name", "start", "end"}` intervals (plus optional
`max_avg_speed`, `min_avg_speed`, `max_peak_speed`) and reports time-weighted
average speed (`sum(dist)/sum(dt)`), peak speed and excluded cuts (`PHASE_PACING`).
`beats` accepts up to 32 distinct frame numbers or `{"frame", "name",
"max_speed_change"}` dicts and reports approaching/leaving speeds and delta
without bridging cuts (`BEAT_PACING`). `SUBJECT_FRAMING` reports camera-to-subject
distance (BU) for all valid probes plus evaluated bounding-box projected size,
normalized screen coverage (`[0,1]^2`) and rate of change (`screen_fraction/s`)
for non-empty mesh subjects; non-mesh/empty/behind/straddling subjects report
explicit `UNKNOWN`/unavailable reasons. Objective measurements without caller
thresholds remain `UNKNOWN` (no automatic artistic pass/fail).

Point rows provide normalized position, camera-space depth, four edge margins,
clip and safe-frame predicates, plus subject hide flags. They apply to declared
points only: `occlusion` is `not_checked`, and in-frame does not prove that an
actor or any pixels are visible. Hide flags are facts rather than a visibility
solution. Blender's evaluated camera projection accounts for sensor fit, shift,
resolution and pixel aspect. Perspective and orthographic full-frame projections
are supported; panorama, multiview, render borders and scaled/sheared camera
transforms are UNKNOWN. Rotation uses full quaternions including roll, and
shortest-angle sampling can miss full turns. Unspecified speed thresholds give
facts/UNKNOWN, never a universal cinematic pass.

`camera_contact_sheet(camera, frames, *, out_dir, allow_evaluation=False,
tile_width=320, tile_height=None, columns=4, labels=None,
filename="camera_contact_sheet.png", engine="BLENDER_WORKBENCH", budget_s=10.0)`
(from `aiball3d.camera_contact_sheet`) renders 1–32 explicit camera frames
using the actual camera perspective and display aspect ratio, assembling one
labeled RGBA8 PNG outside the repository without writing per-frame artifacts into
`out_dir`. Requires `allow_evaluation=True`, restores frame/subframe and temporary
render settings in `finally` (handler side effects and `Render Result` remain),
and returns a capped 3,072-byte JSON report identifying saved output and capture
completeness.

The [camera example](../examples/animate_camera_shots.py) creates separate follow,
orbit and dolly-with-hold setups. It refuses name collisions and returns a live
manifest; rerunning with that manifest validates identities and performs no writes.
`verify` is separate and explicitly acknowledges evaluation. Tests are
`tests/test_shot_check.py`, `tests/test_camera_contact_sheet.py`,
`tests/blender_shot_check.py` and `tests/blender_camera_contact_sheet.py`.


## Image cropping & turnaround-sheet splitting — `image_crop` and `split_sheet`

[`aiball3d/image_crop.py`](../aiball3d/image_crop.py) lets agents inspect reference
sheets and viewport captures at low token cost before cropping individual panels
or high-detail zoom regions into deterministic PNGs outside the repository. See
[Image cropping skill](../skills/image-cropping/SKILL.md) for workflow recipes.

### Python API and CLI

```python
from aiball3d.image_crop import (
    inspect_image,
    detect_panels,
    image_overview,
    crop_image,
    split_sheet,
)

info = inspect_image("/external/sheet.png")
ov = image_overview("/external/sheet.png", out_dir=tmp_dir)
panels = split_sheet("/external/sheet.png", out_dir=tmp_dir, mode="auto", trim=True)
zoom = crop_image(
    "/external/sheet.png",
    out_dir=tmp_dir,
    boxes={"head": [0.05, 0.08, 0.25, 0.35]},
    coord_mode="norm",
)
```

- `inspect_image(image_path, *, backend="auto")`: header-only inspection of
  **PNG, JPEG, WebP, and BMP** (`width`, `height`, `format`, `file_bytes`,
  `decode_backend`, `vision_tokens`, and `recommended_workflow`).
- `detect_panels(image_path, *, min_panel_frac=0.04, max_panels=16, bg_tolerance=18, backend="auto", budget_s=10.0)`:
  read-only detection of panel boxes in reading order (writes no files).
- `image_overview(image_path, *, out_dir, max_dim=768, grid=10, coord_labels="norm", detect=True, min_panel_frac=0.04, max_panels=16, bg_tolerance=18, filename="overview.png", overwrite=False, unique_run_suffix=False, backend="auto", budget_s=10.0)`:
  writes one compact overview PNG with a coordinate ruler (`norm`, `px`, or `none`)
  and optional `P1..Pn` panel outlines. Set `unique_run_suffix=True` (CLI
  `overview --unique-run-suffix`) to append a fresh run ID before `.png` for each
  call. By default the original filename is used and existing output is refused.
- `crop_image(image_path, *, out_dir, box=None, boxes=None, coord_mode="px", trim=False, trim_pad=8, trim_tolerance=18, max_dim=None, prefix="crop", overwrite=False, backend="auto", budget_s=10.0)`:
  crops one box (`[x0, y0, x1, y1]`) or up to 32 named/list boxes.
- `split_sheet(image_path, *, out_dir, mode="auto", cols=None, rows=None, col_splits=None, row_splits=None, names=None, trim=True, trim_pad=8, trim_tolerance=18, max_dim=None, min_panel_frac=0.04, max_panels=16, bg_tolerance=18, prefix="panel", overwrite=False, backend="auto", budget_s=10.0)`:
  splits a turnaround or multi-view sheet either automatically (`mode="auto"`,
  detecting spanning divider lines recursively and clean gutters on uniform or
  studio-gradient backgrounds) or explicitly (`mode="grid"` using `cols`/`rows`
  or strictly increasing normalized fractions `col_splits`/`row_splits` in `(0, 1)`).
- CLI subcommands: `python -B -m aiball3d.image_crop {inspect,detect,overview,crop,split} ...`
  prints compact UTF-8 JSON to stdout and returns exit code 2 with JSON on stderr
  on `ImageCropError`.

### Coordinate conventions & source recovery

- All boxes use **top-left pixel coordinates, right/bottom-exclusive**
  (`0 <= x0 < x1 <= width`, `0 <= y0 < y1 <= height`), or normalized `[0, 1]`
  fractions (`coord_mode="norm"`).
- Each output metadata entry records `requested_box_px`, `box_px`, `box_norm`,
  `trimmed`, `crop_size`, `output_size`, `scale = [sx, sy]`, `file_bytes`, and
  `vision_tokens` (`patch28` and `tile512_high`).
- Recover exact original sheet pixels from any cropped or downscaled output pixel
  `(crop_x, crop_y)` via `source_x = box_px[0] + crop_x / scale[0]` and
  `source_y = box_px[1] + crop_y / scale[1]`.

### Backends, bounds, and safety

- Pure Python standard library at import time (`backend="stdlib"` decodes PNG
  color types 0/2/3/4/6 across 1/2/4/8/16-bit and Adam7 interlacing, plus
  uncompressed 24/32-bit BMP; encodes deterministic RGB8 or RGBA8 PNG).
- Inside Blender 5.2 LTS / 5.3, `backend="auto"` (or `"imbuf"`) uses Blender's
  built-in `imbuf` module to decode PNG, JPEG, WebP, BMP, TIFF, TGA, and EXR
  without creating `bpy.data.images` datablocks and frees buffers in `finally`.
- Outside Blender, if Pillow is installed in the host Python environment,
  `backend="auto"` (or `"pillow"`) uses it automatically for JPEG/WebP/etc.;
  otherwise PNG and 24/32-bit BMP work natively with zero third-party packages.
- Bounds & safety: `MAX_FILE_BYTES = 64 MiB`, `MAX_DIMENSION = 16,384 px`,
  `MAX_PIXELS = 67,108,864`, `MAX_CROPS = 32`, `MAX_PANELS = 32`, cooperative
  `budget_s` in `(0, 120]`. Output paths inside the repository root, symlinks,
  source overwrites, unsafe crop names, and existing files when `overwrite=False`
  are rejected (`ImageCropError` codes: `invalid_input`, `file_not_found`,
  `file_too_large`, `image_too_large`, `unsupported_format`, `decode_failed`,
  `output_in_repo`, `output_exists`, `source_overwrite`, `budget_exceeded`,
  `io_error`).
- Tests: `tests/test_image_crop.py` (pure) and `tests/blender_image_crop.py`
  (`imbuf` PNG/JPEG/WebP on official `bpy==5.2.4` and `bpy==5.3.0`).
