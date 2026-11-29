# SPDX-License-Identifier: GPL-3.0-or-later
"""Disposable bpy 5.2 LTS / 5.3 rendering tests; run in a separate cloud process."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy
from aiball3d.in_session_capture import capture_scene_views
from aiball3d.ortho_projection import OrthoProjection
from aiball3d.perspective_projection import PerspectiveProjection
from tests.blender_view_capture_spike import image_alpha, source_state

class CaptureTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.mesh.primitive_cube_add()
        self.cube = bpy.context.object
        bpy.context.scene.render.engine = 'CYCLES'
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # Render Result is an accepted persistent Blender ID.
        capture_scene_views([self.cube], out_dir=self.tmp.name, views=('front',), size=64)
        Path(self.tmp.name, 'front.png').unlink()

    def test_cube_views_state_and_calibration(self):
        before = source_state()
        raw = capture_scene_views([self.cube], out_dir=self.tmp.name, size=64)
        self.assertLessEqual(len(raw.encode()), 1536)
        result = json.loads(raw)['views']
        self.assertEqual(before, source_state())
        for view, entry in result.items():
            p = OrthoProjection(**entry['calibration'])
            _, _, alpha = image_alpha(entry['path'])
            xs = [i % 64 for i, a in enumerate(alpha) if a > .5]
            ys = [63-i//64 for i, a in enumerate(alpha) if a > .5]
            for point in ((-1,-1,-1), (1,1,1)):
                x,y = p.world_to_pixel(point)
                self.assertLess(min(abs(x-min(xs)), abs(x-(max(xs)+1))), 1.0, view)
                self.assertLess(min(abs(y-min(ys)), abs(y-(max(ys)+1))), 1.0, view)

    def test_modifier_changes_silhouette(self):
        base = json.loads(capture_scene_views([self.cube], out_dir=self.tmp.name, views=('top',), size=64))
        _, _, alpha = image_alpha(base['views']['top']['path'])
        Path(self.tmp.name, 'top.png').unlink()
        mod = self.cube.modifiers.new('subdivision', 'SUBSURF')
        mod.levels = mod.render_levels = 2
        changed = json.loads(capture_scene_views([self.cube], out_dir=self.tmp.name, views=('top',), size=64))
        _, _, other = image_alpha(changed['views']['top']['path'])
        self.assertGreater(sum((a > .5) != (b > .5) for a,b in zip(alpha,other)), 100)

    def test_unique_run_suffix_preserves_previous_views(self):
        options = {"out_dir": self.tmp.name, "views": ("front", "side"), "size": 32}
        capture_scene_views([self.cube], **options)
        original = Path(self.tmp.name, "front.png").read_bytes()
        with self.assertRaisesRegex(FileExistsError, "capture output already exists"):
            capture_scene_views([self.cube], **options)

        suffixes = set()
        for _ in range(2):
            views = json.loads(capture_scene_views([self.cube], **options, unique_run_suffix=True))["views"]
            front = Path(views["front"]["path"])
            side = Path(views["side"]["path"])
            self.assertRegex(front.name, r"^front-[0-9a-f]{32}\.png$")
            suffix = front.name.removeprefix("front-")
            self.assertEqual(side.name, f"side-{suffix}")
            self.assertEqual(front.parent, Path(self.tmp.name).resolve())
            self.assertEqual(side.parent, front.parent)
            self.assertTrue(front.is_file() and side.is_file())
            suffixes.add(suffix)
        self.assertEqual(len(suffixes), 2)
        self.assertEqual(Path(self.tmp.name, "front.png").read_bytes(), original)

    def test_failure_cleanup(self):
        before = source_state()
        with patch('aiball3d.in_session_capture._render', side_effect=RuntimeError('injected')):
            with self.assertRaisesRegex(RuntimeError, 'injected'):
                capture_scene_views([self.cube], out_dir=self.tmp.name, size=64)
        self.assertEqual(before, source_state())

    def test_edit_mode_restored_on_failure(self):
        bpy.ops.object.mode_set(mode='EDIT')
        with patch('aiball3d.in_session_capture._render', side_effect=RuntimeError('injected')):
            with self.assertRaises(RuntimeError):
                capture_scene_views([self.cube], out_dir=self.tmp.name, views=('top',), size=64)
        self.assertEqual(bpy.context.mode, 'EDIT_MESH')
        self.assertIs(bpy.context.view_layer.objects.active, self.cube)
        bpy.ops.object.mode_set(mode='OBJECT')

    def test_perspective(self):
        result = json.loads(capture_scene_views([self.cube], out_dir=self.tmp.name, views=('top',), size=64, perspective=True))
        p = PerspectiveProjection(**result['views']['top']['calibration'])
        x,y = p.world_to_pixel((1,1,1))
        _, _, alpha = image_alpha(result['views']['top']['path'])
        xs = [i % 64 for i,a in enumerate(alpha) if a > .5]
        ys = [63-i//64 for i,a in enumerate(alpha) if a > .5]
        self.assertLess(abs(x-(max(xs)+1)), 1.0)
        self.assertLess(abs(y-min(ys)), 1.0)

if __name__ == '__main__': unittest.main()
