# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure-Python regression tests for AIBALL 3D unified public add-on packaging."""

import importlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import package_release
import setup_aiball3d

MARKDOWN_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)#]+)(?:#[^)]+)?\)")

ADDON_ROOT = "astra_blender_bridge"

REQUIRED_ADDON_FILES = (
    f"{ADDON_ROOT}/__init__.py",
    f"{ADDON_ROOT}/api.py",
    f"{ADDON_ROOT}/transport.py",
    f"{ADDON_ROOT}/mcp_server.py",
    f"{ADDON_ROOT}/recovery.py",
    f"{ADDON_ROOT}/setup_codex.py",
    f"{ADDON_ROOT}/setup_windows.bat",
    f"{ADDON_ROOT}/CHANGELOG.md",
    f"{ADDON_ROOT}/LICENSE",
    f"{ADDON_ROOT}/README.md",
    f"{ADDON_ROOT}/setup_aiball3d.py",
    f"{ADDON_ROOT}/docs/TOOLS_REFERENCE.md",
    f"{ADDON_ROOT}/docs/HANDS_FREE_SETUP.md",
    f"{ADDON_ROOT}/examples/quickstart.py",
    f"{ADDON_ROOT}/aiball3d/__init__.py",
    f"{ADDON_ROOT}/aiball3d/_compat.py",
    f"{ADDON_ROOT}/aiball3d/capability_index.py",
    f"{ADDON_ROOT}/aiball3d/image_crop.py",
    f"{ADDON_ROOT}/aiball3d/scene_digest.py",
    f"{ADDON_ROOT}/aiball3d/mesh_audit.py",
    f"{ADDON_ROOT}/aiball3d/blender_spatial.py",
    f"{ADDON_ROOT}/aiball3d/spatial/engine.py",
    f"{ADDON_ROOT}/aiball3d/reference_measurement.py",
    f"{ADDON_ROOT}/aiball3d/reference_assertions.py",
    f"{ADDON_ROOT}/prompts/README.md",
    f"{ADDON_ROOT}/prompts/vocabulary.md",
    f"{ADDON_ROOT}/prompts/from_claude/build_brief.md",
    f"{ADDON_ROOT}/prompts/from_claude/categories/03_furniture_props.md",
    f"{ADDON_ROOT}/prompts/reference_and_build/build_rules.md",
    f"{ADDON_ROOT}/skills/assembly-fit/SKILL.md",
    f"{ADDON_ROOT}/skills/astra-operations/SKILL.md",
    f"{ADDON_ROOT}/skills/blender-5x-api/SKILL.md",
    f"{ADDON_ROOT}/skills/blender-animation-workflow/SKILL.md",
    f"{ADDON_ROOT}/skills/blender-character-rigging/SKILL.md",
    f"{ADDON_ROOT}/skills/blender-mesh-qa/SKILL.md",
    f"{ADDON_ROOT}/skills/blender-orthographic-reconstruction/SKILL.md",
    f"{ADDON_ROOT}/skills/blender-script-build/SKILL.md",
    f"{ADDON_ROOT}/skills/image-cropping/SKILL.md",
    f"{ADDON_ROOT}/skills/reference-measurement/SKILL.md",
)


