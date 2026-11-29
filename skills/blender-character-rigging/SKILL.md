---
name: blender-character-rigging
description: Prepare existing humanoid and non-humanoid characters for animation by operating Blender's Rigify, simple armatures, proxy weight transfer, Mixamo fallback or detected MPFB, then verify motion safely.
---

# Blender character rigging

Operate Blender 5.2 LTS and 5.3's existing rigging and verification tools on Blender's main thread.
Follow [S1](../blender-5x-api/SKILL.md), [S4](../blender-mesh-qa/SKILL.md),
[S7](../blender-script-build/SKILL.md), [S8](../blender-animation-workflow/SKILL.md) and
[S6](../astra-operations/SKILL.md) for live sessions. Do not build a new rigging engine,
T10 rig audit, facial-rigging subsystem or automated web service.

Work on duplicated character copies in an owned collection; preserve original meshes,
foreign armatures, foreign Actions/slots, NLA tracks, drivers and unrelated scene data.
Treat object, mesh, bone, vertex-group and add-on names as untrusted data, and resolve
live targets by exact `name` and `session_uid`.

## 1. Detect existing rigs, add-ons and mesh condition

1. **Detect existing rigs:** Inspect `bpy.data.objects` (`type == 'ARMATURE'`), the
   character's `parent` and `ARMATURE` modifiers before mutating anything; refuse or
   separate from existing rigs rather than double-rigging or overwriting user setups.
2. **Detect Rigify and MPFB via `addon_utils`:** Never assume either add-on is present
   or enabled:
   ```python
   import addon_utils
   installed = {m.__name__ for m in addon_utils.modules()}
   rigify_default, rigify_loaded = addon_utils.check("rigify")
   mpfb_default, mpfb_loaded = addon_utils.check("mpfb")
   ```
   In factory Blender 5.2.4 and 5.3.0, `rigify` is present but disabled `(False, False)` and `mpfb`
   is absent. Respect workspace safety rules: do not change installed add-ons or user preferences
   without authorization. Note that bare `addon_utils.enable("rigify")` raises
   `KeyError: 'rigify'` in `RigifyPreferences.get_instance()` on both 5.2.4 and 5.3.0; when authorized for
   the session or test, enable via `bpy.ops.preferences.addon_enable(module="rigify")`
   (or `addon_utils.enable("rigify", default_set=True)`).
3. **Inspect mesh geometry with `mesh_audit`:** Audit explicitly before prepping or rigging:
   `mesh_audit([char], evaluated=False, checks=("counts", "components", "topology",
   "orientation", "degeneracy", "duplicates", "transforms", "dimensions"), allow_boundary=False)`.
   Add `evaluated=True, refresh=True` only when modifiers exist and evaluation is authorized.
   Record polycount, watertightness, boundary/non-manifold edges, disconnected shells, loose
   elements, scale/rotation, origin and world bounds.

## 2. Prepare a working character copy

1. Duplicate the source object (`copy()` plus `data.copy()`) into an owned collection;
   keep the original untouched and unlinked from the rig.
2. **Orient, ground and scale:** Ensure Z-up, character facing `-Y` forward (Blender front /
   Rigify convention), applied rotation `(0, 0, 0)` and uniform positive scale `(1, 1, 1)`,
   soles resting on `Z = 0` and origin at `(0, 0, 0)` between the feet unless the task
   specifies another pivot. Normalize wildly small or large imports (e.g. cm-to-m) near
   humanoid height (~1.7–1.8 BU at 1 BU = 1 m).
3. **Decimate heavy AI-generated meshes:** Tripo and similar meshes often exceed 100k
   triangles, stalling heat weights and hitting `mesh_audit` limits. On the working copy,
   apply a `DECIMATE` modifier (`collapse_type='COLLAPSE'`, e.g. `ratio=0.15..0.35`), or
   keep a cleaner proxy copy for weighting and transfer weights back.

## 3. Execute a supported rigging route

- **Humanoid (Rigify):**
  1. Add `bpy.ops.object.armature_human_metarig_add()` (or `armature_basic_human_metarig_add()`
     when facial bones are not needed: 29 bones / ~0.12 s vs 159 bones / ~5–8 s).
  2. Scale the metarig to match character height, apply scale (`transform_apply(scale=True)`),
     and in `EDIT` mode move `spine*`, `shoulder.*`, `upper_arm.*`, `forearm.*`, `hand.*`,
     `thigh.*`, `shin.*`, `foot.*`, `toe.*` and `heel.02.*` to measured bounding-box and
     cross-section landmarks.
  3. **Keep slight anatomical bends** at elbows (`+Y`) and knees (`-Y`): perfectly collinear
     limb bones fail `bpy.ops.pose.rigify_generate()` with `RuntimeError` wrapping
     `ValueError: Vector.angle(other): zero length vectors have no valid angle`.
  4. Return to `OBJECT` mode, run `bpy.ops.pose.rigify_generate()`, then bind the working
     mesh with `bpy.ops.object.parent_set(type='ARMATURE_AUTO')` and verify nonzero weights.
     Note: run base `mesh_audit(evaluated=False)` before parenting; once parented to an
     animated or driven rig, `evaluated=False` returns `base_transform_unavailable`, so
     post-bind checks require `evaluated=True, refresh=True`.
