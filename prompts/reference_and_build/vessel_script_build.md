# Vessel build from a reference sheet (one script)

**Author:** AIBALL 3D contributors.

**Use when:** You have a 4- or 6-view reference sheet of a boat or vessel and want one self-contained bpy script. Edit the dimension block to your vessel.

```text
TASK: Reconstruct the vessel in the attached reference sheet as a Blender 3D model by writing a single self-contained Python script.

IMPORTANT:
Do NOT operate Blender interactively.
Do NOT use Blender tools manually.
Do NOT attempt to build the vessel through a sequence of UI operations.

Your deliverable is a Blender Python (bpy) script that I can paste directly into Blender's Scripting workspace and run to generate the vessel.

This is a test of IMAGE → GEOMETRIC INTERPRETATION → PYTHON → BLENDER.

REFERENCE

The attached multi-view reference sheet is the canonical source.

It depicts ONE physical vessel. The reference contains four orthographic views:

- true left side
- true top
- true front
- true back

It may also contain 3/4 front and 3/4 back views.

Treat all views as observations of the SAME fixed 3D vessel.

Use the orthographic views as the primary geometric evidence.

If 3/4 views are supplied, use them to understand depth, construction, intersections, surface transitions and details that may be ambiguous in the orthographic views.

The specification panel estimates approximately:

Length overall: 9.0 m
Beam: 3.5 m
Height, waterline to top: 2.8 m
Draft: 0.9 m

Use these dimensions as useful scale information, but prioritize consistency with the visible vessel.

GOAL

Reconstruct the COMPLETE visible vessel, not merely the hull.

The generated model should capture the vessel's recognizable geometry, proportions, silhouette and major construction.

This includes, where visible:

- main hull
- flat/low bottom geometry
- bow geometry
- stern/transom
- chines
- sheer/deck edge
- gunwale / rubbing-strake structures
- deck
- wheelhouse / cabin
- sloped front windscreen structure
- side cabin geometry
- roof
- front windows
- side windows
- rear cabin geometry
- doors/openings where identifiable
- bow structures
- stern working deck
- railings
- fenders / bumpers
- external boxes
- hatches
- roof equipment
- mast
- radar/sensor structures
- navigation lights
- visible deck equipment
- other major identifiable structural details

Do not reduce the vessel to a crude blockout if the reference contains sufficient evidence for more accurate geometry.

PRIORITY ORDER

When deciding where to spend geometric complexity, use this priority:

1. overall dimensions and proportions
2. hull shape
3. wheelhouse/cabin shape
4. major silhouette
5. deck layout
6. bow and stern structures
7. windows and major openings
8. fenders and rubbing structures
9. railings
10. mast and roof equipment
11. secondary equipment
12. very small cosmetic details

A missing tiny bolt is acceptable.

An incorrect hull, cabin, bow, stern, window arrangement or overall proportion is not.

GEOMETRIC RECONSTRUCTION

Before writing the script, internally analyze the vessel as one coherent 3D object.

Establish a consistent Blender coordinate system.

Derive the vessel's major dimensions and normalized proportions from the reference.

Cross-reference landmarks between the side, top, front and back views.

For the hull, infer appropriate longitudinal stations and cross-sections rather than treating it as a generic boat primitive.

Use the top view to establish:

- beam distribution
- bow taper
- stern width
- deck outline
- cabin footprint
- equipment positions

Use the side view to establish:

- keel/bottom profile
- chine profile
- sheer
- deck height
- bow profile
- stern profile
- cabin profile
- roof profile
- mast/equipment heights

Use the front and back views to establish:

- hull cross-sectional shape
- cabin width
- side slopes
- bottom shape
- chine position
- fender projection
- railing positions
- symmetry

If supplied, use the 3/4 views as supporting evidence whenever the orthographic views leave a shape ambiguous.

Do NOT independently approximate each view.

The final model must behave like one object whose projections correspond to all of the reference views.

CONSTRUCTION METHOD

Choose the most appropriate Blender Python construction technique for each component.

You may use:

- explicit vertices/faces
- generated cross-sections
- procedural mesh construction
- primitives
- curves
- bevels
- solidify
- mirror
- arrays
- modifiers
- Boolean operations
- helper functions
- reusable component generators

Choose whichever method produces the most accurate and editable result.

Do not force the entire vessel into one mesh.

Separate logical components where appropriate.

For example, the hull, cabin, windows, rails, fenders, mast and equipment may remain separate objects if that produces cleaner geometry.

EDITABILITY

The generated result must remain useful as a Blender asset.

Prefer:

- clean mesh geometry
- sensible topology
- separate logical objects
- meaningful object names
- meaningful collection names
- correct object placement
- correct transforms
- appropriate symmetry
- reusable procedural helper functions

Avoid unnecessary destructive operations.

Do not generate a model that only looks correct from one camera.

DETAIL STRATEGY

Do not model every rivet or tiny fastener individually unless doing so is computationally inexpensive.

Instead, devote geometry to features that materially affect:

- silhouette
- proportions
- construction
- recognizable vessel identity

Small repetitive details can be simplified.

However, do not omit obvious structural components simply because they are more difficult to script.

MATERIALS

Geometry is the priority.

Use simple materials sufficient to visually separate major components.

For example:

- hull/body material
- darker rubber/fender material
- dark window/glass material
- metal/rail material
- equipment material

Do not spend excessive script complexity on photorealistic materials.

REFERENCE TEXT / LOGOS

Do not attempt to reproduce small written text or logos unless trivial to do.

Those are not important for this test.

ACCURACY OVER SPEED

Take the time necessary to reason through the geometry before producing the code.

Do not begin by generating a generic workboat and decorating it.

Reconstruct THIS vessel.

The distinctive relationship between its:

HULL
+
WHEELHOUSE
+
BOW
+
STERN WORK DECK
+
FENDERS
+
RAILS
+
ROOF / MAST EQUIPMENT

is what defines the model.

SCRIPT REQUIREMENTS

Produce ONE self-contained Python script.

It must:

- use Blender's bpy API
- create the vessel from a normal Blender scene
- not require external add-ons
- not require external geometry files
- not require manual modelling steps
- organize generated objects logically
- use meaningful names
- avoid obvious duplicate/internal geometry
- leave the resulting vessel editable
- complete without requiring user interaction

Where useful, expose important dimensions near the beginning of the script, such as:

VESSEL_LENGTH
VESSEL_BEAM
HULL_DEPTH
DECK_HEIGHT
CABIN_LENGTH
CABIN_WIDTH
CABIN_HEIGHT

and other parameters you consider useful.

However, do not sacrifice reference accuracy merely to make everything parametrically adjustable.

VALIDATION

Before finalizing the script, mentally validate the generated geometry against ALL supplied views.

Specifically compare:

LEFT SIDE
TOP
FRONT
BACK

Also compare 3/4 FRONT and 3/4 BACK if supplied.

Check that a feature positioned from one view does not contradict another.

Pay particular attention to:

- hull length/beam relationship
- bow width and taper
- stern width
- hull bottom
- wheelhouse position
- wheelhouse width
- windscreen slope
- cabin roof
- stern deck length
- fender locations
- rail heights
- mast location and height

OUTPUT

Return the complete executable Blender Python script.

Do not give me a tutorial on how to model the boat.

Do not give me pseudocode instead of the implementation.

Do not replace difficult components with comments such as:

# add railing here
# add mast here
# add details here

Actually generate them in the script.

If a detail is genuinely impossible to determine from the reference, make a conservative geometric inference consistent with the other views.

This is an accuracy test.

The objective is to determine how faithfully you can convert a detailed multi-view vessel reference directly into executable Blender geometry.
```
