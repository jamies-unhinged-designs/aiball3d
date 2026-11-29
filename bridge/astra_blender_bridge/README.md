# AIBALL 3D — Astra Connection Engine

**Live inspection, controlled editing and trusted add-on testing for Blender 5.2 LTS and 5.3.**

## What It Does

Use local stdio-MCP clients (Codex, Claude Code, or compatible generic stdio-MCP clients) to inspect your running Blender instance: scenes, selection, objects, mesh counts, transforms, collections, materials, shader nodes/links, modifiers, enabled add-ons, operator metadata, and the compact AIBALL 3D `toolkit` capability index. Enable permissions in Blender to create/transform/delete objects and run `aiball3d` verification scripts.

## Requirements

Blender 5.2 LTS or 5.3 (Python 3.13), a local stdio-MCP client (Codex, Claude Code, etc.), and Python 3.11+ on PATH for running the stdio MCP adapter. No pip packages, uv, uvx, or API key is required for the local stdio route.

## Blender Installation

Install the unified release archive `aiball3d-0.1.0.zip` (built by `package_release.py` at the repository root):

1. Open Blender 5.2 LTS or 5.3, then **Edit > Preferences > Add-ons**.
2. Open the menu at top right and choose **Install from Disk...**.
3. Select `aiball3d-0.1.0.zip` and enable **AIBALL 3D**.
4. In the 3D Viewport press **N**, open **AIBALL 3D**, and click **Start Bridge**.
5. Verify the panel shows **AIBALL 3D 0.1.0** and four permission checkboxes.

This is a legacy add-on ZIP (`astra_blender_bridge` internal module identity preserved) distributed under GPL-3.0-or-later; see [LICENSE.txt](LICENSE.txt). Both the add-on mode (`Ask`/`YOLO`) and bridge port persist in Add-on Preferences across `.blend` file loads and restarts; click **Start Bridge** to start it manually.

## Client Setup (Codex, Claude Code, Generic stdio-MCP)

