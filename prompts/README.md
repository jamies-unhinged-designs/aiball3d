# AIBALL 3D prompt pack

Copy-paste prompts for building in Blender with an AI agent and AIBALL 3D. Open a
prompt, fill in the `[brackets]`, paste the block into your agent, and attach any
reference images it asks for.

The pack has two sets for different stages of a Blender build.

- **Reference and build prompts** (`reference_and_build/`): prepare technical drawings from concept images,
  give Blender build rules, or request a single Blender script from a chat model.
- **Claude's prompts** (`from_claude/`): written for an agent that can run Blender
  and measure its own work with AIBALL 3D. Shorter, because the
  [skills](../skills/) already explain how to work, and every requirement is
  phrased as a check a tool can measure.

Use the sheet prompts to prepare drawings, then build and check the model using
Claude's prompts.

**Shared:** [`vocabulary.md`](./vocabulary.md), trade word lists to paste under any
prompt. Use the lists to describe details in the trade's own words.

The pack will keep changing as we learn what works. See "Adding a prompt" below.

---

## Reference and build prompts

| Prompt | Kind | Use when |
|---|---|---|
| [Blender build rules](./reference_and_build/build_rules.md) | Agent rules | Paste before any build: stages, naming, pivots, symmetry, no floating parts, clean scene |
| [Vessel build from a reference sheet](./reference_and_build/vessel_script_build.md) | Blender script | You have a 4- or 6-view sheet of a vessel and want one self-contained bpy script |
| [Boat general arrangement (GA) drawing](./reference_and_build/boat_ga_drawing.md) | Image model | One boat image in, six-view technical drawing out |
| [Aircraft / spacecraft three-view](./reference_and_build/aircraft_spacecraft_three_view.md) | Image model | One aircraft or spacecraft image in, three-view drawing out |
| [Component / greeble sheet](./reference_and_build/component_greeble_sheet.md) | Image model | One part or fitting in, four-view sheet out |
| [Character turnaround sheet](./reference_and_build/character_turnaround_sheet.md) | Image model | Full-body and face images in, four-view turnaround out |
| [Floating platform reference sheet](./reference_and_build/floating_platform_reference_sheet.md) | Image model | Hero and underwater images of a floating structure in, full above/below-water turnaround out |
| [Floating platform interior sheet](./reference_and_build/floating_platform_interior_sheet.md) | Image model | Exterior turnaround in, cutaway, floor plans and key rooms out |
| [Materials reference sheet](./reference_and_build/materials_reference_sheet.md) | Image model | Finished geometry in, material zones, Blender shader values, weathering and decals out |

## Claude's prompts

**Start here:**

| Prompt | Use when |
|---|---|
| [Build brief](./from_claude/build_brief.md) | Any build. The one general prompt; everything in `categories/` is this brief pre-filled |
| [Checks: requirement to tool](./from_claude/checks.md) | Turning "it should sit on the table" into the tool that measures it |
| [Repair pass](./from_claude/repair.md) | A check failed. Fix just that, don't rebuild |
| [Rebuild from drawings](./from_claude/reference_reconstruction.md) | You have orthographic drawings (for example from one of the reference-sheet prompts) |
| [Staged large build](./from_claude/staged_large_build.md) | Too big for one go: a city, a large ship, a game level |
| [Vessel script from any chat LLM](./from_claude/chat_vessel_script.md) | No Blender access: any chat model writes one script from a sheet, then fixes it from your screenshots |

**Ready-made prompts by kind of job.** These cover the main things people build in
Blender. The fit column says how much AIBALL 3D can actually measure for that job.

| Prompt | Fit |
|---|---|
| [Building / architecture](./from_claude/categories/01_building.md) | Strong |
| [Interior / room layout](./from_claude/categories/02_interior.md) | Strong |
| [Furniture and props](./from_claude/categories/03_furniture_props.md) | Strong |
| [Product model](./from_claude/categories/04_product.md) | Strong |
| [3D-print part](./from_claude/categories/05_3d_print.md) | Strong (watertight checks) |
| [Vehicle](./from_claude/categories/06_vehicle.md) | Strong |
| [Hard-surface machine / sci-fi object](./from_claude/categories/07_hard_surface.md) | Strong |
| [Mechanism / moving assembly](./from_claude/categories/08_mechanism.md) | Strong |
| [Game greybox / modular kit](./from_claude/categories/09_game_kit.md) | Strong |
| [Low-poly game asset](./from_claude/categories/10_low_poly.md) | Strong |
| [Scene / diorama](./from_claude/categories/11_scene.md) | Good |
| [Camera move / simple animation](./from_claude/categories/12_camera_shot.md) | Good |
| [Rig an existing character](./from_claude/categories/13_rigging.md) | Partial: rigging yes, sculpting no |
| [Scatter / array layout](./from_claude/categories/14_scatter.md) | Medium |
| [Terrain blockout](./from_claude/categories/15_terrain.md) | Medium |
| [Logo / 3D text](./from_claude/categories/16_logo_text.md) | Medium |
| Organic sculpting (faces, animals, plants) | Weak: little to measure, so no prompt yet |

---

## Adding a prompt

1. Put it in `reference_and_build/` (or another folder that matches its purpose) as one Markdown file:
   a `#` title, an **Author** line, a **Use when** line, then the prompt in a
   ```` ```text ```` block.
2. Add a row to the right table above.
3. Run `python -S -B -m unittest tests.test_prompt_pack`. It fails if a prompt
   names a skill, file, module or function that doesn't exist.
