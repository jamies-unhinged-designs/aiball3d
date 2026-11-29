# SPDX-License-Identifier: GPL-3.0-or-later
"""Compact, token-efficient capability index for AIBALL 3D tools, skills, and prompts."""

from itertools import islice
from pathlib import Path
import re

try:
    from . import __version__
except ImportError:
    _init_text = (Path(__file__).resolve().with_name("__init__.py")).read_text(encoding="utf-8")
    _m = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', _init_text, re.MULTILINE)
    __version__ = _m.group(1) if _m else "0.1.0"

DOCS_REF = "docs/TOOLS_REFERENCE.md"

TOOLS_INDEX = (
    {
        "id": "api_probe",
        "module": "aiball3d.api_probe",
        "callable": "api_probe",
        "required_args": ("query",),
        "signature": "api_probe(query, *, registered_by=None, max_items=8, enum_limit=8, budget_s=0.05)",
        "purpose": "Inspect Blender 5.2/5.3 RNA types, operator defaults, Geometry Nodes inputs, and 5.x compatibility hints.",
        "doc_ref": DOCS_REF,
    },
    {
        "id": "mesh_audit",
        "module": "aiball3d.mesh_audit",
        "callable": "mesh_audit",
        "required_args": (),
        "signature": "mesh_audit(objects=None, evaluated=True, checks='default', symmetry_axis=None, expected_dims=None, tolerance=1e-6, ..., refresh=False)",
        "purpose": "Audit mesh topology, normals, holes, duplicates, transforms, dimensions, symmetry, and pair overlaps.",
        "hint": "Pass Blender objects, not names: objects=[bpy.data.objects[\"Name\"]] (or None for selected meshes).",
        "doc_ref": DOCS_REF,
    },
    {
        "id": "capture_scene_views",
        "module": "aiball3d.in_session_capture",
        "callable": "capture_scene_views",
        "required_args": ("objects", "out_dir"),
        "signature": "capture_scene_views(objects, *, out_dir, views=('front', 'side', 'top'), perspective=False, size=768, margin=0.08)",
        "purpose": "Render calibrated orthographic or perspective PNG views of explicit objects in-session.",
        "doc_ref": DOCS_REF,
    },
    {
        "id": "isolated_capture",
        "module": "aiball3d.isolated_capture",
        "callable": "capture_orthographic",
        "required_args": ("vertices", "faces", "coordinate_system", "python_executable", "temp_dir", "view", "width", "height"),
        "signature": "capture_orthographic(vertices, faces, *, coordinate_system, python_executable, temp_dir, view, width, height, ...)",
        "purpose": "Render isolated subprocess orthographic or perspective captures from mesh data (also capture_perspective, capture_orthographic_views).",
        "doc_ref": DOCS_REF,
    },
    {
        "id": "run_guard",
        "module": "aiball3d.run_guard",
        "callable": "guard",
        "required_args": ("label",),
        "signature": "with guard(label, checkpoint='none', *, budget_s=2.0, max_items=20000) as g: g.report(...)",
        "purpose": "Track bounded datablock additions, removals, edits, selection changes, and exceptions across a script block.",
        "doc_ref": DOCS_REF,
    },
    {
        "id": "scene_digest",
        "module": "aiball3d.scene_digest",
        "callable": "scene_digest",
        "required_args": (),
        "signature": "scene_digest(root=None, query=None, fields=DEFAULT_FIELDS, limit=40, depth=2, evaluated_counts=False, *, offset=0)",
        "purpose": "Return compact scene inventory with optional source-script provenance tags.",
        "doc_ref": DOCS_REF,
    },
    {
        "id": "lines_scan",
        "module": "aiball3d.lines_scan",
        "callable": "lines_scan",
        "required_args": ("obj", "stations", "axis", "width_axis", "space"),
        "signature": "lines_scan(obj, stations, *, axis, width_axis, space, evaluated=True, refresh=False, ...)",
        "purpose": "Measure mesh cross-section widths at axis stations (also lines_scan_reference against a reference spec).",
        "doc_ref": DOCS_REF,
    },
    {
        "id": "node_modifier_dump",
        "module": "aiball3d.node_modifier_dump",
        "callable": "node_modifier_dump",
        "required_args": ("kind",),
        "signature": "node_modifier_dump(kind, name=None, *, node=None, modifier=None, budget_s=0.2)",
        "purpose": "Inspect modifiers, Geometry Nodes, shader, or compositor trees (diff via compare_node_modifier_dumps).",
        "doc_ref": DOCS_REF,
    },
    {
        "id": "spatial_map",
        "module": "aiball3d.blender_spatial",
        "callable": "spatial_map",
        "required_args": ("request",),
        "signature": "spatial_map(request)",
        "purpose": "Measure sampled vertical clearance or gap between a subject mesh and an explicit support mesh.",
        "doc_ref": DOCS_REF,
    },
    {
        "id": "reference_measurement",
        "module": "aiball3d.reference_measurement",
        "callable": "build_spec",
        "required_args": ("document",),
        "signature": "build_spec(document) / spec_json(document)",
        "purpose": "Validate and normalize orthographic drawing observations into a calibrated reference spec.",
        "doc_ref": DOCS_REF,
    },
    {
        "id": "reference_assertions",
        "module": "aiball3d.reference_assertions",
        "callable": "assert_reference",
        "required_args": ("spec", "objects", "origin_world_bu", "tolerance"),
        "signature": "assert_reference(spec, objects, *, origin_world_bu, tolerance, landmarks=None, features=None, ...)",
        "purpose": "Assert scene object dimensions, landmarks, and sections against a calibrated reference spec.",
        "doc_ref": DOCS_REF,
    },
    {
        "id": "anim_audit",
        "module": "aiball3d.anim_audit",
        "callable": "anim_audit",
        "required_args": ("objects",),
        "signature": "anim_audit(objects, *, checks=CHECKS, max_items=64, budget_s=0.1)",
        "purpose": "Static audit of slotted Actions, F-Curves, NLA, drivers, constraints, and ownership without stepping frames.",
        "doc_ref": DOCS_REF,
    },
    {
        "id": "motion_check",
        "module": "aiball3d.motion_check",
        "callable": "motion_check",
        "required_args": ("probes", "frames"),
        "signature": "motion_check(probes, *, frames, allow_evaluation=False, floor_z=None, contacts=(), max_speed=None, ...)",
        "purpose": "Opt-in sampled evaluation of object/bone motion, speeds, and contact drift across declared frames.",
        "doc_ref": DOCS_REF,
    },
    {
        "id": "shot_check",
        "module": "aiball3d.shot_check",
        "callable": "shot_check",
        "required_args": ("camera", "subjects", "frames"),
        "signature": "shot_check(camera, subjects, *, frames, cuts=(), phases=(), beats=(), allow_evaluation=False, ...)",
        "purpose": "Opt-in phase-aware camera pacing, cut preservation, and subject framing verification.",
        "doc_ref": DOCS_REF,
    },
    {
        "id": "camera_contact_sheet",
        "module": "aiball3d.camera_contact_sheet",
        "callable": "camera_contact_sheet",
        "required_args": ("camera", "frames", "out_dir"),
        "signature": "camera_contact_sheet(camera, frames, *, out_dir, allow_evaluation=False, tile_width=320, columns=4, ...)",
        "purpose": "Render a labeled Workbench beat contact sheet PNG across declared frames.",
        "doc_ref": DOCS_REF,
    },
    {
        "id": "image_crop",
        "module": "aiball3d.image_crop",
        "callable": "crop_image",
        "required_args": ("image_path", "out_dir"),
        "signature": "crop_image(image_path, *, out_dir, box=None, boxes=None, coord_mode='px', trim=False, max_dim=None, ...)",
        "purpose": "Crop image regions to PNGs outside the repo for token-efficient zoom/inspection (also inspect_image, image_overview).",
        "hint": "Pass one of box=[x0,y0,x1,y1] or boxes={name: box}; run image_overview() first on large sheets.",
        "doc_ref": DOCS_REF,
    },
    {
        "id": "split_sheet",
        "module": "aiball3d.image_crop",
        "callable": "split_sheet",
        "required_args": ("image_path", "out_dir"),
        "signature": "split_sheet(image_path, *, out_dir, mode='auto', cols=None, rows=None, col_splits=None, row_splits=None, names=None, trim=True, ...)",
        "purpose": "Split multi-panel turnaround or technical sheets into trimmed PNGs (also detect_panels).",
        "hint": "Use mode='auto' for divider lines or clean gutters, or mode='grid' with cols/rows or col_splits/row_splits.",
        "doc_ref": DOCS_REF,
    },
)