class PublicPackagingTests(unittest.TestCase):
    def test_public_package_layout_and_imports(self):
        self.assertFalse((REPO_ROOT / "addon").exists())
        self.assertFalse((REPO_ROOT / "tools" / "reference_measurement.py").exists())
        self.assertFalse((REPO_ROOT / "tools" / "reference_assertions.py").exists())
        self.assertTrue((REPO_ROOT / "LICENSE").is_file())
        self.assertTrue((REPO_ROOT / "CHANGELOG.md").is_file())

        pkg = importlib.import_module("aiball3d")
        self.assertEqual(pkg.__version__, "0.1.0")

        for mod_name in (
            "aiball3d._compat",
            "aiball3d.anim_audit",
            "aiball3d.api_probe",
            "aiball3d.blender_spatial",
            "aiball3d.camera_contact_sheet",
            "aiball3d.capability_index",
            "aiball3d.image_crop",
            "aiball3d.isolated_capture",
            "aiball3d.lines_core",
            "aiball3d.lines_scan",
            "aiball3d.mesh_audit",
            "aiball3d.motion_check",
            "aiball3d.node_modifier_dump",
            "aiball3d.reference_assertions",
            "aiball3d.reference_measurement",
            "aiball3d.run_guard",
            "aiball3d.scene_digest",
            "aiball3d.shot_check",
            "aiball3d.spatial",
        ):
            mod = importlib.import_module(mod_name)
            self.assertTrue(mod.__name__.startswith("aiball3d"))

        try:
            mod = importlib.import_module("aiball3d.in_session_capture")
            self.assertEqual(mod.__name__, "aiball3d.in_session_capture")
        except ModuleNotFoundError as exc:
            self.assertEqual(exc.name, "bpy")

        from aiball3d.scene_digest import scene_digest
        self.assertTrue(callable(scene_digest))

    def test_reference_measurement_module_invocation(self):
        sample = {
            "schema": "aiball3d.reference_observations",
            "version": 1,
            "object_class": "prop",
            "reference": {"id": "pkg-test", "layout": "profile"},
            "views": [
                {
                    "id": "profile",
                    "kind": "PROFILE",
                    "projection": "orthographic",
                    "location": "top-left",
                    "orientation": "+X right, +Z up",
                    "length_source": 100.0,
                    "evidence": ["test span"],
                }
            ],
            "owner_length_m": {"value": 2.0, "evidence": ["test"]},
            "tolerance": {"absolute_normalized": 5.0, "relative": 0.02},
            "observations": [
                {
                    "id": "len",
                    "target": "overall.length",
                    "value": 100.0,
                    "unit": "source",
                    "view": "profile",
                    "status": "observed",
                    "confidence": 1.0,
                    "evidence": ["test"],
                }
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            obs_path = Path(tmp) / "obs.json"
            spec_path = Path(tmp) / "spec.json"
            obs_path.write_text(json.dumps(sample), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-S", "-B", "-m", "aiball3d.reference_measurement", str(obs_path), str(spec_path)],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            spec = json.loads(spec_path.read_text(encoding="utf-8"))
            self.assertEqual(spec["schema"], "aiball3d.reference_spec")
            self.assertEqual(spec["measurements"]["overall.length"]["value"], 1000.0)

    def test_unified_addon_archive_is_reproducible_and_complete(self):
        with tempfile.TemporaryDirectory() as dir_a, tempfile.TemporaryDirectory() as dir_b:
            out_a = package_release.build_release(Path(dir_a), root=REPO_ROOT)
            out_b = package_release.build_release(Path(dir_b), root=REPO_ROOT)

            self.assertEqual(out_a["addon_zip"].name, "aiball3d-0.1.0.zip")
            self.assertEqual(out_a["addon_zip"], out_a["release_zip"])

            zip_a = out_a["addon_zip"].read_bytes()
            zip_b = out_b["addon_zip"].read_bytes()
            self.assertEqual(zip_a, zip_b)

            with ZipFile(out_a["addon_zip"], "r") as zf:
                self.assertIsNone(zf.testzip())
                names = set(zf.namelist())
                for req in REQUIRED_ADDON_FILES:
                    self.assertIn(req, names)

                # Every skill, prompt, aiball3d module, and example in repo must be packaged.
                for p in (REPO_ROOT / "skills").glob("*/SKILL.md"):
                    self.assertIn(f"{ADDON_ROOT}/{p.relative_to(REPO_ROOT).as_posix()}", names)
                for p in (REPO_ROOT / "prompts").rglob("*.md"):
                    self.assertIn(f"{ADDON_ROOT}/{p.relative_to(REPO_ROOT).as_posix()}", names)
                for p in (REPO_ROOT / "aiball3d").rglob("*.py"):
                    if "__pycache__" not in p.parts:
                        self.assertIn(f"{ADDON_ROOT}/{p.relative_to(REPO_ROOT).as_posix()}", names)
                for p in (REPO_ROOT / "examples").glob("*.py"):
                    self.assertIn(f"{ADDON_ROOT}/{p.relative_to(REPO_ROOT).as_posix()}", names)

                for name in names:
                    self.assertTrue(name.startswith(f"{ADDON_ROOT}/"), name)
                    for marker in package_release.FORBIDDEN_ARCHIVE_MARKERS:
                        self.assertNotIn(marker, name)
                    self.assertFalse(name.startswith(f"{ADDON_ROOT}/tests/"), name)

                license_text = zf.read(f"{ADDON_ROOT}/LICENSE").decode("utf-8")
                self.assertIn("GNU GENERAL PUBLIC LICENSE", license_text)

    def test_isolated_extracted_bundle_links_setup_scripts_and_privacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dist_dir = tmp_path / "dist"
            extract_dir = tmp_path / "extracted"
            install_target = tmp_path / "site"
            neutral_cwd = tmp_path / "neutral"
            neutral_cwd.mkdir()

            artifacts = package_release.build_release(dist_dir, root=REPO_ROOT)
            with ZipFile(artifacts["addon_zip"], "r") as zf:
                zf.extractall(extract_dir)

            bundle_root = extract_dir / ADDON_ROOT
            self.assertTrue(bundle_root.is_dir())
            self.assertFalse((bundle_root / "AI").exists())
            self.assertFalse((bundle_root / "AGENTS.md").exists())
            self.assertFalse((bundle_root / "tests").exists())

            # Check every relative markdown link in README, docs, skills, and prompts inside the extracted add-on.
            doc_files = [
                bundle_root / "README.md",
                bundle_root / "CHANGELOG.md",
                bundle_root / "docs" / "TOOLS_REFERENCE.md",
                bundle_root / "docs" / "HANDS_FREE_SETUP.md",
            ]
            doc_files.extend(sorted((bundle_root / "skills").glob("*/SKILL.md")))
            doc_files.extend(sorted((bundle_root / "prompts").rglob("*.md")))

            for md_file in doc_files:
                text = md_file.read_text(encoding="utf-8")
                for match in MARKDOWN_LINK_RE.finditer(text):
                    target = match.group(1).strip()
                    if target.startswith(("http://", "https://", "mailto:")):
                        continue
                    resolved = (md_file.parent / target).resolve()
                    self.assertTrue(
                        resolved.exists(),
                        f"Broken markdown link {target!r} in {md_file.relative_to(bundle_root)}",
                    )
                    self.assertTrue(
                        resolved.is_relative_to(bundle_root.resolve()),
                        f"Link escapes bundle: {target!r} in {md_file.relative_to(bundle_root)}",
                    )

                for forbidden in (
                    "addon.aiball3d",
                    "addon/aiball3d",
                    "tools.reference_",
                    "tools/reference_",
                    "AGENTS.md",
                    "BlenderAIToolkit_",
                    "AI/",
                    "ASTRA: YOLO",
                ):
                    self.assertNotIn(forbidden, text, f"Forbidden token {forbidden!r} in {md_file}")

                self.assertNotRegex(text, r"(?i)\b[a-z]:[\\/]+users[\\/]+\S|/(?:home|Users)/[\w.-]+\b")

            # Verify bundled setup_codex.py works purely from the extracted add-on folder (no repo checkout).
            codex_cfg = tmp_path / "codex_config.toml"
            claude_cfg = tmp_path / "claude.json"

            generic_proc = subprocess.run(
                [sys.executable, "-S", "-B", str(bundle_root / "setup_codex.py"), "--client", "generic", "--port", "8770"],
                cwd=str(neutral_cwd),
                capture_output=True,
                text=True,
            )
            self.assertEqual(generic_proc.returncode, 0, generic_proc.stderr)
            self.assertIn(str((bundle_root / "mcp_server.py").resolve()), generic_proc.stdout)
            self.assertIn("8770", generic_proc.stdout)

            for client, cfg_path in (("codex", codex_cfg), ("claude-code", claude_cfg)):
                add_proc = subprocess.run(
                    [sys.executable, "-S", "-B", str(bundle_root / "setup_codex.py"), "--client", client, "--config", str(cfg_path)],
                    cwd=str(neutral_cwd),
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(add_proc.returncode, 0, add_proc.stderr)
                self.assertTrue(cfg_path.is_file())

                rem_proc = subprocess.run(
                    [sys.executable, "-S", "-B", str(bundle_root / "setup_codex.py"), "--client", client, "--config", str(cfg_path), "--remove"],
                    cwd=str(neutral_cwd),
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(rem_proc.returncode, 0, rem_proc.stderr)

            # Verify setup_aiball3d.py standalone install from the extracted add-on without touching repo checkout.
            install_proc = subprocess.run(
                [sys.executable, "-S", "-B", str(bundle_root / "setup_aiball3d.py"), "--target", str(install_target)],
                cwd=str(neutral_cwd),
                capture_output=True,
                text=True,
            )
            self.assertEqual(install_proc.returncode, 0, install_proc.stderr)
            self.assertTrue((install_target / "aiball3d" / "__init__.py").is_file())

            env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
            env["PYTHONPATH"] = str(install_target)
            probe_code = (
                "import aiball3d; "
                "from aiball3d.scene_digest import scene_digest; "
                "from aiball3d.mesh_audit import mesh_audit; "
                "from aiball3d.blender_spatial import spatial_map; "
                "from aiball3d.reference_assertions import assert_reference; "
                "from aiball3d.reference_measurement import build_spec; "
                "from aiball3d.capability_index import query_capability_index; "
                "assert aiball3d.__version__ == '0.1.0'; "
                "assert query_capability_index(name='mesh_audit')['item']['id'] == 'mesh_audit'; "
                "print(aiball3d.__file__)"
            )
            import_proc = subprocess.run(
                [sys.executable, "-S", "-B", "-c", probe_code],
                cwd=str(neutral_cwd),
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(import_proc.returncode, 0, import_proc.stderr)
            imported_path = Path(import_proc.stdout.strip()).resolve()
            self.assertTrue(imported_path.is_relative_to(install_target.resolve()))

            uninstall_proc = subprocess.run(
                [sys.executable, "-S", "-B", str(bundle_root / "setup_aiball3d.py"), "--uninstall", "--target", str(install_target)],
                cwd=str(neutral_cwd),
                capture_output=True,
                text=True,
            )
            self.assertEqual(uninstall_proc.returncode, 0, uninstall_proc.stderr)
            self.assertFalse((install_target / "aiball3d").exists())

            setup_aiball3d.uninstall_package(target_dir=install_target)


if __name__ == "__main__":
    unittest.main()
