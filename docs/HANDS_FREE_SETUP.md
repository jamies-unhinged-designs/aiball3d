# Hands-free setup runbook (for agents)

Use this to set up AIBALL 3D on a trusted computer so coding agents can open Blender and start work without a person starting the bridge or unlocking YOLO. Review the trust warning in [Hands-free](../README.md#hands-free) before setup.

Only do this on a computer whose owner has asked for hands-free agent work.

## Steps

1. **Prepare the source.** Use an up-to-date AIBALL 3D source checkout.
2. **Build the add-on.** `python -B package_release.py` (Windows: `py -3.13 -B package_release.py`) → `dist/aiball3d-0.1.0.zip`.
3. **Pick the Blender.** Use the Blender 5.2 LTS (or 5.3) GUI installation the agents normally use on this computer. Prefer 5.2 LTS on older Intel graphics (README display notes).
4. **Install.** Install and enable the rebuilt ZIP in that Blender, replacing any older AIBALL 3D / `astra_blender_bridge` add-on. Keep the existing port and other settings.
5. **Turn on Hands-free.** In AIBALL 3D preferences: **Hands-free (trusted machine)** on, **Permission Mode** YOLO. Save preferences.
6. **Enable recovery for each agent client already set up for AIBALL 3D** (run from the installed add-on folder; keep other MCP settings):
   - Codex: `setup_codex.py --enable-recovery "<full path to blender executable>"`
   - Claude Code (if present): add `--client claude-code` to the same command.
   - If an entry already exists, run the same command with `--remove` first, then add it again.
   - Use the same `--port` as the add-on if it is not 8766.
7. **Reconnect.** Restart the agent client or open a new chat/task so it loads `astra_recover`. An already-open chat may not refresh its tool list.
8. **Test with Blender closed:** `astra_status` (expect `blender_not_running`) → `astra_recover` → `astra_status`. Pass = Blender opens, `connected: true`, mode `yolo`, editing unlocked, status bar shows `AIBALL 3D: YOLO (hands-free)`. Call `astra_recover` again: it should report `reused`.
9. **Leave it on.** Hands-free, YOLO and recovery stay enabled.

## Linux notes

Same steps. The Blender executable is usually the `blender` file inside the extracted Blender folder (or `/usr/bin/blender` for a system install). A desktop session is required: recovery opens GUI Blender, not a headless one.

## If it fails

- `bridge_unavailable` / "Blender is already running": that Blender was started before Hands-free was saved. Close it, or use **Start Bridge** once.
- Port conflict in the status bar: another program or a second Blender holds the port. Close it or change both ports (add-on and `--port`).
- `process_check_failed`: Check the error for details about the failed Blender process check.
- Editing still locked: check the saved mode is YOLO, Hands-free is on, and nobody pressed **Lock Bridge** in this session.