SKILLS_INDEX = (
    {
        "id": "astra-operations",
        "alias": "S6",
        "path": "skills/astra-operations/SKILL.md",
        "use_when": "Operating the live AIBALL 3D / Astra MCP bridge: status, Ask/YOLO posture, timeouts, and verification.",
    },
    {
        "id": "blender-5x-api",
        "alias": "S1",
        "path": "skills/blender-5x-api/SKILL.md",
        "use_when": "Checking uncertain Blender 5.2 LTS / 5.3 RNA properties, operators, or Geometry Nodes sockets before scripting.",
    },
    {
        "id": "blender-script-build",
        "alias": "S7",
        "path": "skills/blender-script-build/SKILL.md",
        "use_when": "Building or repairing props, architecture, vehicles, or procedural assets with one maintainable bpy script.",
    },
    {
        "id": "blender-mesh-qa",
        "alias": "S4",
        "path": "skills/blender-mesh-qa/SKILL.md",
        "use_when": "Interpreting mesh_audit findings, choosing tolerances/checks, MANIFOLD booleans, and verifying mesh repairs.",
    },
    {
        "id": "hard-surface-modelling",
        "alias": "S9",
        "path": "skills/hard-surface-modelling/SKILL.md",
        "use_when": "Modelling a recognizable vehicle, vessel, machine, building or prop from reference images to a finished standard; model first, then check.",
    },
    {
        "id": "assembly-fit",
        "alias": "FIT",
        "path": "skills/assembly-fit/SKILL.md",
        "use_when": "Snapping parts to evaluated surfaces and auditing mounts, overhangs, instanced assemblies, swept clearance and close-up junctions.",
    },
    {
        "id": "blender-orthographic-reconstruction",
        "alias": "S2",
        "path": "skills/blender-orthographic-reconstruction/SKILL.md",
        "use_when": "Reconstructing 3D objects from calibrated orthographic drawings with section and assertion checks.",
    },
    {
        "id": "reference-measurement",
        "alias": "RM",
        "path": "skills/reference-measurement/SKILL.md",
        "use_when": "Normalizing orthographic reference view scales and measurements into a JSON spec prior to an S7 build.",
    },
    {
        "id": "image-cropping",
        "alias": "CROP",
        "path": "skills/image-cropping/SKILL.md",
        "use_when": "Splitting multi-view turnaround/GA sheets or cropping high-res images and captures to save vision tokens and read small details.",
    },
    {
        "id": "blender-animation-workflow",
        "alias": "S8",
        "path": "skills/blender-animation-workflow/SKILL.md",
        "use_when": "Authoring Blender 5.x slotted Actions, camera moves, or rig keys and auditing motion/shot pacing.",
    },
    {
        "id": "blender-character-rigging",
        "alias": "RIG",
        "path": "skills/blender-character-rigging/SKILL.md",
        "use_when": "Rigging characters via Rigify, proxy weight transfer, Mixamo fallback, or detected MPFB and verifying poses.",
    },
)

