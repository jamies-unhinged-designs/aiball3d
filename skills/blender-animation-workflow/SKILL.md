---
name: blender-animation-workflow
description: Author persistent camera, object, mechanical and existing-rig control animation safely in Blender 5.2 LTS and 5.3, then inspect stored bindings with anim_audit and explicitly authorized motion with motion_check.
---
# S8: Blender animation workflow
Use [S7](../blender-script-build/SKILL.md) for one reproducible script,
[S1](../blender-5x-api/SKILL.md) for uncertain APIs and
[S6](../astra-operations/SKILL.md) for authorized live Astra operations.
Target Blender 5.2 LTS and 5.3 / Python 3.13, on its main thread. Keep the existing Bridge.
This skill authors native Actions/constraints; it is not an execution system.
1. Declare the objects/control bones, channels, coordinate spaces, beats, duration,
   scene range/FPS and acceptance expectations. Distances are world BU, angles
   radians; seconds per frame is `fps_base/fps`. Do not silently relabel BU as metres.
2. Preflight every intended change before mutation. Use an explicit manifest of
   live IDs, expected types and allowed channels, plus a stable script-owner marker.
   Markers, names and T5 tags are claims, not authority. Refuse coincident names,
   stale/wrong-scene IDs, linked/override/shared data and foreign/shared Actions.
   Re-identify IDs after reload/reconnect; do not recover authority from a prefix.
3. Refuse conflicting NLA/drivers and attempts to edit foreign constraints. Existing
   rig constraints can remain while explicitly authorized controls are keyed.
   Never clear animation_data, purge orphans, remove slots globally, delete an
   existing rig, or change an unowned rig's rotation mode/rest pose. Preserve other
   channels, constraints, modifiers, bones and weights. Copy/rebind only under a
   separately explicit task. Scene range/FPS changes need explicit conflict checks.
4. Block major poses with explicit `CONSTANT` interpolation on the authored keys;
   do not change global keyframe preferences. Add breakdowns to establish arcs,
   anticipation and spacing. Review beats before adding polish.
5. Set `LINEAR` for constant-rate mechanical rotation or travel; choose `BEZIER`
   for easing. Set handle types explicitly (`AUTO_CLAMPED` reduces scalar overshoot,
   not geometric/constraint collisions). Preserve deliberate holds. Add small
   overlapping secondary movement/settle only on authorized channels, then review.
6. Use Euler for a declared single-axis hinge/spin. For quaternion authoring, normalize
   each `(w,x,y,z)` and flip its sign when its dot with the previous key is negative.
   Quaternion components interpolate as F-Curves; this does not guarantee SLERP.
   Keep the chosen rotation mode; large Euler deltas may be intentional turns.
7. For FK/basic controls, key the chosen PoseBone's local location or rotation using
   its existing mode. Pose paths belong to the armature **Object**, not Armature data.
   Account for parent/rest transforms and constraints; local channels are not world
   endpoints. Refuse locked/connected location controls. Do not generate rigs,
   retarget, paint weights, implement generic IK/FK switching or infer IK reach.
8. Camera transform keys belong to its Object; lens keys belong to Camera data,
   with separate explicit Actions/slots. Use an owned aim Empty and a tested
   `TRACK_TO` with `TRACK_NEGATIVE_Z`, `UP_Y`; reject coincident camera/target.
   `DAMPED_TRACK` has no `up_axis`. Orbit only explicitly owned camera/pivot objects;
   preserve the subject. Do not delete objects by prefix or change scene.camera implicitly.
