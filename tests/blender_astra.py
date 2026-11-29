# SPDX-License-Identifier: GPL-3.0-or-later
"""CI entrypoint for Astra Blender Bridge Ask/YOLO Blender 5.2 LTS / 5.3 tests."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
ASTRA_TESTS = ROOT / "bridge" / "astra_blender_bridge" / "tests"
if str(ASTRA_TESTS) not in sys.path:
    sys.path.insert(0, str(ASTRA_TESTS))

from blender_ask_yolo import AstraAskYoloTests  # noqa: E402


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(AstraAskYoloTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