1. If absent, install Python 3.11+ (Windows: [python.org](https://www.python.org/downloads/) with PATH enabled; Linux/macOS: system `python3`).
2. Locate the installed add-on folder shown in **Edit > Preferences > Add-ons > AIBALL 3D** (or run from `bridge/astra_blender_bridge/` in a source checkout):
   - **Codex (Windows):** double-click `setup_windows.bat` or run `py -3 setup_codex.py`
   - **Codex (Linux / macOS):** `python3 setup_codex.py`
   - **Claude Code:** `python3 setup_codex.py --client claude-code`
   - **Generic stdio-MCP client:** `python3 setup_codex.py --client generic` (prints JSON snippet without writing files)
3. Look for **AIBALL 3D configured** (or **already configured**). The script backs up settings and preserves unrelated MCP entries.
4. Restart your client's MCP connection (or quit and reopen it).
5. Ask **Is AIBALL 3D connected?** It should report `connected: true`, the live Blender version, `version: "0.1.0"`, and `toolkit` status/location.
6. Ask **Inspect my Blender scene** or **Discover AIBALL 3D toolkit capabilities** (`astra_inspect` with `kind="toolkit"`).

Custom port: pass `--port 8767` to `setup_codex.py` and match it in Blender's **AIBALL 3D** panel/preferences. Separate Blender instances need distinct ports.
Safe removal: `python3 setup_codex.py --remove` (or `--client claude-code --remove`) removes only the entry written by `setup_codex.py`.

## Connecting

DISCONNECTED while listening can mean no adapter has called yet. CONNECTED means an authenticated adapter socket is open. Test Connection checks local state; an MCP `astra_status` request is the end-to-end test. Stop Bridge closes clients and in Ask mode clears mutation permissions. Optional [Hands-free setup](../../docs/HANDS_FREE_SETUP.md) starts the bridge on GUI launch and after file loads.

## Using It From Normal Codex Chat

Ask naturally. Codex must read current state, identify the target, verify
permissions, act, then read the result. Exact names and current session IDs
protect structured transforms/deletion from stale targets. Lists are paginated.

## Using Reference Images/Files With Codex

Attach references in chat where supported. Codex interprets the reference while
Astra supplies Blender data. This version does not provide viewport screenshots.

## Permissions

Inspection is always available while running. Mutation switches start off and
reset on Stop Bridge, file load and restart; they are not saved.

| Control | What it enables |
|---|---|
| Edit Scene | Structured cube creation and transforms |
| Delete | Object deletion, also requiring Edit Scene |
| Python | One required switch for trusted development code |
| File Operations | One required switch for code that can access files |
| Lock Bridge | Clears all four switches |

**Python, operator execution/polling and add-on reload require all four switches.**
Third-party add-on code can delete data and write files, so Python alone cannot
safely authorize it while claiming those actions remain blocked. These tools run
trusted code with full Blender/Python access, not in a sandbox. The bridge rejects
execution before it starts if any switch is off. No MCP tool grants permissions.
Once trusted code is allowed, it has full process/user privileges, including the
ability to alter bridge state. Enable all four only for trusted development tests,
preferably in a disposable test file; click Lock Bridge afterward.
Lock Bridge cannot interrupt code already running on Blender's main thread.

## Example Commands

- Inspect my Blender scene.
- What do I have selected, and what are its dimensions?
- Inspect its modifiers and material slots.
- Read this material's shader nodes and explain why it might look shiny.
- Create a test cube, then move it two Blender units right.
- Check whether our add-on is enabled and its operator is registered.
- Reload our development add-on and test its operator; report any exception.

## Add-on Development

Read the exact enabled module and operator names first. Enable all four switches
in Blender for testing. Use `astra_develop` to reload an enabled add-on, test an
operator's poll, execute it with JSON keyword arguments, or run a short Python
test script. Python may assign a small JSON-compatible value to `result`.
Printed output and exceptions/tracebacks are returned with bounded size.

Reload is best-effort and refuses Astra/AIBALL 3D itself. Add-ons with custom module state
may need a Blender restart. Failed registration can leave the add-on disabled.
Operator execution uses EXEC_DEFAULT in current context; the bridge does not
invent a viewport context. Trusted scripts may use bpy.context.temp_override
with verified window/area/region values for context-sensitive operations.

Keep tests short: execution is synchronous and can freeze Blender's UI. Adapter
requests time out after 60 seconds. Timeout means **outcome unknown**, not rollback
or cancellation. Inspect before retrying. Data API edits have no guaranteed undo
step; save your work first. Errors can occur after partial changes.
Materials, meshes and other advanced edits are available through trusted Python;
this version's structured edit tool covers cubes, transforms and object deletion.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Only two MCP tools | Restart your MCP client to load the updated adapter. |
| Toolkit conflict reported | Check `astra_status` (`toolkit`) and remove duplicate `aiball3d` copies from `PYTHONPATH`. |
| Bridge stopped/refused | Click Start Bridge in Blender. |
| No active selected object | Select the intended object and inspect again. |
| Target ID changed | Inspect again before editing. |
| Permission rejected | Enable the required switches in Blender; development needs all four. |
| Timeout/busy | Finish dialogs/long operations, then inspect before retrying. |
| Port occupied | Choose another port in both Blender (`AIBALL 3D` preferences/panel) and `setup_codex.py --port`. |
| Firewall prompt | Local stdio-MCP needs loopback only, not public/LAN access. |
| MCP config incorrect | Re-run `setup_codex.py --check` or check Python/adapter paths in your client config. |
| Reload/Python exception | Read returned traceback, fix code, re-enable/restart target if necessary. |
| Operator poll failed | Correct mode, selection and context. |
| Response too large | Reduce limit and use pagination. |

## Updating

Stop Bridge, install the new `aiball3d-*.zip` in Blender Preferences, and restart Blender. Re-run `setup_codex.py` only if the add-on path changed, then restart your MCP client. Avoid loading two copies of `astra_blender_bridge` or `aiball3d`.

## Uninstalling

Stop Bridge; disable/remove **AIBALL 3D** (`astra_blender_bridge`) in Blender Preferences. Run `python3 setup_codex.py --remove` (or `--client claude-code --remove`) to remove only the entry created by `setup_codex.py`. Optional stale discovery files are under `.astra-blender-bridge` in your user home.

See the [AIBALL 3D README](../../README.md) for release installation and the [changelog](../../CHANGELOG.md) for release notes.
Run the standard-library tests from this directory with `python -S -B -m unittest discover -s tests -v`.
[Official Codex MCP setup](https://developers.openai.com/codex/mcp/).
