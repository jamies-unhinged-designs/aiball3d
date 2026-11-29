# SPDX-License-Identifier: GPL-3.0-or-later
"""Disposable Blender 5.2 LTS / 5.3 camera contact-sheet and S8 camera-review tests."""
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy
from aiball3d._compat import is_supported_runtime
from aiball3d.anim_audit import anim_audit
from aiball3d.camera_contact_sheet import camera_contact_sheet
from aiball3d.isolated_capture import _decode_png
from aiball3d.shot_check import shot_check

OWNER = 'aiball3d.test_camera_review.v1'


def _make_slotted_curve(owner, data_path, index, keys, interpolation='BEZIER'):
    action = bpy.data.actions.new(f'Action_{owner.name}_{data_path}_{index}')
    action['aiball3d_animation_owner'] = OWNER
    slot = action.slots.new(id_type=owner.id_type, name=owner.name)
    strip = action.layers.new('Main').strips.new(type='KEYFRAME')
    bag = strip.channelbags.new(slot)
    fc = bag.fcurves.new(data_path=data_path, index=index)
    for frame, value in keys:
        kp = fc.keyframe_points.insert(frame, value)
        kp.interpolation = interpolation
        if interpolation == 'BEZIER':
            kp.handle_left_type = 'AUTO_CLAMPED'
            kp.handle_right_type = 'AUTO_CLAMPED'
    fc.update()
    ad = owner.animation_data_create()
    ad.action = action
    ad.action_slot = slot
    return action, slot, fc


def _build_synthetic_camera_scene():
    """Create a small general-purpose animated camera scene with 4 story beats."""
    scene = bpy.context.scene
    scene.frame_start = 1
    scene.frame_end = 60
    scene.render.fps = 24
    scene.render.fps_base = 1.0

    bpy.ops.mesh.primitive_cube_add(size=2.0, location=(0, 0, 0))
    subject = bpy.context.object
    subject.name = 'ReviewSubject'

    aim = bpy.data.objects.new('ReviewAim', None)
    aim['aiball3d_animation_owner'] = OWNER
    scene.collection.objects.link(aim)
    aim.location = (0, 0, 0)

    cam_data = bpy.data.cameras.new('ReviewCameraData')
    cam_data.lens = 35.0
    cam = bpy.data.objects.new('ReviewCamera', cam_data)
    cam['aiball3d_animation_owner'] = OWNER
    scene.collection.objects.link(cam)
    cam.location = (0, -14, 4)
    con = cam.constraints.new('TRACK_TO')
    con.target, con.track_axis, con.up_axis = aim, 'TRACK_NEGATIVE_Z', 'UP_Y'

    # Camera location Y: wide at F1 (-14), beat at F20 (-6), close-up at F40 (-3.5), hold to F60 (-3.5).
    action, slot, fc_y = _make_slotted_curve(
        cam, 'location', 1,
        [(1, -14.0), (20, -6.0), (40, -3.5), (60, -3.5)],
        interpolation='BEZIER',
    )
    # Camera location X sweeps horizontally during approach/reveal.
    bag = action.layers[0].strips[0].channelbags[0]
    fc_x = bag.fcurves.new(data_path='location', index=0)
    for f, v in [(1, -4.0), (20, 0.0), (40, 2.5), (60, 2.5)]:
        kp = fc_x.keyframe_points.insert(f, v)
        kp.interpolation = 'BEZIER'
        kp.handle_left_type = 'AUTO_CLAMPED'
        kp.handle_right_type = 'AUTO_CLAMPED'
    fc_x.update()

    # Foreign untouched object + animation + marker.
    foreign = bpy.data.objects.new('ForeignProp', None)
    scene.collection.objects.link(foreign)
    foreign.location = (10, 10, 0)
    scene.timeline_markers.new('ForeignMarker', frame=5)

    return dict(camera=cam, aim=aim, subject=subject, foreign=foreign,
                action=action, slot=slot, fc_y=fc_y, fc_x=fc_x)


class CameraContactSheetBlenderTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.scene = bpy.context.scene
        self.tmp = tempfile.TemporaryDirectory(prefix='aiball-ccs-')
        self.addCleanup(self.tmp.cleanup)
        self.owned_handlers = []

    def tearDown(self):
        for collection, fn in self.owned_handlers:
            if fn in collection:
                collection.remove(fn)

    def test_official_runtime(self):
        from importlib.metadata import version
        self.assertTrue(is_supported_runtime(bpy.app.version, sys.version_info),
                        (bpy.app.version, sys.version_info[:2]))
        self.assertEqual(version('bpy'), '.'.join(map(str, bpy.app.version)))

    def test_contact_sheet_aspect_labels_and_settings_preserved(self):
        assets = _build_synthetic_camera_scene()
        cam = assets['camera']
        # Configure distinctive render settings that must all be preserved.
        r = self.scene.render
        r.engine = 'CYCLES'
        r.resolution_x = 1280
        r.resolution_y = 720
        r.resolution_percentage = 50
        r.pixel_aspect_x = 1.2
        r.pixel_aspect_y = 1.0
        r.use_border = True
        r.use_sequencer = True
        r.filepath = '/tmp/original_render_target.exr'
        r.image_settings.file_format = 'OPEN_EXR'
        self.scene.camera = None
        self.scene.frame_set(9, subframe=0.25)

        before_settings = (
            r.engine, r.filepath, r.resolution_x, r.resolution_y,
            r.resolution_percentage, r.pixel_aspect_x, r.pixel_aspect_y,
            r.use_border, r.use_multiview, r.use_sequencer,
            r.image_settings.file_format, self.scene.camera,
            self.scene.frame_current, self.scene.frame_subframe,
        )

        raw = camera_contact_sheet(
            cam,
            [1, 20, 40, 60],
            out_dir=self.tmp.name,
            tile_width=160,
            columns=4,
            labels=['Wide', 'Mid', 'Close', 'Hold'],
            allow_evaluation=True,
        )
        self.assertLessEqual(len(raw.encode('utf-8')), 3072)
        report = json.loads(raw)
        self.assertTrue(report['ok'], report)
        self.assertTrue(report['summary']['observation_complete'])
        self.assertTrue(report['data']['saved'])
        self.assertEqual(report['data']['completed_frames'], 4)
        self.assertEqual(report['data']['grid'], [4, 1])

        # Verify display aspect ratio preserved: (1280*1.2)/720 = 2.1333 -> 160 / 2.1333 = 75.
        tw, th = report['data']['tile_dimensions']
        self.assertEqual(tw, 160)
        self.assertEqual(th, 75)

        out_path = Path(report['data']['output_path'])
        self.assertTrue(out_path.is_file())
        sw, sh = report['data']['sheet_dimensions']
        rows = _decode_png(out_path.read_bytes(), sw, sh)
        self.assertEqual(len(rows), sh)

        # Verify tile 0 (wide F1) and tile 2 (close-up F40) differ visually due to camera perspective.
        scale = max(1, min(3, tw // 120))
        header_h = 5 * scale + 6
        pad = 2
        y_mid = pad + header_h + th // 2
        t0_x = pad
        t2_x = pad + 2 * (tw + pad)
        t0_slice = rows[y_mid][t0_x * 4:(t0_x + tw) * 4]
        t2_slice = rows[y_mid][t2_x * 4:(t2_x + tw) * 4]
        self.assertNotEqual(t0_slice, t2_slice)

        # Verify render settings, scene.camera, and frame/subframe were restored cleanly.
        after_settings = (
            r.engine, r.filepath, r.resolution_x, r.resolution_y,
            r.resolution_percentage, r.pixel_aspect_x, r.pixel_aspect_y,
            r.use_border, r.use_multiview, r.use_sequencer,
            r.image_settings.file_format, self.scene.camera,
            self.scene.frame_current, self.scene.frame_subframe,
        )
        self.assertEqual(after_settings, before_settings)
        self.assertTrue(report['data']['sampling']['settings_restored'])
        self.assertTrue(report['data']['sampling']['restoration_succeeded'])

    def test_authorization_invalid_inputs_and_edit_mode(self):
        assets = _build_synthetic_camera_scene()
        cam = assets['camera']
        r_denied = json.loads(camera_contact_sheet(cam, [1, 20], out_dir=self.tmp.name, allow_evaluation=False))
        self.assertEqual(r_denied['error']['type'], 'evaluation_not_authorized')

        r_oob = json.loads(camera_contact_sheet(cam, [1, 999], out_dir=self.tmp.name, allow_evaluation=True))
        self.assertEqual(r_oob['error']['type'], 'frame_out_of_range')

        r_cam = json.loads(camera_contact_sheet(assets['subject'], [1, 2], out_dir=self.tmp.name, allow_evaluation=True))
        self.assertEqual(r_cam['error']['type'], 'invalid_camera')

        bpy.context.view_layer.objects.active = assets['subject']
        bpy.ops.object.mode_set(mode='EDIT')
        r_edit = json.loads(camera_contact_sheet(cam, [1, 2], out_dir=self.tmp.name, allow_evaluation=True))
        self.assertEqual(r_edit['error']['type'], 'edit_mode')
        bpy.ops.object.mode_set(mode='OBJECT')

    def test_failure_restores_settings_and_frame_and_handlers_reported(self):
        assets = _build_synthetic_camera_scene()
        cam = assets['camera']
        self.scene.render.engine = 'CYCLES'
        self.scene.frame_set(12, subframe=0.5)
        calls = []

        def on_frame(scene):
            calls.append(scene.frame_current)

        bpy.app.handlers.frame_change_pre.append(on_frame)
        self.owned_handlers.append((bpy.app.handlers.frame_change_pre, on_frame))

        with patch('aiball3d.camera_contact_sheet._render', side_effect=RuntimeError('boom')):
            raw = camera_contact_sheet(
                cam, [1, 20], out_dir=self.tmp.name, filename='fail.png', allow_evaluation=True
            )
        report = json.loads(raw)
        self.assertFalse(report['ok'])
        self.assertEqual(report['error']['type'], 'evaluation_error')
        self.assertFalse(report['data']['saved'])
        self.assertFalse((Path(self.tmp.name) / 'fail.png').exists())
        self.assertTrue(report['data']['sampling']['settings_restored'])
        self.assertTrue(report['data']['sampling']['restoration_succeeded'])
        self.assertEqual(self.scene.render.engine, 'CYCLES')
        self.assertEqual((self.scene.frame_current, self.scene.frame_subframe), (12, 0.5))
        self.assertEqual(report['data']['sampling']['handlers']['frame_change_pre'], 1)
        self.assertEqual(calls, [1, 12])

    def test_budget_zero_returns_partial_without_saving(self):
        assets = _build_synthetic_camera_scene()
        raw = camera_contact_sheet(
            assets['camera'], [1, 20, 40, 60], out_dir=self.tmp.name,
            filename='zero_budget.png', budget_s=0.0, allow_evaluation=True,
        )
        report = json.loads(raw)
        self.assertFalse(report['summary']['observation_complete'])
        self.assertIn('budget', report['truncated']['reasons'])
        self.assertFalse(report['data']['saved'])
        self.assertEqual(report['data']['completed_frames'], 0)
        self.assertTrue(report['data']['sampling']['restoration_succeeded'])

    def test_s8_camera_review_workflow_end_to_end(self):
        assets = _build_synthetic_camera_scene()
        cam, subject = assets['camera'], assets['subject']
        subj_probe = [dict(object=subject, bone=None, point='origin', local=None)]
        phases = [
            dict(name='Approach', start=1, end=20),
            dict(name='CloseIn', start=20, end=40),
            dict(name='Hold', start=40, end=60),
        ]
        beats = [dict(frame=20, name='MidBeat'), dict(frame=40, name='CloseBeat')]
        frames = [1, 10, 19, 20, 21, 30, 39, 40, 41, 50, 60]

        # 1. Static audit before any evaluation or edits.
        audit = json.loads(anim_audit([cam, assets['aim']]))
        self.assertTrue(audit['ok'])
        self.assertTrue(audit['summary']['observation_complete'])

        # 2. Contact sheet of story beats.
        sheet = json.loads(camera_contact_sheet(
            cam, [1, 20, 40, 60], out_dir=self.tmp.name,
            tile_width=160, labels=['Wide', 'Mid', 'Close', 'Hold'],
            allow_evaluation=True,
        ))
        self.assertTrue(sheet['ok'] and sheet['data']['saved'])

        # 3. Phase-aware pacing and subject framing before retiming.
        before_pace = json.loads(shot_check(
            cam, subj_probe, frames=frames, phases=phases, beats=beats, allow_evaluation=True
        ))
        self.assertTrue(before_pace['summary']['observation_complete'], before_pace)
        p_approach_0 = next(x for x in before_pace['data']['items']
                            if x['code'] == 'PHASE_PACING' and x['subject']['phase'] == 'Approach')
        p_close_0 = next(x for x in before_pace['data']['items']
                         if x['code'] == 'PHASE_PACING' and x['subject']['phase'] == 'CloseIn')
        self.assertGreater(p_approach_0['observed']['avg_speed'], 0.0)
        self.assertGreater(p_close_0['observed']['avg_speed'], 0.0)

        # 4. Authorized Bezier retiming of owned fc_y / fc_x curves: shift MidBeat from F20 -> F14.
        self.assertEqual(assets['action'].get('aiball3d_animation_owner'), OWNER)
        self.assertEqual(len(assets['action'].slots), 1)
        for fc in (assets['fc_y'], assets['fc_x']):
            fc.keyframe_points[1].co.x = 14.0
            fc.update()

        # 5. Recheck frames immediately before and after the revised beat (13, 14, 15).
        recheck = json.loads(shot_check(
            cam, subj_probe,
            frames=[1, 8, 13, 14, 15, 27, 39, 40, 41, 50, 60],
            phases=[dict(name='Approach', start=1, end=14),
                    dict(name='CloseIn', start=14, end=40),
                    dict(name='Hold', start=40, end=60)],
            beats=[dict(frame=14, name='MidBeat'), dict(frame=40, name='CloseBeat')],
            allow_evaluation=True,
        ))
        self.assertTrue(recheck['summary']['observation_complete'], recheck)
        p_approach_1 = next(x for x in recheck['data']['items']
                            if x['code'] == 'PHASE_PACING' and x['subject']['phase'] == 'Approach')
        # Shorter approach (1..14 instead of 1..20) increases average approach speed.
        self.assertGreater(p_approach_1['observed']['avg_speed'], p_approach_0['observed']['avg_speed'])

        # 6. Authorized playback prep: set scene.camera and owned beat markers, preserving ForeignMarker.
        self.scene.camera = cam
        self.scene.frame_set(1)
        for label, f in [('S8_MidBeat', 14), ('S8_CloseBeat', 40)]:
            self.scene.timeline_markers.new(label, frame=f)
        marker_names = {m.name: m.frame for m in self.scene.timeline_markers}
        self.assertEqual(marker_names['ForeignMarker'], 5)
        self.assertEqual(marker_names['S8_MidBeat'], 14)
        self.assertEqual(self.scene.camera, cam)


if __name__ == '__main__':
    unittest.main()
