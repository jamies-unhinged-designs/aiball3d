# AIBALL 3D

**AIBALL 3D** (`aiball3d`, v0.1.0) helps AI coding agents build 3D props, scenes, characters, and animations in Blender and **verify the result from real scene data**, rather than guessing from text or screenshots alone. Agents write standard `bpy` scripts; `aiball3d` measures topology, bounds, clearances, cross-sections, animation bindings, and camera framing.

- **Version:** `0.1.0`
- **Supported Blender versions:** **5.2 LTS** and **5.3** (Python **3.13**)
- **Runtime dependencies:** `bpy`, `bmesh`, `mathutils`, and the Python standard library only
- **License:** [GPL-3.0-or-later](./LICENSE) (includes the bundled Astra Blender Bridge engine)

---

## Quick installation

AIBALL 3D ships as **one legacy Blender add-on archive (`aiball3d-0.1.0.zip`)** containing the Blender add-on & live MCP bridge, the bundled `aiball3d` Python package, the stdio MCP adapter (`mcp_server.py`), setup scripts, workflow skills, prompt pack, examples, and tool reference.

Live Astra Bridge operations require **GUI Blender**. Standalone toolkit builds and QA scripts can run in **background Blender** with `blender --background --python script.py` or in Python 3.13 with the supported `bpy` wheel.

### 1. Install and enable AIBALL 3D in Blender (Windows, Linux, macOS)

1. Download `aiball3d-0.1.0.zip` (do **not** unzip it manually for Blender).
2. Open Blender **5.2 LTS** or **5.3** and go to **Edit > Preferences > Add-ons**.
3. Open the menu in the top-right corner and choose **Install from Disk...**.
4. Select `aiball3d-0.1.0.zip` and enable **AIBALL 3D**.
   - Enabling the add-on automatically makes `aiball3d` importable inside Blender—no separate Python installation is required.
   - Open **Edit > Preferences > Add-ons > AIBALL 3D** to see your detected `MCP Adapter` (`mcp_server.py`) path, configure the persistent bridge port (default `8766`), or choose **Ask** / **YOLO** permission mode.
5. In the 3D Viewport, press **N**, open the **AIBALL 3D** sidebar tab, and click **Start Bridge**.
   - On a trusted machine, you can enable **Hands-free (trusted machine)** in either location and save Blender Preferences to start the bridge automatically the next time Blender opens or loads a file.

