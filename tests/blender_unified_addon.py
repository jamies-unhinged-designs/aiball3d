# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender 5.2 LTS / 5.3 isolated integration tests for the unified AIBALL 3D ZIP."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import package_release


def _run_isolated_blender(code: str, *, user_config: Path, user_scripts: Path, cwd: Path, extra_env: dict | None = None):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["BLENDER_USER_CONFIG"] = str(user_config)
    env["BLENDER_USER_SCRIPTS"] = str(user_scripts)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )


class UnifiedAddonIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp_path = Path(cls._tmp.name)
        cls.dist_dir = cls.tmp_path / "dist"
        cls.neutral_cwd = cls.tmp_path / "neutral"
        cls.neutral_cwd.mkdir()
        artifacts = package_release.build_release(cls.dist_dir, root=REPO_ROOT)
        cls.addon_zip = artifacts["addon_zip"]

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_install_enable_import_discovery_auth_port_persistence_and_disable(self):
        cfg_dir = self.tmp_path / "cfg_main"
        scripts_dir = self.tmp_path / "scripts_main"
        cfg_dir.mkdir()
        scripts_dir.mkdir()
        blend_file = self.tmp_path / "port_scene.blend"

        script = f"""
import json, runpy, sys, time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import bpy, addon_utils

repo_root = Path({str(REPO_ROOT)!r}).resolve()
assert str(repo_root) not in [str(Path(p).resolve()) for p in sys.path if p], sys.path

bpy.ops.preferences.addon_install(filepath={str(self.addon_zip)!r}, overwrite=True)
addon_utils.enable("astra_blender_bridge", default_set=True)

import astra_blender_bridge as astra
from astra_blender_bridge import api
from astra_blender_bridge.recovery import start_in_blender

# 1. Bundled toolkit is immediately importable without external PYTHONPATH.
import aiball3d
from aiball3d import scene_digest, mesh_audit, blender_spatial, reference_measurement, reference_assertions, anim_audit, capability_index, image_crop

addon_dir = (Path({str(scripts_dir)!r}) / "addons" / "astra_blender_bridge").resolve()
assert addon_dir.is_dir(), addon_dir
assert Path(aiball3d.__file__).resolve().is_relative_to(addon_dir / "aiball3d"), aiball3d.__file__
assert aiball3d.__version__ == "0.1.0"

# All skills, prompts, docs, and setup scripts live inside the installed add-on.
for rel in (
    "mcp_server.py",
    "recovery.py",
    "setup_codex.py",
    "setup_windows.bat",
    "docs/TOOLS_REFERENCE.md",
    "skills/astra-operations/SKILL.md",
    "skills/blender-character-rigging/SKILL.md",
    "skills/image-cropping/SKILL.md",
    "prompts/README.md",
    "prompts/from_claude/categories/03_furniture_props.md",
):
    assert (addon_dir / rel).is_file(), rel
assert len(list((addon_dir / "skills").glob("*/SKILL.md"))) == 11
assert len(list((addon_dir / "prompts").rglob("*.md"))) >= 30

# 2. Status provenance and MCP toolkit capability index.
st = astra.status()
assert st["bridge"] == "AIBALL 3D", st
assert st["version"] == "0.1.0", st
assert st["engine"] == "Astra Blender Bridge", st
assert Path(st["mcp_server"]).resolve() == (addon_dir / "mcp_server.py").resolve(), st
tk = st["toolkit"]
assert tk["status"] == "ok", tk
assert tk["importable"] is True, tk
assert tk["bundled"] is True, tk
assert tk["version"] == "0.1.0", tk
assert tk["conflict"] is False, tk
assert tk["duplicate_detected"] is False, tk
assert Path(tk["package_root"]).resolve() == addon_dir, tk
assert Path(tk["module_file"]).resolve() == (addon_dir / "aiball3d" / "__init__.py").resolve(), tk

tk_page = astra.dispatch("inspect", {{"kind": "toolkit", "offset": 0, "limit": 10}})
assert tk_page["sections"] == ["tools", "skills", "prompts"], tk_page
assert len(tk_page["items"]) == 10 and tk_page["next_offset"] == 10, tk_page
tk_mesh = astra.dispatch("inspect", {{"kind": "toolkit", "name": "mesh_audit"}})
assert tk_mesh["item"]["module"] == "aiball3d.mesh_audit", tk_mesh
tk_crop = astra.dispatch("inspect", {{"kind": "toolkit", "name": "image_crop"}})
assert tk_crop["item"]["module"] == "aiball3d.image_crop", tk_crop
tk_crop_skill = astra.dispatch("inspect", {{"kind": "toolkit", "name": "CROP"}})
assert tk_crop_skill["item"]["id"] == "image-cropping", tk_crop_skill

# 3. Ask/YOLO, Lock, and mutation authorization.
try:
    astra.dispatch("edit", {{"action": "create_cube"}})
    raise AssertionError("Expected Ask mode edit to fail")
except PermissionError:
    pass

bpy.ops.astra_bridge.set_mode(mode="yolo")
res_dev = astra.dispatch("develop", {{"action": "python", "code": "import aiball3d; result = aiball3d.__version__"}})
assert res_dev["ok"] and res_dev["result"] == "0.1.0", res_dev

bpy.ops.astra_bridge.lock()
try:
    astra.dispatch("edit", {{"action": "create_cube"}})
    raise AssertionError("Expected Lock to block edit")
except PermissionError:
    pass
bpy.ops.astra_bridge.set_mode(mode="ask")

# The wheel is headless. Stand in for GUI detection and binding while using real permissions and timers.
gui = SimpleNamespace(app=SimpleNamespace(background=False, version=bpy.app.version))
assert start_in_blender(bpy, 8766, "0.1.0", time.monotonic() + 10)["error"]["code"] == "unsupported_blender"
bootstrap = str(addon_dir / "recovery.py")
report = Path("startup.json")
argv = ["blender", "--python", bootstrap, "--", "8766", "0.1.0", str(time.monotonic() + 10), str(report)]
with (patch.object(astra.bridge, "start") as bind, patch.object(sys, "argv", argv),
      patch.dict(sys.modules, {{"bpy": gui}})):
    runpy.run_path(bootstrap, run_name="__main__")
    assert json.loads(report.read_text())["ok"]
    bind.assert_called_once_with(8766)
    st = astra.status()
    assert st["mode"] == "ask" and st["locked"] and not st["explicit_lock"], st
    astra.stop()

# 4. Port persistence across .blend load + userpref save, and ASTRA_OT_start uses configured port.
prefs = api.preferences()
prefs.port = 8771
assert astra.status()["port"] == 8771
bpy.ops.wm.save_as_mainfile(filepath={str(blend_file)!r})
bpy.ops.wm.open_mainfile(filepath={str(blend_file)!r})
assert api.preferences().port == 8771
with patch.object(astra.bridge, "start") as mock_start, patch.object(astra.bridge, "stop"):
    bpy.ops.astra_bridge.start()
    mock_start.assert_called_once_with(8771)
    astra.stop()
bpy.ops.astra_bridge.set_mode(mode="yolo")
bpy.ops.astra_bridge.lock()
bpy.ops.wm.save_userpref()

# 5. Reversible disable/enable cleanup.
addon_utils.disable("astra_blender_bridge", default_set=True)
assert "aiball3d" not in sys.modules
assert str(addon_dir) not in sys.path
addon_utils.enable("astra_blender_bridge", default_set=True)
import aiball3d as aiball3d_again
assert Path(aiball3d_again.__file__).resolve().is_relative_to(addon_dir / "aiball3d")
print("UNIFIED_INSTALL_OK")
"""
        proc = _run_isolated_blender(script, user_config=cfg_dir, user_scripts=scripts_dir, cwd=self.neutral_cwd)
        self.assertEqual(proc.returncode, 0, proc.stderr + "\n" + proc.stdout)
        self.assertIn("UNIFIED_INSTALL_OK", proc.stdout)

        # Verify saved port survives fresh Blender restart from saved userpref.
        restart_script = """
import time, bpy, addon_utils
from types import SimpleNamespace
from unittest.mock import patch
bpy.ops.wm.read_userpref()
addon_utils.enable("astra_blender_bridge", default_set=True)
import astra_blender_bridge as astra
from astra_blender_bridge.recovery import start_in_blender
st = astra.status()
assert st["port"] == 8771, st
assert st["toolkit"]["status"] == "ok", st
assert st["mode"] == "yolo" and st["development_enabled"] and not st["explicit_lock"], st

gui = SimpleNamespace(app=SimpleNamespace(background=False, version=bpy.app.version))
deadline = time.monotonic() + 10
scene_before = (bpy.data.filepath, tuple(bpy.data.objects.keys()))

def bind(port):
    assert port == 8771
    st = astra.status()
    assert st["mode"] == "yolo" and st["explicit_lock"] and st["locked"], st
    assert not st["development_enabled"], st

with patch.object(astra.bridge, "start", side_effect=bind) as mock_bind:
    assert start_in_blender(gui, 8766, "0.1.0", deadline)["error"]["code"] == "wrong_installation"
    assert start_in_blender(gui, 8771, "0.2.0", deadline)["error"]["code"] == "wrong_installation"
    assert start_in_blender(gui, 8771, "0.1.0", time.monotonic() - 1)["error"]["code"] == "startup_timeout"
    mock_bind.assert_not_called()
    assert start_in_blender(gui, 8771, "0.1.0", deadline)["ok"]
    mock_bind.assert_called_once_with(8771)
    astra.stop()
st = astra.status()
assert st["mode"] == "yolo" and st["explicit_lock"] and not st["development_enabled"], st
assert (bpy.data.filepath, tuple(bpy.data.objects.keys())) == scene_before
print("UNIFIED_RESTART_OK")
"""
        proc2 = _run_isolated_blender(restart_script, user_config=cfg_dir, user_scripts=scripts_dir, cwd=self.neutral_cwd)
        self.assertEqual(proc2.returncode, 0, proc2.stderr + "\n" + proc2.stdout)
        self.assertIn("UNIFIED_RESTART_OK", proc2.stdout)

    def test_hands_free_recovery_preserves_yolo_and_explicit_session_lock(self):
        cfg_dir = self.tmp_path / "cfg_hands_free"
        scripts_dir = self.tmp_path / "scripts_hands_free"
        cfg_dir.mkdir()
        scripts_dir.mkdir()
        script = f"""
import time, bpy, addon_utils
from types import SimpleNamespace
from unittest.mock import patch

bpy.ops.preferences.addon_install(filepath={str(self.addon_zip)!r}, overwrite=True)
addon_utils.enable("astra_blender_bridge", default_set=True)
import astra_blender_bridge as astra
from astra_blender_bridge.recovery import start_in_blender

gui = SimpleNamespace(app=SimpleNamespace(background=False, version=bpy.app.version))
prefs = astra.api.preferences()
assert not prefs.hands_free
prefs.hands_free = True
for mode in ("ask", "yolo"):
    prefs.mode = mode
    with patch.object(astra.bridge, "start") as bind:
        assert start_in_blender(gui, prefs.port, "0.1.0", time.monotonic() + 10)["ok"]
        bind.assert_called_once_with(prefs.port)
        status = astra.status()
        assert status["locked"] == (mode == "ask"), status
        assert status["development_enabled"] == (mode == "yolo"), status
        assert not status["explicit_lock"], status
        astra.stop()

bpy.ops.astra_bridge.lock()
with patch.object(astra.bridge, "start"):
    assert start_in_blender(gui, prefs.port, "0.1.0", time.monotonic() + 10)["ok"]
    status = astra.status()
    assert status["explicit_lock"] and status["locked"], status
    astra.stop()
print("HANDS_FREE_RECOVERY_OK")
"""
        proc = _run_isolated_blender(script, user_config=cfg_dir, user_scripts=scripts_dir, cwd=self.neutral_cwd)
        self.assertEqual(proc.returncode, 0, proc.stderr + "\n" + proc.stdout)
        self.assertIn("HANDS_FREE_RECOVERY_OK", proc.stdout)

    def test_conflicting_preimported_and_shadowed_toolkit_detection(self):
        cfg_dir = self.tmp_path / "cfg_conflict"
        scripts_dir = self.tmp_path / "scripts_conflict"
        fake_site = self.tmp_path / "fake_site"
        cfg_dir.mkdir()
        scripts_dir.mkdir()
        (fake_site / "aiball3d").mkdir(parents=True)
        (fake_site / "aiball3d" / "__init__.py").write_text('__version__ = "0.0.9-shadow"\n', encoding="utf-8")

        # Install the unified add-on cleanly first.
        install_only = f"""
import bpy
bpy.ops.preferences.addon_install(filepath={str(self.addon_zip)!r}, overwrite=True)
"""
        r_inst = _run_isolated_blender(install_only, user_config=cfg_dir, user_scripts=scripts_dir, cwd=self.neutral_cwd)
        self.assertEqual(r_inst.returncode, 0, r_inst.stderr)

        # Case A: unimported conflicting aiball3d on PYTHONPATH before enable -> bundled 0.1.0 wins and duplicate is reported.
        shadow_script = """
import bpy, addon_utils
addon_utils.enable("astra_blender_bridge", default_set=True)
import aiball3d, astra_blender_bridge as astra
tk = astra.status()["toolkit"]
assert aiball3d.__version__ == "0.1.0", (aiball3d.__version__, tk)
assert tk["bundled_version"] == "0.1.0", tk
assert tk["status"] == "shadowed_duplicate", tk
assert tk["duplicate_detected"] is True, tk
assert tk["conflicting_version_detected"] is True, tk
assert any(d.get("version") == "0.0.9-shadow" for d in tk["duplicates"]), tk
print("SHADOW_OK")
"""
        r_shadow = _run_isolated_blender(
            shadow_script,
            user_config=cfg_dir,
            user_scripts=scripts_dir,
            cwd=self.neutral_cwd,
            extra_env={"PYTHONPATH": str(fake_site)},
        )
        self.assertEqual(r_shadow.returncode, 0, r_shadow.stderr + "\n" + r_shadow.stdout)
        self.assertIn("SHADOW_OK", r_shadow.stdout)

        # Case B: conflicting aiball3d already imported BEFORE enabling add-on -> explicit conflict reported cleanly.
        preloaded_script = """
import bpy, aiball3d
assert aiball3d.__version__ == "0.0.9-shadow"
import addon_utils
addon_utils.enable("astra_blender_bridge", default_set=True)
import astra_blender_bridge as astra
st = astra.status()
tk = st["toolkit"]
assert tk["status"] == "conflict", tk
assert tk["conflict"] is True, tk
assert tk["conflicting_version_detected"] is True, tk
assert "0.0.9-shadow" in (tk["conflict_reason"] or ""), tk
# inspect(kind="toolkit") still works safely and marks conflict=True.
idx = astra.dispatch("inspect", {"kind": "toolkit", "name": "S6"})
assert idx["item"]["id"] == "astra-operations", idx
assert idx["conflict"] is True, idx
print("CONFLICT_OK")
"""
        r_pre = _run_isolated_blender(
            preloaded_script,
            user_config=cfg_dir,
            user_scripts=scripts_dir,
            cwd=self.neutral_cwd,
            extra_env={"PYTHONPATH": str(fake_site)},
        )
        self.assertEqual(r_pre.returncode, 0, r_pre.stderr + "\n" + r_pre.stdout)
        self.assertIn("CONFLICT_OK", r_pre.stdout)

    def test_bundled_image_crop_imbuf_png_jpeg_webp(self):
        cfg_dir = self.tmp_path / "cfg_crop"
        scripts_dir = self.tmp_path / "scripts_crop"
        cfg_dir.mkdir()
        scripts_dir.mkdir()

        script = """
import tempfile
from pathlib import Path
import bpy, addon_utils

bpy.ops.preferences.addon_install(filepath=__ADDON_ZIP__, overwrite=True)
addon_utils.enable("astra_blender_bridge", default_set=True)

from aiball3d import image_crop as ic

def pixel_at(img, x, y):
    o = x * 4
    r = img.rows[y]
    return (r[o], r[o + 1], r[o + 2], r[o + 3])

def encode_quad(w=80, h=60):
    hw, hh = w // 2, h // 2
    rows = []
    for y in range(h):
        row = bytearray()
        for x in range(w):
            if y < hh:
                px = b"\\xef\\x18\\x18\\xff" if x < hw else b"\\x18\\xef\\x18\\xff"
            else:
                px = b"\\x18\\x18\\xef\\xff" if x < hw else b"\\xef\\xef\\x18\\xff"
            row.extend(px)
        rows.append(bytes(row))
    return ic._encode_png_rgba(w, h, rows)

def encode_sheet(w=240, h=160):
    rows = [bytearray(b"\\xff\\xff\\xff\\xff" * w) for _ in range(h)]
    def fill(x0, y0, x1, y1, rgba):
        span = rgba * (x1 - x0)
        s, e = x0 * 4, x1 * 4
        for y in range(y0, y1):
            rows[y][s:e] = span
    fill(0, 79, w, 81, b"\\x14\\x14\\x14\\xff")
    fill(149, 0, 151, h, b"\\x14\\x14\\x14\\xff")
    fill(20, 15, 130, 65, b"\\xd2\\x28\\x28\\xff")
    fill(170, 15, 220, 65, b"\\x28\\xd2\\x28\\xff")
    fill(20, 95, 130, 145, b"\\x28\\x28\\xd2\\xff")
    fill(170, 95, 220, 145, b"\\xd2\\xd2\\x28\\xff")
    return ic._encode_png_rgba(w, h, [bytes(r) for r in rows])

def convert(src_png, dst_path, fmt):
    scene = bpy.context.scene
    scene.view_settings.view_transform = "Standard"
    scene.render.image_settings.file_format = fmt
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.quality = 98
    img = bpy.data.images.load(str(src_png), check_existing=False)
    try:
        img.save_render(filepath=str(dst_path), scene=scene)
    finally:
        bpy.data.images.remove(img)
    return dst_path

before_images = set(bpy.data.images.keys())
with tempfile.TemporaryDirectory(prefix="aiball-imbuf-test-") as td:
    td_path = Path(td)
    png_src = td_path / "quad.png"
    png_src.write_bytes(encode_quad(80, 60))
    jpg_src = convert(png_src, td_path / "quad.jpg", "JPEG")
    webp_src = convert(png_src, td_path / "quad.webp", "WEBP")

    out_dir = td_path / "crops"
    out_dir.mkdir()
    for fmt_label, path in (("PNG", png_src), ("JPEG", jpg_src), ("WEBP", webp_src)):
        info = ic.inspect_image(path)
        assert info["format"] == fmt_label and info["size"] == [80, 60], info
        assert info["decode_backend"] == "imbuf", info
        res = ic.crop_image(
            path,
            out_dir=out_dir,
            boxes={
                f"{fmt_label}_tl": [5, 5, 35, 25],
                f"{fmt_label}_tr": [45, 5, 75, 25],
                f"{fmt_label}_bl": [5, 35, 35, 55],
                f"{fmt_label}_br": [45, 35, 75, 55],
            },
            backend="imbuf",
        )
        assert res["source"]["backend"] == "imbuf", res
        tl = ic._decode_png_bytes(Path(res["crops"][0]["path"]).read_bytes())
        tr = ic._decode_png_bytes(Path(res["crops"][1]["path"]).read_bytes())
        bl = ic._decode_png_bytes(Path(res["crops"][2]["path"]).read_bytes())
        br = ic._decode_png_bytes(Path(res["crops"][3]["path"]).read_bytes())
        r0, g0, b0, _ = pixel_at(tl, 15, 10)
        r1, g1, b1, _ = pixel_at(tr, 15, 10)
        r2, g2, b2, _ = pixel_at(bl, 15, 10)
        r3, g3, b3, _ = pixel_at(br, 15, 10)
        assert r0 > 190 and g0 < 60 and b0 < 60, (fmt_label, r0, g0, b0)
        assert r1 < 60 and g1 > 190 and b1 < 60, (fmt_label, r1, g1, b1)
        assert r2 < 60 and g2 < 60 and b2 > 190, (fmt_label, r2, g2, b2)
        assert r3 > 190 and g3 > 190 and b3 < 60, (fmt_label, r3, g3, b3)

    sheet_png = td_path / "sheet.png"
    sheet_png.write_bytes(encode_sheet(240, 160))
    sheet_jpg = convert(sheet_png, td_path / "sheet.jpg", "JPEG")
    sheet_out = td_path / "sheet_out"
    sheet_out.mkdir()
    ov = ic.image_overview(sheet_jpg, out_dir=sheet_out, max_dim=160, backend="auto")
    assert ov["source"]["backend"] == "imbuf" and len(ov["panels"]) == 4, ov
    split_res = ic.split_sheet(sheet_jpg, out_dir=sheet_out, mode="auto", trim=True, backend="auto")
    assert split_res["source"]["backend"] == "imbuf" and len(split_res["panels"]) == 4, split_res

assert set(bpy.data.images.keys()) == before_images
print("IMBUF_IMAGE_CROP_OK")
""".replace("__ADDON_ZIP__", repr(str(self.addon_zip)))

        proc = _run_isolated_blender(script, user_config=cfg_dir, user_scripts=scripts_dir, cwd=self.neutral_cwd)
        self.assertEqual(proc.returncode, 0, proc.stderr + "\n" + proc.stdout)
        self.assertIn("IMBUF_IMAGE_CROP_OK", proc.stdout)


if __name__ == "__main__":
    result = unittest.main(verbosity=2, exit=False)
    raise SystemExit(0 if result.result.wasSuccessful() else 1)
