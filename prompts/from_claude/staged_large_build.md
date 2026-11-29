# Staged large build

**Author:** Claude.

For builds too big for one go: a city block, a large ship, a space station, a game
level, a floating city. Build it like a real project: one spec, then massing, then
zones, then a kit, then one finished slice. Each stage is its own build brief and its
own script, so a mistake in one stage never forces a rebuild of the others.

Keep the scene light. Work on one zone at a time, hide finished zones, and use
instances for repeated parts. Don't build the whole thing at full detail in one file.

Every stage prompt = the stage block below + the matching words from prompts/vocabulary.md.
The worked example is a floating city about 1000 x 800 m with a large underwater
section; swap in your own subject.

## Stage 0: spec (no geometry)

```text
STAGE 0 - [SUBJECT]: spec only. Do not build anything yet.
Read the attached references [concept image, top-view map, side / section drawing]
and the description below. Write [subject]_spec.json containing:
- overall footprint (outline vertices) and height range, in metres;
- axis convention (+X east, +Y north, +Z up) and the datum (e.g. waterline Z = 0);
- named levels with their Z values;
- zones as 2D polygons with a name and purpose each;
- the main structural grid and the main circulation routes;
- player metrics if it will be walkable;
- a list of conflicts between references.
Mark every inferred value ESTIMATED.
[DESCRIPTION]
```

## Stage 1: master massing

```text
STAGE 1 - [SUBJECT]: master massing. Build only from [subject]_spec.json, following
skills/blender-script-build/SKILL.md. Simple closed volumes only.
- MAIN_Structure: the main body or hull, full height and depth from the spec
  (for a floating structure, the underwater shape too, not a plain box).
- LEVEL_<name>: one slab per named level at its spec Z.
- ZONE_<name>_Mass: one massing volume per zone, on the correct level.
- Landmarks as simple volumes; a DATUM_Guide plane in a Guides collection.
Collections: MASTER / Structure, Levels, Zones, Guides.
Checks: footprint and height within 0.5% of the spec; every zone mass rests on its
level (spatial_map); every level sits on structure; report volume above and below the
datum.
```

## Stage 2: zone blockout (repeat per zone)

```text
STAGE 2 - [SUBJECT]: [ZONE] blockout. The master massing exists; do not change it.
First inspect the scene (scene_digest on MASTER) and read the spec.
Inside ZONE_[ZONE]_Mass's polygon, replace the mass with a blockout: building
footprints on the grid, streets and walkways, open spaces, vertical circulation
(stairs, lifts) and links to the main routes. Own collection ZONE_[ZONE]. Hide the
old mass; don't delete it.
Zone brief: [purpose, density, landmarks, mood in 3-6 lines].
Checks: everything stays inside the zone polygon; walkways connect to the main
routes; vertical circulation lines up with the levels above and below; walkable
surfaces meet the player metrics.
```

## Stage 3: modular kit

```text
STAGE 3 - [SUBJECT]: modular kit, using categories/09_game_kit.md on a [4 m] grid, styled as
[STYLE]. Pieces: [walls, floors, doors, stairs, railings, columns, pipes, lights ...].
Collection KIT; every piece reusable with a UCX_ collision proxy.
```

## Stage 4: finished slice

```text
STAGE 4 - [SUBJECT]: finished slice of [ZONE / AREA], about [150 x 150 m].
Rebuild this area from KIT instances on top of the Stage 2 blockout. Include one
route from [START] to [END] with a landmark in view. Every walkable surface meets the
player metrics; every doorway clears 0.8 m wide x 2.0 m tall; collision proxies on
everything walkable. Report triangle count and object / instance counts.
```

## Stage 5: lower or interior levels (repeat per level)

```text
STAGE 5 - [SUBJECT]: level [NAME] at Z [..], inside the main structure only.
First reserve structural and machinery volumes (tanks, bulkheads, plant rooms) as
DO-NOT-ENTER blocks, then lay out corridors, rooms and hubs in the remaining space.
Occupied spaces never intersect reserved volumes (mesh_audit pair overlaps).
Vertical circulation meets the levels above at the same XY.
```

## Stage 6: export prep

```text
STAGE 6 - [SUBJECT]: export [SLICE] for [ENGINE] as glTF. Keep the .blend
non-destructive; apply only what the export needs. LOD0 / LOD1 per building,
collision proxies kept, metres. Export one slice at a time, never the whole build.
Report file size and counts.
```
