# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for the centralized Blender and Python compatibility contract."""
import sys
import unittest

from aiball3d import _compat


class CompatTests(unittest.TestCase):
    def test_supported_constants(self):
        self.assertEqual(_compat.SUPPORTED, frozenset({(5, 2), (5, 3)}))
        self.assertEqual(_compat.SUPPORTED_PYTHON, (3, 13))
        self.assertIn('5.2', _compat.SUPPORTED_LABEL)
        self.assertIn('5.3', _compat.SUPPORTED_LABEL)

    def test_version_pair_validation(self):
        self.assertEqual(_compat.version_pair((5, 2)), (5, 2))
        self.assertEqual(_compat.version_pair((5, 2, 4)), (5, 2))
        self.assertEqual(_compat.version_pair((5, 3, 0)), (5, 3))
        self.assertEqual(_compat.version_pair(sys.version_info),
                         (sys.version_info.major, sys.version_info.minor))
        self.assertEqual(_compat.version_pair([5, 3, 0], allow_list=True), (5, 3))

        for bad in (None, '5.2', (5,), [5, 2], (True, 2), (5, False), (-5, 2), (5, -2), (5.0, 2)):
            with self.subTest(bad=bad):
                self.assertIsNone(_compat.version_pair(bad))
        self.assertIsNone(_compat.version_pair(['5', 2], allow_list=True))
        self.assertIsNone(_compat.version_pair([True, 2], allow_list=True))

    def test_is_supported_blender(self):
        for ver in ((5, 2), (5, 2, 0), (5, 2, 4), (5, 3), (5, 3, 0)):
            with self.subTest(supported=ver):
                self.assertTrue(_compat.is_supported_blender(ver))
                self.assertTrue(_compat.is_supported_blender(list(ver), allow_list=True))
                self.assertFalse(_compat.is_supported_blender(list(ver)))

        for ver in ((5, 1), (5, 1, 0), (5, 4), (5, 4, 0), (4, 3, 2), (6, 0, 0), (5,), '5.3', None):
            with self.subTest(unsupported=ver):
                self.assertFalse(_compat.is_supported_blender(ver))
                self.assertFalse(_compat.is_supported_blender(ver, allow_list=True))

    def test_is_supported_python_and_runtime(self):
        self.assertTrue(_compat.is_supported_python((3, 13)))
        self.assertTrue(_compat.is_supported_python((3, 13, 18)))
        self.assertTrue(_compat.is_supported_python(sys.version_info))
        self.assertTrue(_compat.is_supported_python([3, 13, 18], allow_list=True))
        for bad_py in ((3, 12), (3, 14), (3, 14, 0), (True, 13), [3, 13]):
            with self.subTest(bad_py=bad_py):
                self.assertFalse(_compat.is_supported_python(bad_py))

        self.assertTrue(_compat.is_supported_runtime((5, 2, 4), (3, 13, 1)))
        self.assertTrue(_compat.is_supported_runtime((5, 3, 0), sys.version_info))
        self.assertTrue(_compat.is_supported_runtime([5, 3, 0], [3, 13, 18], allow_list=True))
        self.assertFalse(_compat.is_supported_runtime((5, 4, 0), (3, 13, 1)))
        self.assertFalse(_compat.is_supported_runtime((5, 3, 0), (3, 14, 0)))
        self.assertFalse(_compat.is_supported_runtime([5, 3, 0], [3, 13, 18]))


if __name__ == '__main__':
    unittest.main()