## Slotted Actions and safe reruns
Blender 5.2 LTS and 5.3 have no `Action.fcurves`. Create a private Action, a compatible slot
(`OBJECT` for transforms/pose, `CAMERA` for lens), a keyframe strip and its bag:
```python
action = bpy.data.actions.new("AuthorizedClip")
slot = action.slots.new(id_type=owner.id_type, name=owner.name)
strip = action.layers.new("Main").strips.new(type="KEYFRAME")
bag = strip.channelbags.new(slot)
ad = owner.animation_data_create()
ad.action = action
ad.action_slot = slot
fc = bag.fcurves.new(data_path="location", index=0)  # Object example only
p = fc.keyframe_points.insert(1, 0)
p.interpolation = "LINEAR"
fc.update()
```
Run this only after the complete ownership preflight. Never assign an Action to
inspect it. On rerun verify exclusive Action use and exact slot membership/type,
then alter only manifest-authorized curves. Preserve unrelated channels. Native
`owner.keyframe_insert`/`pose_bone.keyframe_insert` work after explicit binding;
never let insertion implicitly choose or replace a foreign Action/slot.
For inspection traverse every layer → keyframe strip → matching bag; the
`action_get_channelbag_for_slot` helper returns only the first matching bag.
NLA strips have independent Action/slot bindings and scene-to-Action remapping.
Driver presence and stored constraint validity prove neither cause nor solver success.
## Loop conventions, persistence and verification
For an N-interval full orbit, author 0 and 2π at frames 1 and N+1 with linear
interpolation. Preview 1..N to omit the duplicate boundary. For cyclic poses,
author matching boundary transforms and compatible tangent directions deliberately;
root travel may intentionally differ. A CYCLES modifier is not exported baked motion.
These are authoring conventions: static inspection does not measure loop seams,
velocity spikes, evaluated contact or between-frame continuity. No automatic repair.
Keep Actions explicitly bound so they persist through save/reload; validate in
scratch storage with scripts disabled. Handlers/procedural frame scripts do not
themselves persist as baked Action motion. Bake only when playback/export requires
it, to explicitly owned output under scoped authorization; sample/compare before
and after, account for spaces/parents and avoid double transforms. Never bake in audit.
General export baking and retargeting remain deferred.
Run the build under T4 `guard(..., checkpoint="none")`, tag output with T5 source
locations, then independently snapshot animation/constraints/rig state to prove
preservation. T4 has no rollback and does not comprehensively fingerprint animation.
Use `from aiball3d.anim_audit import anim_audit` on 1–8 explicit live Objects.
Parse its JSON string; inspect errors, verdict counts and both observation/output
completeness. Narrow objects/checks for omitted rows. PASS covers stated structural
predicates only; no static report guarantees playback, artistic quality or framing.
Use `motion_check(probes, frames=[...], allow_evaluation=True)` only after explicit
sampling authorization: frame/graph evaluation and restoration can run handlers.
Declare 1–8 object origin/local or literal bone head/tail points, 1–32 scene frames,
optional speed limits/floor, and contact intervals with endpoints in those frames.
Contact drift uses each interval's start; height uses the floor or starting Z.
Parse completeness and witnesses; points are not skin/soles and sparse samples can
miss full spins/events. Restoration attempts time only; side effects may remain.
No automatic retry, bake or fix. `shot_check(camera, probes, frames=[...],
allow_evaluation=True)` checks declared points against evaluated perspective or
orthographic safe frame and clipping, and camera movement against caller limits.
Pass explicit integer cut boundaries; ordinary timeline markers do not imply cuts.
Use separate calls for camera switches. Point framing does not establish occlusion
or whole-object visibility. Check completeness and narrow samples to retrieve rows.
For scoped live playback follow S6; cloud/headless tests do not certify GUI rigs.

## Camera animation review recipe
Use this bounded loop to review and refine an existing camera animation without
modifying foreign animation, Astra Bridge or installed add-ons:
1. **Inspect the existing camera animation statically first.** Under S6, resolve
   the exact camera Object, camera data, constraint/parent targets, subjects,
   scene range, `fps`/`fps_base`, aspect settings and existing
   `scene.timeline_markers` by live name and `session_uid`. Call
   `anim_audit([camera, ...])` (no evaluation or frame stepping) to inspect
   slotted Action bindings, curve paths/interpolation/handles, NLA, drivers,
   constraints and ownership markers before planning any change.