PROMPT_GROUPS_INDEX = (
    {
        "id": "prompts_overview",
        "path": "prompts/README.md",
        "vocabulary": "prompts/vocabulary.md",
        "use_when": "Finding copy-paste build, check, repair, and reference-sheet prompts.",
    },
    {
        "id": "from_claude_core",
        "path": "prompts/from_claude/",
        "entries": ("build_brief", "checks", "repair", "reference_reconstruction", "staged_large_build", "chat_vessel_script"),
        "use_when": "Structured measurement-backed briefs, check mappings, targeted repairs, and multi-stage builds.",
    },
    {
        "id": "from_claude_categories",
        "path": "prompts/from_claude/categories/",
        "entries": (
            "01_building",
            "02_interior",
            "03_furniture_props",
            "04_product",
            "05_3d_print",
            "06_vehicle",
            "07_hard_surface",
            "08_mechanism",
            "09_game_kit",
            "10_low_poly",
            "11_scene",
            "12_camera_shot",
            "13_rigging",
            "14_scatter",
            "15_terrain",
            "16_logo_text",
        ),
        "use_when": "Pre-filled job briefs by Blender domain (architecture, furniture, vehicles, 3D print, rigging, etc.).",
    },
    {
        "id": "reference_and_build",
        "path": "prompts/reference_and_build/",
        "entries": (
            "build_rules",
            "vessel_script_build",
            "boat_ga_drawing",
            "aircraft_spacecraft_three_view",
            "component_greeble_sheet",
            "character_turnaround_sheet",
            "floating_platform_reference_sheet",
            "floating_platform_interior_sheet",
            "materials_reference_sheet",
        ),
        "use_when": "Image-model reference-sheet generators, general build rules, and one-script vessel reconstruction.",
    },
)


