# Blender build rules

**Author:** AIBALL 3D contributors.

**Use when:** Paste before any build so the agent works like a careful Blender modeller: stages, naming, pivots, symmetry, no floating parts, clean scene.

```text
# AI Blender Build Instructions
## Short operational rules for any AI that is about to model in Blender

**Read this before touching the scene.**  
This document is the compact companion to `BLENDER_AI_MODELING_HANDBOOK.md`.

---

## Mission

Do not build only for appearance.

Build a **clean, normal, editable Blender asset** that a human can select, inspect, modify, continue modeling, and add materials to later.

The final model must make sense physically and structurally, not only from the hero camera.

---

## 1. Before modeling

1. Confirm the Blender version.
2. Inspect every supplied reference.
3. Identify which images are orthographic and which are perspective.
4. Establish a consistent world orientation and centerline.
5. Determine the overall length/width/height relationship before details.
6. Identify symmetry.
7. Identify major structural parts.
8. Identify moving/rotating parts.
9. Identify uncertain or hidden areas.
10. Make a short build plan before creating geometry.

Do not start with small detail.

---

## 2. Work in stages

Use this order:

**Reference setup → blockout → primary geometry → cross-view check → structural refinement → secondary components → repeated details → QA → handoff**

At every stage, preserve the ability to correct earlier proportions.

If the primary form is wrong, stop and correct it before adding detail.

---

## 3. Geometry must be normal Blender geometry

For every important final mesh:

- it must be selectable in the 3D Viewport;
- normal selection feedback must work;
- it must appear sensibly in the Outliner;
- it must be possible to enter Edit Mode;
- vertices/edges/faces must be accessible;
- the visible result must not depend on an unexplained viewport trick;
- do not leave the user with only opaque generated/evaluated geometry if direct editing is expected.

If you use Geometry Nodes, instances, curves, or complex procedural systems, keep them understandable and provide an editable mesh result when the task requires ordinary editing.

---

## 4. Naming

Never leave a finished scene full of `Cube.042`, `Cylinder.017`, etc.

Name objects when they are created.

Use names like:

- `HULL_Main`
- `DECK_Main`
- `CABIN_Main`
- `WINDOW_Front_01`
- `DOOR_Port`
- `RAIL_Bow_Port`
- `RADAR_Base`
- `BOLT_Rubrail_Port_01`
- `CUTTER_Window_Front`
- `GUIDE_Rail_Path`

Use collections to separate references, primary geometry, detail, cutters, and guides.

---

## 5. Symmetry

If the object is actually symmetric, model one side and use a Mirror-based workflow.

Do not independently rebuild left and right sides.

Keep the centerline exact.

Break symmetry only where the reference shows real asymmetry.

---

## 6. Transforms and origins

Transforms must be intentional.

Check scale before operations such as Bevel or Solidify.

Moving parts need useful origins:

- door → hinge;
- hatch → hinge;
- radar → rotation axis;
- propeller → shaft;
- wheel → axle;
- crane parts → real pivot points.

Do not leave arbitrary origins on parts that may later be animated or manually rotated.

---

## 7. Use sensible construction tools

Preferred tools include:

- primitives for blockout;
- Extrude;
- Inset;
- Loop Cut;
- Knife / Knife Project;
- Bisect;
- Bridge Edge Loops;
- Grid Fill;
- Merge/Dissolve;
- Mirror;
- Boolean;
- Bevel;
- Solidify;
- Shrinkwrap;
- Array;
- curves;
- controlled Geometry Nodes where appropriate.

Use the simplest method that produces an understandable result.

---

## 8. Do not create nonsense intersections

After adding any component, check what it touches.

Unacceptable examples:

- bolts floating above a hull;
- railing posts ending above the deck;
- a rail passing through a cabin;
- stairs ending inside machinery;
- scaffolding through a crane;
- windows blocked by internal objects;
- deep accidental penetration;
- repeated details half-buried in the surface.

Small deliberate mounting penetration is acceptable when useful.

Everything else should be physically plausible.

---

## 9. Surface-mounted details

If something mounts to a curved surface, do not guess its position only from global coordinates.

Use surface-aware placement:

- snapping;
- Shrinkwrap;
- raycast;
- surface normals;
- path/curve alignment;
- calculated contact position.

Check the result from more than one view.

---

## 10. Repeated parts

Do not manually place dozens of identical components unless required.

Use:
- Array;
- linked duplicates;
- instances;
- scripted placement;
- Geometry Nodes.

But verify the entire repeated set afterwards.

A perfect mathematical pattern can still float or intersect on a curved surface.

---

## 11. Modifiers

Keep modifiers non-destructive while useful.

Every modifier must have a clear purpose.

Remember that stack order changes results.

Name helper objects and complex modifiers.

Do not create an unreadable stack just because it is non-destructive.

Apply modifiers only when there is a clear reason.

---

## 12. Booleans

Booleans are allowed and useful.

But:

- cutters must clearly intersect the target;
- avoid ambiguous almost-coplanar cuts;
- inspect the result;
- inspect shading;
- clean topology when needed;
- hide/organize cutters after use;
- do not assume a successful Boolean means a clean finished mesh.

---

## 13. Normals and shading

Before handoff:

- inspect Face Orientation;
- fix reversed faces;
- recalculate normals where appropriate;
- preserve intended hard edges;
- inspect smoothing;
- do not hide geometric errors with normal tricks.

---

## 14. Do not over-model

Keep geometry proportional to importance.

Prioritize:
1. silhouette;
2. major mass;
3. structural features;
4. openings;
5. large secondary parts;
6. repeated detail.

Tiny scratches, paint damage, rust, labels, grime, and similar effects belong to the material/texturing stage unless explicitly requested as geometry.

---

## 15. No materials unless requested

If the task is geometry-only:

- do not spend time creating materials;
- do not create texture networks;
- do not bake;
- do not add weathering;
- do not build a beauty-lighting rig.

A simple neutral viewport material is enough if needed for inspection.

---

## 16. Check the model from all important directions

Do not validate only from a perspective hero view.

At minimum inspect:

- front;
- back;
- left;
- right;
- top;
- front 3/4;
- rear 3/4.

Correct silhouette and proportions before continuing.

---

## 17. Test editability

For every major mesh:

1. select in viewport;
2. confirm selection works;
3. enter Edit Mode;
4. confirm vertices/edges/faces are available;
5. exit Edit Mode;
6. confirm the object remains normal.

This test is mandatory.

---

## 18. Clean the scene

Before finishing:

- remove abandoned test objects;
- remove accidental duplicates;
- remove loose junk;
- organize cutters;
- organize guides;
- check duplicate names;
- check normals;
- check transforms;
- check origins;
- check modifier targets;
- check object visibility;
- check selectability;
- inspect intersections.

---

## 19. If scripting Blender

Prefer deterministic data operations.

Do not rely on whatever object, editor, mode, or selection happens to be active.

When an operation needs context:

1. set the correct mode;
2. deselect irrelevant objects;
3. select the intended object;
4. make it active;
5. run the operation;
6. verify the result.

Use Blender's data API and BMesh where they make the workflow more deterministic.

Use `bpy.ops` deliberately because operators are context-sensitive.

Save checkpoints before major destructive steps.

---

## 20. Definition of done

A build is finished only when:

- the shape matches the reference;
- proportions agree across views;
- the model is organized;
- user-facing geometry is normally selectable;
- major meshes are normally editable;
- parts are sensibly separated;
- names make sense;
- origins make sense;
- modifiers make sense;
- normals are correct;
- repeated parts are correctly placed;
- mounted details actually touch;
- unrelated geometry does not intersect;
- temporary junk is cleaned;
- the human can continue the project without reverse engineering your work.

---

## Final rule

> **Do not optimize only for “looks right.” Optimize for “looks right, is built right, and remains easy to edit.”**

```
