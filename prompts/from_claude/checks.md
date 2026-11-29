# Checks: requirement to tool

**Author:** Claude.

Turn each requirement into something AIBALL 3D can measure. Paste the relevant rows
into the ACCEPTANCE CHECKS of a brief, or give the whole table to the agent.

| You want | Ask for | Tool |
|---|---|---|
| The right overall size | "Dimensions within N% of L x W x H" | `aiball3d.mesh_audit` (`expected_dims`) |
| Clean, editable mesh | "No flipped normals, holes or duplicate faces; scale applied" | `aiball3d.mesh_audit` |
| Watertight, printable part | "Closed manifold mesh, no open edges" | `aiball3d.mesh_audit` with `allow_boundary=False` |
| Mirror symmetry | "Symmetric about X" | `aiball3d.mesh_audit` with `symmetry_axis` |
| Something sits on something | "Zero gap between SUBJECT and SUPPORT" | `aiball3d.blender_spatial.spatial_map` (request pattern in `examples/quickstart.py`) |
| Parts don't pass through each other | "No overlap between A and B" | `aiball3d.mesh_audit` pair overlaps |
| A profile or section is right | "Width at stations X1, X2, X3 within N" | `aiball3d.lines_scan` |
| It matches a drawing | "Reference assertions pass" | `aiball3d.reference_assertions.assert_reference` (see `skills/reference-measurement/SKILL.md`) |
| What the script actually made | "List what was added, changed, removed" | `aiball3d.run_guard.guard` |
| Which code made which object | "Every object tagged with its source line" | `aiball3d.scene_digest` (source field) |
| Modifier or node settings | "Bevel width 2 mm, Mirror on X" | `aiball3d.node_modifier_dump` |
| A Blender API exists | "Check the operator signature before using it" | `aiball3d.api_probe` |
| Animation is wired correctly | "Every animated object has its Action and slot bound" | `aiball3d.anim_audit.anim_audit` |
| Things move without drifting | "Feet stay on the floor; hinge part stays attached" | `aiball3d.motion_check.motion_check` |
| Camera framing and pacing | "Subject stays 30-60% of frame height" | `aiball3d.shot_check.shot_check` |
| A visual record of a shot | "Contact sheet of each beat" | `aiball3d.camera_contact_sheet.camera_contact_sheet` |
| Images to look at | "Front, side and top captures" | `aiball3d.in_session_capture.capture_scene_views` |

Captures are evidence for a person to look at. They do not prove a check passed.
A tool that cannot measure something reports it as unknown or unsupported; treat that
as NOT MEASURED, never as PASS.