def get_capability_index() -> dict:
    """Return the complete compact capability index dictionary."""
    return {
        "version": __version__,
        "docs_ref": DOCS_REF,
        "tools": [dict(item) for item in TOOLS_INDEX],
        "skills": [dict(item) for item in SKILLS_INDEX],
        "prompt_categories": [dict(item) for item in PROMPT_GROUPS_INDEX],
    }


def _flat_items() -> list[dict]:
    items: list[dict] = []
    for entry in TOOLS_INDEX:
        items.append({"category": "tool", **entry})
    for entry in SKILLS_INDEX:
        items.append({"category": "skill", **entry})
    for entry in PROMPT_GROUPS_INDEX:
        items.append({"category": "prompt_category", **entry})
    return items


def _find_exact(name: str) -> dict | None:
    for entry in TOOLS_INDEX:
        if name in {entry["id"], entry["module"], f"{entry['module']}.{entry['callable']}"}:
            return {"category": "tool", **entry}
    for entry in SKILLS_INDEX:
        if name in {entry["id"], entry["alias"]}:
            return {"category": "skill", **entry}
    for entry in PROMPT_GROUPS_INDEX:
        if name == entry["id"] or name in entry.get("entries", ()):
            return {"category": "prompt_category", **entry}
    return None


def query_capability_index(*, name: str | None = None, offset: int = 0, limit: int = 20) -> dict:
    """Return a bounded, read-only slice of the AIBALL 3D capability index."""
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("offset must be >= 0 and limit must be 1..50")

    if name is not None:
        if not isinstance(name, str) or not name:
            raise ValueError("name must be a nonempty string")
        section_map = {
            "tools": [{"category": "tool", **item} for item in TOOLS_INDEX],
            "skills": [{"category": "skill", **item} for item in SKILLS_INDEX],
            "prompts": [{"category": "prompt_category", **item} for item in PROMPT_GROUPS_INDEX],
        }
        if name in section_map:
            items = section_map[name]
            total = len(items)
            return {
                "version": __version__,
                "docs_ref": DOCS_REF,
                "section": name,
                "items": list(islice(items, offset, offset + limit)),
                "total": total,
                "offset": offset,
                "next_offset": offset + limit if offset + limit < total else None,
            }
        exact = _find_exact(name)
        if exact is not None:
            return {
                "version": __version__,
                "docs_ref": DOCS_REF,
                "item": exact,
            }
        raise ValueError(f"Unknown toolkit capability {name!r}")

    items = _flat_items()
    total = len(items)
    return {
        "version": __version__,
        "docs_ref": DOCS_REF,
        "sections": ["tools", "skills", "prompts"],
        "items": list(islice(items, offset, offset + limit)),
        "total": total,
        "offset": offset,
        "next_offset": offset + limit if offset + limit < total else None,
    }
