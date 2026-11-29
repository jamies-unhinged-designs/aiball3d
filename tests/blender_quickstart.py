# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender 5.2 LTS / 5.3 tests for examples/quickstart.py (checkout and packaged install)."""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import bpy
from examples import quickstart
import package_release


class BlenderQuickstartTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def test_quickstart_detects_gap_and_verifies_repair(self):
        result = quickstart.run_quickstart(cleanup=False, quiet=True)
        self.assertTrue(result["defect_detected"])
        self.assertAlmostEqual(result["initial_clearance_bu"], 0.08, places=5)
        self.assertTrue(result["repaired_verified"])
        self.assertAlmostEqual(result["final_clearance_bu"], 0.0, places=5)
        self.assertTrue(result["passed"])

        coll = bpy.data.collections.get(quickstart.COLLECTION)
        self.assertIsNotNone(coll)
        self.assertEqual(
            {obj.name for obj in coll.objects},
            {quickstart.PLINTH_NAME, quickstart.CRATE_NAME},
        )

    def test_quickstart_runs_from_installed_release_archive(self):
        import subprocess

        with tempfile.TemporaryDirectory(prefix="aiball-qs-pkg-") as tmp:
            tmp_path = Path(tmp)
            dist_dir = tmp_path / "dist"
            extract_dir = tmp_path / "extracted"
            site_dir = tmp_path / "site"
            neutral_cwd = tmp_path / "work"
            neutral_cwd.mkdir()

            artifacts = package_release.build_release(dist_dir, root=REPO_ROOT)
            with ZipFile(artifacts["addon_zip"], "r") as zf:
                zf.extractall(extract_dir)
            bundle_root = extract_dir / "astra_blender_bridge"

            install = subprocess.run(
                [sys.executable, "-S", "-B", str(bundle_root / "setup_aiball3d.py"), "--target", str(site_dir)],
                cwd=str(neutral_cwd),
                capture_output=True,
                text=True,
            )
            self.assertEqual(install.returncode, 0, install.stderr)

            copied_quickstart = neutral_cwd / "quickstart.py"
            copied_quickstart.write_text(
                (bundle_root / "examples" / "quickstart.py").read_text(encoding="utf-8"),
                encoding="utf-8",
            )

            env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
            env["PYTHONPATH"] = str(site_dir)
            # Run without -S so bpy in the active environment and site_dir on PYTHONPATH are used;
            # verify aiball3d resolves to the installed bundle, not the repo checkout.
            runner_code = (
                "import pathlib, runpy, aiball3d, aiball3d.in_session_capture; "
                f"assert pathlib.Path(aiball3d.__file__).resolve().is_relative_to(pathlib.Path({str(site_dir)!r}).resolve()), aiball3d.__file__; "
                f"runpy.run_path({str(copied_quickstart)!r}, run_name='__main__')"
            )
            run = subprocess.run(
                [sys.executable, "-B", "-c", runner_code],
                cwd=str(neutral_cwd),
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(run.returncode, 0, run.stderr or run.stdout)
            self.assertIn("FAIL: placement defect detected (sampled_gap, clearance=0.0800 BU)", run.stdout)
            self.assertIn("PASS: crate rests on plinth (within_tolerance, clearance=0.000000 BU)", run.stdout)


if __name__ == "__main__":
    unittest.main()