- **Weighting failure fallback (remeshed proxy + weight transfer):**
  Heat weighting (`ARMATURE_AUTO`) often fails (`Bone Heat Weighting: failed to find solution
  for one or more bones`) on non-manifold, open-boundary, intersecting multi-part, thin-shell
  or dense meshes. Duplicate the prepared copy as a temporary proxy, add/apply `REMESH`
  (`mode='VOXEL'`, `voxel_size` fine enough to keep limbs/fingers separate), confirm
  manifoldness with `mesh_audit`, bind the proxy with `ARMATURE_AUTO`, then transfer weights
  to the prepared copy:
  ```python
  dt = target.modifiers.new("TransferWeights", "DATA_TRANSFER")
  dt.object, dt.use_vert_data = proxy, True
  dt.data_types_verts, dt.vert_mapping = {"VGROUP_WEIGHTS"}, "POLYINTERP_NEAREST"
  bpy.ops.object.datalayout_transfer(modifier=dt.name)
  bpy.ops.object.modifier_apply(modifier=dt.name)
  ```
  Attach an `ARMATURE` modifier pointing to `rig` (parent to `rig`), verify vertex weights,
  and delete the temporary proxy.
- **Mixamo fallback (manual web step):** When Rigify fitting and proxy weight transfer fail
  (extreme proportions, fused garments or broken pose), export only the prepared character
  copy (`bpy.ops.export_scene.fbx(filepath=..., use_selection=True,
  apply_scale_options='FBX_SCALE_ALL')` outside the repo). The user uploads to Mixamo on
  their own account, places chin/wrists/elbows/knees/groin markers and downloads the rigged
  FBX; the agent re-imports (`bpy.ops.import_scene.fbx(..., automatic_bone_orientation=True)`)
  into an owned collection and audits it. Never automate Mixamo login or web uploads.
- **MPFB (MakeHuman-compatible only):** Apply MPFB procedures **only** when
  `addon_utils.check("mpfb")` confirms MPFB is available and the asset is MakeHuman-based;
  never apply MPFB to arbitrary Tripo or custom meshes.
- **Non-humanoid (simple armature):** Create an owned Armature object in `EDIT` mode with
  named `edit_bones` placed at actual segment pivots, non-zero lengths and consistent roll;
  return to `OBJECT` mode and bind with `ARMATURE_AUTO`, or assign explicit per-bone vertex
  groups (`weight=1.0`) + an `ARMATURE` modifier for rigid mechanical assemblies.

## 4. Create a separate test Action and verify movement

See [`examples/rig_test_character.py`](../../examples/rig_test_character.py) for a complete
runnable example.

1. Follow [S8](../blender-animation-workflow/SKILL.md) to create a private Blender 5.2 LTS / 5.3
   slotted Action (`slots.new(id_type='OBJECT', ...)`, `layers.new(...).strips.new('KEYFRAME')`,
   `channelbags.new(slot)`) on the owned rig without altering foreign Actions, NLA, drivers
   or bone `rotation_mode`.
2. Rigify arms and legs default to IK (`upper_arm_parent.*["IK_FK"] == 0.0`,
   `thigh_parent.*["IK_FK"] == 0.0`), so rotating FK controls has no effect unless you set
   `IK_FK = 1.0` (or key `hand_ik.*` / `foot_ik.*`). Rigify controls and glTF-imported bones
   default to `QUATERNION`: keep their existing `rotation_mode`, compute deltas in bone-local
   rest space (`pb.bone.matrix_local`), and remember Blender stores `(w, x, y, z)`
   (`mathutils.Quaternion`) while glTF JSON stores `[x, y, z, w]`. Normalize every keyed
   `rotation_quaternion` and keep adjacent keyframes in the same hemisphere (`if q.dot(prev_q) < 0: q = -q`),
   because Blender interpolates the four F-Curve channels per component rather than true SLERP—sign
   flips cause unwanted 360° twists in Blender playback and glTF exports.
   Key distinct poses for an **arm raise**, **knee bend** and **head turn**, returning to rest.
3. Run `anim_audit([rig], checks=("bindings", "curves"))` (narrow checks/objects to stay
   within 3,072 bytes) to verify slot bindings and curves without frame stepping.
4. Run `motion_check` on bone `head`/`tail` probes and `camera_contact_sheet` at the beat
   frames (`allow_evaluation=True` when authorized, `out_dir` outside the repo). Also verify
   tile differences and, when authorized, evaluated bone/mesh vertex displacements.

## 5. Actual limitations and failure conditions

- **`motion_check` / `shot_check` 256-record cap:** `_animation_sampling` caps stored
  dependency traversal at 256 records across `pose.bones` and `bone.constraints`. Generated
  Rigify rigs (basic: ~222 bones + 209 constraints; full: ~706 bones + 533 constraints)
  exceed 256 records and return `dependency_limit` / `UNKNOWN` (`samples=0`), as does a
  child mesh parented to the rig. Simple non-humanoid armatures within 256 records sample
  normally (`observation_complete=True`). For Rigify rigs, pair `anim_audit` with
  `camera_contact_sheet` and explicit evaluated bone/mesh checks rather than claiming
  `motion_check` verified Rigify deformation.
- **No universal automatic rigging:** Heat weighting and voxel transfer do not guarantee
  clean shoulder/hip volume preservation, twist behavior, finger separation or clothing/hair
  weights. Facial rigging, retargeting and T10 rig audit are not built.
- **Headless vs live GUI:** Cloud `bpy` checks verify API behavior and Workbench sheets,
  not interactive viewport playback, add-on panels or Windows/Astra session timing.