2. **Declare phases, beats, cuts and subject probes explicitly.** Record story
   beat frames (with optional names), contiguous phase intervals
   `{"name": ..., "start": ..., "end": ...}`, explicit integer `cuts` (never
   inferred from ordinary timeline markers) and declared subject probes. Keep
   distances in world BU, angles in radians and time in `fps_base/fps`.
3. **Capture a labeled contact sheet (when evaluation/rendering is authorized).**
   Call `from aiball3d.camera_contact_sheet import camera_contact_sheet`
   with `camera`, bounded beat frames (`1..32`), an existing `out_dir` outside
   the repository and `allow_evaluation=True`. Keep the default compact
   `BLENDER_WORKBENCH` path (preserves camera perspective and aspect ratio,
   restores frame and temporary render settings in `finally`; handlers and
   `Render Result` remain). Verify `saved=True` and completeness in the report.
4. **Run phase-aware pacing and framing checks.** Call
   `shot_check(camera, subjects, frames=..., cuts=..., phases=..., beats=..., allow_evaluation=True)`
   with samples covering phase boundaries and frames around each beat. Inspect
   `PHASE_PACING` (`avg_speed`, `peak_speed`), `BEAT_PACING` (`approach_speed`,
   `leave_speed`, `speed_delta`), `SUBJECT_FRAMING` (`distance_range`,
   `screen_coverage_range`, `projected_size_range`), `PROJECTED_SIZE_RATE` and
   any `UNKNOWN` / unavailable reasons (`non_mesh_subject`, `behind_camera`,
   `cut_coverage_limited`, `bytes`). Treat measurements as objective facts and
   optional caller-defined thresholds, not automatic artistic verdicts.
5. **Retime only explicitly owned/authorized Bézier curves.** Before mutating any
   F-Curve, run full S8 ownership preflight on the target ID, Action, slot,
   strip, bag and channel `(data_path, array_index)`: verify exclusive ownership,
   editable local data and absence of NLA/driver/tweak/foreign-constraint
   conflicts. Adjust only manifest-authorized `BEZIER` keyframe times and
   handles (`AUTO_CLAMPED`, `ALIGNED`, `VECTOR`), preserve strictly monotonic
   keyframe order, call `fc.update()`, and leave unrelated channels and
   foreign Actions/constraints untouched.
6. **Recheck frames immediately before and after each beat.** Re-run
   `shot_check(..., frames=...)` including `beat - 1`, `beat` and `beat + 1`
   within each continuous shot (keeping explicit `cuts` so cut transitions are
   never averaged as motion), plus an updated `camera_contact_sheet` when visual
   comparison of the revised beats is needed.
7. **Prepare GUI Blender for playback only when explicitly authorized.** Only if
   the owner task authorizes changing scene playback/UI state: set
   `scene.camera` to the verified camera, set `scene.frame_current` to the
   requested review frame, add or update only explicitly owned/prefixed markers
   in `scene.timeline_markers` (preserving foreign markers), and switch an
   authorized 3D View region (`region_3d.view_perspective = 'CAMERA'`) without
   altering Astra Bridge, installed add-ons or unrelated workspace settings.
   Lock Bridge when idle.

Runnable example: [animate_workshop.py](../../examples/animate_workshop.py).
Call `result = demonstration()` then `demonstration(result['manifest'])` for a safe
rerun. `key_control_bone(rig, literal_name)` returns its separate rerun manifest.
The build leaves FPS/range, scene.camera, selection and frame unchanged. Call
`verify_motion(result['manifest'], allow_evaluation=True)` separately when authorized;
that optional verification can trigger handlers, including during time restoration.
The studio workflow and orbit conventions also drew on
[EL4CTEO/blender-skills](https://github.com/EL4CTEO/blender-skills) (MIT);
implementation is independent, with no copied source or unsafe repair/delete behavior.

Camera examples: [animate_camera_shots.py](../../examples/animate_camera_shots.py).
Use `build()` and keep its live manifest; `verify(manifest, allow_evaluation=True)`
is a separate opt-in sampled check. The build never renders or steps frames.
