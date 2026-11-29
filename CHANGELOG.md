# Changelog

All notable changes to **AIBALL 3D** are documented in this file.

## 0.1.0 (2026-11-17)

Initial public release candidate of **AIBALL 3D** (`aiball3d`), targeting Blender 5.2 LTS and 5.3 on Python 3.13 with standard-library-only runtime dependencies (`bpy`, `bmesh`, `mathutils`).

### Highlights

- **Unified AIBALL 3D Blender add-on ZIP (`aiball3d-0.1.0.zip`):** legacy add-on package retaining internal `astra_blender_bridge` compatibility while bundling the `aiball3d` toolkit (auto-importable on enable with conflict detection), `mcp_server.py`, client setup scripts, `skills/`, `prompts/`, `examples/`, and `docs/TOOLS_REFERENCE.md`.
- **Inspection & verification tools:**
  - `aiball3d.api_probe` (T1 Blender API signature and compatibility checks)
  - `aiball3d.mesh_audit` (T2 topology, normals, holes, duplicates, transforms, dimensions, interpenetration)
  - `aiball3d.in_session_capture` and `aiball3d.isolated_capture` (T3 calibrated orthographic and perspective view captures)
  - `aiball3d.run_guard` (T4 bounded object-change tracking and error reporting)
  - `aiball3d.scene_digest` (T5 compact scene summary with optional source-line provenance)
  - `aiball3d.lines_scan` (T8 cross-section station scanning)
  - `aiball3d.node_modifier_dump` (T9 modifier and shader/geometry node inspection and diffing)
  - `aiball3d.blender_spatial` / `aiball3d.spatial` (T11 subject-on-support clearance mapping)
  - `aiball3d.reference_measurement` and `aiball3d.reference_assertions` (calibrated orthographic spec normalization and mesh assertions)
  - `aiball3d.anim_audit`, `aiball3d.motion_check`, `aiball3d.shot_check`, and `aiball3d.camera_contact_sheet` (static binding audits, opt-in sampled motion/shot pacing checks, and labeled camera contact sheets)
  - `aiball3d.capability_index` (compact capability index for token-efficient discovery via `astra_inspect` `kind="toolkit"` and `astra_status` toolkit provenance)
- **Bundled Astra connection engine & MCP setup:** live loopback + token-authenticated MCP server (`AIBALL 3D`) with persistent `Ask` / `YOLO` mode (`AIBALL 3D: YOLO` warning, `Lock Bridge`), persistent bridge port in Add-on Preferences, and `setup_codex.py` support for Codex, Claude Code, generic stdio-MCP output, and safe `--remove`.
- **Opt-in Hands-free bridge:** starts on GUI launch and file load, shows port conflicts in the status bar, and lets saved YOLO start unlocked on trusted machines. Explicit Lock still applies for the current session. Windows recovery filters the process survey to Blender and retries a slow query. The Astra operations skill documents saving a copy of dirty scenes before starting fresh work.
- **Release preparation fixes:** Windows recovery recognizes an empty Blender process list in any locale. Astra reports `client_slots_full` when all slots are occupied and releases idle authenticated connections after 30 seconds. Image overviews and in-session captures can opt into unique run suffixes while retaining no-overwrite defaults. The live workflow now covers deferred empty-file loading and scoped GLB export after a load.
- **Public workflow skills (`skills/`):** guidance for Blender 5.x API usage, script-first modeling, mesh QA, orthographic reconstruction, reference measurement, animation workflows, existing rigging tools (`blender-character-rigging`), and Astra operations.
- **Prompt pack (`prompts/`):** two labelled sets: reference and build prompts (`reference_and_build/`: reference-sheet image prompts, build rules, one-script vessel build) and Claude's AIBALL 3D-native prompts (`from_claude/`: build brief, 16 job prompts, check table, staged large build, repair); included in the release archive.
- **Onboarding & packaging:** reproducible unified add-on builder (`package_release.py`), optional standalone Python installer (`setup_aiball3d.py`), five-minute quick-start script (`examples/quickstart.py`), public `README.md`, `LICENSE` (GPL-3.0-or-later), and `docs/TOOLS_REFERENCE.md`.