> **Windows Blender 5.3 display note:** Blender 5.3 defaults to the Vulkan GPU backend on Windows. If the Blender window appears black or garbled, launch Blender with `--gpu-backend opengl`, or open **Edit > Preferences > System > GPU Backend > OpenGL** (where available) and restart Blender.
>
> **Older Intel graphics (Blender 5.3.0):** on some older Intel UHD GPUs (for example 10th-generation laptops), 5.3.0 drew letters missing from the UI even with OpenGL ([Blender issue #166428](https://projects.blender.org/blender/blender/issues/166428)). The fix is merged for Blender 5.4 and was flagged for backport to 5.3.x; check your 5.3 build for it. Until then, use Blender 5.2 LTS for GUI work on these machines. Background scripts are unaffected by this display issue.

### 2. Connect your local MCP client

Requires **Python 3.11+** (`python` / `py -3` on Windows, `python3` on macOS/Linux) and a client that supports **local stdio MCP** servers.

Blender installs the unified add-on (including `mcp_server.py` and `setup_codex.py`) in your Blender user add-ons folder (also shown in **Edit > Preferences > Add-ons > AIBALL 3D**):

- **Windows:** `%APPDATA%\Blender Foundation\Blender\<version>\scripts\addons\astra_blender_bridge\`
- **Linux:** `~/.config/blender/<version>/scripts/addons/astra_blender_bridge/`
- **macOS:** `~/Library/Application Support/Blender/<version>/scripts/addons/astra_blender_bridge/`

Run the setup script from that installed add-on folder (or from `bridge/astra_blender_bridge/` in a source checkout) using the detected paths—it backs up existing config and preserves unrelated MCP servers:

- **Codex:**
  - **Windows:** double-click `setup_windows.bat`, or run `py -3 setup_codex.py`
  - **Linux / macOS:** `python3 setup_codex.py --check` then `python3 setup_codex.py`
- **Claude Code:**
  - `python3 setup_codex.py --client claude-code --check` then `python3 setup_codex.py --client claude-code`
- **Generic stdio-MCP clients (Cursor, VS Code, Windsurf, Claude Desktop, etc.):**
  - Print the exact detected JSON snippet and CLI command without modifying files:

    ```sh
    python3 setup_codex.py --client generic
    ```

- **Custom port:** pass `--port 8767` to `setup_codex.py` and set the same port in **AIBALL 3D** (Preferences or the sidebar before **Start Bridge**). Port changes persist in Blender Add-on Preferences across `.blend` file loads and restarts.
- **Safe removal:** remove only the entry written by `setup_codex.py` (never touching custom or unrelated entries):

  ```sh
  python3 setup_codex.py --remove
  python3 setup_codex.py --client claude-code --remove
  ```

Restart your MCP client connection (or reopen Codex / Claude Code), verify the bridge is listening in Blender, and ask:

> *Is AIBALL 3D connected?*

It should report `connected: true`, your Blender version, `version: "0.1.0"`, the live `toolkit` provenance (`importable: true`, `package_root`), and the current permission mode (`ask` or `yolo`). Agents can then call `astra_inspect` with `kind="toolkit"` for a compact capability index of toolkit functions, skills, and prompt categories without loading the entire reference up front.

Codex lists the server as `astra_blender_bridge`, the internal name retained for compatibility.

> **Unsupported clients:** Automatic connection is **not** promised or provided for remote/web-only AI clients that lack local stdio MCP support (for example, ChatGPT web without a separately configured tunnel).

### Optional GUI Blender recovery

To let a local modelling agent start Blender after it closes or crashes, opt in by passing the full GUI executable path to setup. On Windows, run this in PowerShell from the folder containing `setup_codex.py`, substituting your actual install path:

```powershell
py -3 setup_codex.py --enable-recovery "C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"
```

Use `python3` on Linux or macOS. On macOS select the executable inside the app, typically `/Applications/Blender.app/Contents/MacOS/Blender`. If setup already owns an entry, run `setup_codex.py --remove` for the same client before adding the new options. To opt out, remove the entry and rerun setup without `--enable-recovery`. Reconnect MCP after each change.

Call `astra_status`, then `astra_recover` if disconnected, then `astra_status` again before modelling. Recovery reuses a verified bridge with its live permissions or launches a single GUI Blender with its usual startup file and saved preferences. With **Hands-free** off, recovery starts locked and saved **YOLO** requires **Unlock YOLO** in Blender. Fully unattended editing requires both saved **Hands-free** and saved **YOLO**.

If Blender is open with no responding bridge, use **Start Bridge** in that instance and check the saved port. If recovery times out, check the open Blender window or reported error. A port conflict requires checking the listener and matching adapter and add-on ports. After a crash, use Blender's recovery controls to reopen any unsaved scene you need.

### Hands-free

**Hands-free (trusted machine)** is off by default. It starts the bridge on the saved port at GUI startup and after file loads. Blender's status bar reports a port conflict. Ask keeps its usual permission switches and resets. Saved YOLO starts unlocked and displays **`AIBALL 3D: YOLO (hands-free)`**. **Lock Bridge** still protects the current Blender session across file loads until you use **Unlock YOLO** or change modes. [Step-by-step setup for agents](./docs/HANDS_FREE_SETUP.md)

> **Trust warning.** With Hands-free and YOLO enabled, connected local agents can edit Blender without a click and run Python with your full user permissions. Enable this combination only on a trusted machine with trusted local clients.

Before starting new work in a shared Blender session, inspect `bpy.data.filepath` and `bpy.data.is_dirty` through the existing `astra_develop` tool once its permissions are available. For unsaved changes, including known script edits that the dirty flag can miss, save a timestamped `.blend` beside the original with `bpy.ops.wm.save_as_mainfile(copy=True, filepath=...)`. Use `bpy.app.tempdir` if the scene has never been saved. Verify the copy before opening a new file and report its path. For a saved, unchanged scene, open a new file directly. Recheck `astra_status` after the load and save your own work to the task's project path. Follow the [Astra operations scene-safety steps](./skills/astra-operations/SKILL.md).

### Optional standalone Python install (outside Blender's add-on)

If you want to `import aiball3d` in a standalone Python 3.13 + `bpy` environment (for headless scripts or CI) without enabling the Blender add-on, run `setup_aiball3d.py` with that Python interpreter:

```sh
python setup_aiball3d.py --check
python setup_aiball3d.py
```

Options: `--target DIR`, `--pth`, `--uninstall`.

---

## Tested platform combinations

| Platform & runtime | What has been tested | Status |
|---|---|---|
| **Linux (x86_64) + Python 3.13 + `bpy==5.2.4`** | Pure suites, all Blender headless suites, unified add-on ZIP install/enable/import, Ask/YOLO, port persistence, conflict detection, loopback + MCP stdio | **Tested in CI** |
| **Linux (x86_64) + Python 3.13 + `bpy==5.3.0`** | Pure suites, all Blender headless suites, unified add-on ZIP install/enable/import, Ask/YOLO, port persistence, conflict detection, loopback + MCP stdio | **Tested in CI** |
| **Windows 11 + portable Blender 5.2.5 LTS GUI** | Unified ZIP install in a clean profile, Codex MCP, custom port 8767 persistence, quick-start, 222-bone Rigify rig, Hands-free recovery and reuse, status bar, and scene-safety copy | **Live-tested** |
| **Windows 11 + portable Blender 5.3.0 GUI** | Live check with `--gpu-backend opengl`; older Intel graphics still showed the UI text glitch described above | **Live-tested with OpenGL** |
| **macOS GUI & Linux GUI** | Standard Blender add-on & stdio MCP paths documented; live GUI/MCP runs not yet verified on macOS or Linux GUI | **Not yet live-tested** |

---

## Permissions & security (`Ask` vs `YOLO`)

AIBALL 3D (via its internal Astra connection engine) always separates read-only inspection from scene or Python execution:

- **Inspection (`astra_status`, `astra_diagnostics`, `astra_inspect`):** active whenever the bridge is running, including `kind="toolkit"` discovery.
- **Ask mode (default):** all four mutation switches (`Edit Scene`, `Delete`, `Python`, `File Operations`) start **off** and reset automatically on add-on registration, file load, and **Stop Bridge**.
- **YOLO mode:** enabled only by you in Blender's **AIBALL 3D** panel or Add-on Preferences; keeps all four switches unlocked across `.blend` file loads and restarts unless you click **Lock Bridge**, and displays a red **`AIBALL 3D: YOLO`** warning in the panel and status bar.

> **Security notice:** Enabling all four permission switches—or switching to **YOLO** mode—grants any connected MCP client or agent **unrestricted Python execution with Blender's full process and user file permissions**. It is not a sandbox. Use it only with trusted tools on saved or disposable scenes, and click **Lock Bridge** whenever you want edits and Python execution blocked.

---

## Five-minute quick-start example

The self-contained [`examples/quickstart.py`](./examples/quickstart.py) script builds a two-object prop (`Quickstart_Plinth` and `Quickstart_Crate`) inside an owned `AIBALL3D_Quickstart` collection, seeds an `0.08 BU` (80 mm) vertical gap between the crate and the plinth, inspects the prop with `scene_digest`, `mesh_audit`, and `spatial_map`, detects and fixes the gap, and re-verifies contact.

Run it with Python 3.13 + `bpy` (or Blender in background mode):

```sh
python -B examples/quickstart.py
```

Or via Blender's executable:

```sh
blender --background --python examples/quickstart.py
```

Expected output:

```text
=== AIBALL 3D Quickstart: Step 1 (Initial build with seeded defect) ===
scene_digest: 2 quickstart objects found
mesh_audit:   status=no_issues_found
FAIL: placement defect detected (sampled_gap, clearance=0.0800 BU)
=== AIBALL 3D Quickstart: Step 2 (After lowering crate onto plinth) ===
scene_digest: 2 quickstart objects found
mesh_audit:   status=no_issues_found
PASS: crate rests on plinth (within_tolerance, clearance=0.000000 BU)
```

---

## Prompt pack

[`prompts/`](./prompts/README.md) has copy-paste prompts for building with AIBALL 3D, in two labelled sets. **Reference and build prompts** include image-model prompts that turn one concept image into a clean technical drawing (boats, aircraft and spacecraft, parts, characters, floating structures, materials), plus build rules and a one-script vessel build. **Claude's prompts** are written for an agent that measures its own work: a general [build brief](./prompts/from_claude/build_brief.md), 16 ready-made prompts for the main kinds of Blender job, a requirement-to-tool check table, a staged plan for very large builds and a repair prompt.

---

## Main inspection and verification tools

All verification tools live in `aiball3d` and return bounded JSON reports designed for Blender 5.2 LTS and 5.3's main thread:

```python
import bpy, tempfile
from aiball3d.scene_digest import scene_digest
from aiball3d.mesh_audit import mesh_audit
from aiball3d.in_session_capture import capture_scene_views

print(scene_digest())
print(mesh_audit())  # audits currently selected mesh objects
print(capture_scene_views(list(bpy.context.selected_objects),
                          out_dir=tempfile.mkdtemp(prefix="aiball-")))
```

| Tool | Python module | Purpose |
|---|---|---|
| **T1 API probe** | [`aiball3d/api_probe.py`](./aiball3d/api_probe.py) | Check Blender 5.2/5.3 RNA types, operator signatures, defaults, and compatibility hints |
| **T2 Mesh audit** | [`aiball3d/mesh_audit.py`](./aiball3d/mesh_audit.py) | Check topology, winding, holes, duplicates, transforms, dimensions, and pair overlaps |
| **T3 View capture** | [`aiball3d/in_session_capture.py`](./aiball3d/in_session_capture.py) | Calibrated orthographic/perspective PNG captures (plus Linux-only `isolated_capture.py`) |
| **T4 Run guard** | [`aiball3d/run_guard.py`](./aiball3d/run_guard.py) | Bounded added/removed/changed object tracking and exception reporting |
| **T5 Scene digest** | [`aiball3d/scene_digest.py`](./aiball3d/scene_digest.py) | Compact scene inventory with optional source-script provenance tags |
| **T8 Lines scan** | [`aiball3d/lines_scan.py`](./aiball3d/lines_scan.py) | Cross-section width scans along axes against target tables |
| **T9 Node/modifier dump** | [`aiball3d/node_modifier_dump.py`](./aiball3d/node_modifier_dump.py) | Inspect and diff modifiers, Geometry Nodes, and shader node trees |
| **T11 Spatial map** | [`aiball3d/blender_spatial.py`](./aiball3d/blender_spatial.py), [`aiball3d/spatial/`](./aiball3d/spatial/) | Measure clearance/gaps between a subject mesh and an explicit support mesh |
| **Reference measurement** | [`aiball3d/reference_measurement.py`](./aiball3d/reference_measurement.py), [`aiball3d/reference_assertions.py`](./aiball3d/reference_assertions.py) | Normalize orthographic reference specs (`python -B -m aiball3d.reference_measurement`) and assert mesh dimensions/sections |
| **Image cropping** | [`aiball3d/image_crop.py`](./aiball3d/image_crop.py) | Inspect images, generate token-saving coordinate overviews, crop zoom regions, and split turnaround/multi-view sheets |
| **Animation & camera checks** | [`aiball3d/anim_audit.py`](./aiball3d/anim_audit.py), [`aiball3d/motion_check.py`](./aiball3d/motion_check.py), [`aiball3d/shot_check.py`](./aiball3d/shot_check.py), [`aiball3d/camera_contact_sheet.py`](./aiball3d/camera_contact_sheet.py) | Static Action/slot/constraint audits, opt-in sampled bone/object motion, phase-aware shot pacing, and labeled beat contact sheets |
| **Capability index** | [`aiball3d/capability_index.py`](./aiball3d/capability_index.py) | Compact, read-only index of toolkit functions, skills, and prompt categories (exposed via `astra_inspect` `kind="toolkit"`) |

Full signatures, byte caps, error codes, and edge cases are documented in [`docs/TOOLS_REFERENCE.md`](./docs/TOOLS_REFERENCE.md).

### Included workflow skills & examples

- **Workflow skills ([`skills/`](./skills/)):**
  - [S1 Blender 5.x API](./skills/blender-5x-api/SKILL.md)
  - [S2 Orthographic reconstruction](./skills/blender-orthographic-reconstruction/SKILL.md)
  - [S4 Mesh QA](./skills/blender-mesh-qa/SKILL.md)
  - [S6 Astra operations](./skills/astra-operations/SKILL.md)
  - [S7 Script-first build](./skills/blender-script-build/SKILL.md)
  - [S8 Animation workflow](./skills/blender-animation-workflow/SKILL.md)
  - [S9 Hard-surface modelling](./skills/hard-surface-modelling/SKILL.md)
  - [Assembly fit](./skills/assembly-fit/SKILL.md)
  - [Character rigging](./skills/blender-character-rigging/SKILL.md)
  - [Image cropping](./skills/image-cropping/SKILL.md)
  - [Reference measurement](./skills/reference-measurement/SKILL.md)
- **Additional examples ([`examples/`](./examples/)):**
  [`build_desk_lamp.py`](./examples/build_desk_lamp.py), [`reference_assertion_demo.py`](./examples/reference_assertion_demo.py), [`animate_workshop.py`](./examples/animate_workshop.py), [`animate_camera_shots.py`](./examples/animate_camera_shots.py), and [`rig_test_character.py`](./examples/rig_test_character.py).

### Optional rigging add-ons

AIBALL 3D has **no mandatory third-party add-ons**. The [character-rigging skill](./skills/blender-character-rigging/SKILL.md) operates Blender's existing tools when you request a rigging workflow:

- **Rigify:** bundled with Blender (disabled by default); used only when explicitly authorized.
- **MPFB:** optional third-party add-on; used only if already installed and working on MakeHuman-compatible characters.
- **Mixamo:** optional manual fallback where you upload an exported FBX on your own account and re-import the rigged result.

---

## Known limitations

- **Measured checks vs. artistic quality:** Passing `mesh_audit`, `spatial_map`, `assert_reference`, `anim_audit`, or `shot_check` proves only the stated structural, topological, clearance, dimensional, or sampled predicates on inspected targets. Tools do **not** evaluate aesthetics, artistic proportions, shading quality, hidden interior topology, unmapped features, or full physical stability.
- **Evaluation & side effects:** `mesh_audit` and `lines_scan` default to cached viewport data (which has unknown freshness) unless you opt into `evaluated=True, refresh=True`. Explicit evaluation refreshes, `T3` captures, `motion_check`, `shot_check`, and `camera_contact_sheet` evaluate the scene and may run Blender handlers whose side effects are not rolled back.
- **Scale & traversal caps:** `T11 spatial_map` inspects plain/evaluated target pairs within bounded vertex/triangle/ray limits and does not expand instances. `motion_check` and `shot_check` cap bone/constraint dependency traversal at 256 records—complex generated Rigify rigs exceed this cap (`dependency_limit`) and require pairing `anim_audit` with `camera_contact_sheet` and explicit evaluated checks.
- **Unbuilt features:** Image-based reference comparison (`ref_compare`), automated add-on diagnostics (`T6`), test runner (`T7`), dedicated rig audit (`T10`), facial rigging, and Blender extension manifests are not part of v0.1.0.
- **Linux headless vs. live GUI:** Automated suite verification runs on Linux with official `bpy==5.2.4` and `bpy==5.3.0` wheels and software OpenGL/EGL; it does not test Windows/macOS GPU drivers, live viewport responsiveness, or interactive GUI playback.

---

## Package layout & changelog

- [`aiball3d/`](./aiball3d/) — AIBALL 3D Python package (`aiball3d.__version__ == "0.1.0"`)
- `bridge/astra_blender_bridge/` (source repo) / `astra_blender_bridge/` (installed add-on ZIP) — Astra connection engine, MCP adapter (`mcp_server.py`), and client setup script (`setup_codex.py`)
- [`docs/TOOLS_REFERENCE.md`](./docs/TOOLS_REFERENCE.md) — detailed tool APIs, limits, and contracts
- [`examples/`](./examples/) — self-contained quick-start and feature examples
- [`skills/`](./skills/) — agent workflow skills
- [`prompts/`](./prompts/README.md) — copy-paste prompt pack
- [`setup_aiball3d.py`](./setup_aiball3d.py) — optional standalone Python installer
- [`CHANGELOG.md`](./CHANGELOG.md) — release notes
- [`LICENSE`](./LICENSE) — GPL-3.0-or-later license
