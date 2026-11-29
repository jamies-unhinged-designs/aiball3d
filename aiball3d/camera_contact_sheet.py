# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded, opt-in camera beat contact-sheet capture for Blender 5.2 LTS / 5.3."""
import math
import os
from pathlib import Path
import struct
import tempfile
import threading
import time
import zlib

from . import _animation_sampling as sampling
from ._compat import is_supported_blender
from .isolated_capture import _decode_png
from .motion_check import _envelope, _finish

HANDLERS = sampling.HANDLERS + (
    'render_init', 'render_pre', 'render_post',
    'render_write', 'render_complete', 'render_cancel',
)

# Compact 3x5 bitmap font (MSB left) for ASCII labels without external font files.
_FONT_3X5 = {
    ' ': ('000', '000', '000', '000', '000'),
    '0': ('111', '101', '101', '101', '111'),
    '1': ('010', '110', '010', '010', '111'),
    '2': ('111', '001', '111', '100', '111'),
    '3': ('111', '001', '111', '001', '111'),
    '4': ('101', '101', '111', '001', '001'),
    '5': ('111', '100', '111', '001', '111'),
    '6': ('111', '100', '111', '101', '111'),
    '7': ('111', '001', '001', '010', '010'),
    '8': ('111', '101', '111', '101', '111'),
    '9': ('111', '101', '111', '001', '111'),
    'A': ('010', '101', '111', '101', '101'),
    'B': ('110', '101', '110', '101', '110'),
    'C': ('111', '100', '100', '100', '111'),
    'D': ('110', '101', '101', '101', '110'),
    'E': ('111', '100', '110', '100', '111'),
    'F': ('111', '100', '110', '100', '100'),
    'G': ('111', '100', '101', '101', '111'),
    'H': ('101', '101', '111', '101', '101'),
    'I': ('111', '010', '010', '010', '111'),
    'J': ('001', '001', '001', '101', '111'),
    'K': ('101', '101', '110', '101', '101'),
    'L': ('100', '100', '100', '100', '111'),
    'M': ('101', '111', '111', '101', '101'),
    'N': ('101', '111', '111', '111', '101'),
    'O': ('111', '101', '101', '101', '111'),
    'P': ('110', '101', '110', '100', '100'),
    'Q': ('111', '101', '101', '111', '001'),
    'R': ('110', '101', '110', '101', '101'),
    'S': ('111', '100', '111', '001', '111'),
    'T': ('111', '010', '010', '010', '010'),
    'U': ('101', '101', '101', '101', '111'),
    'V': ('101', '101', '101', '101', '010'),
    'W': ('101', '101', '111', '111', '101'),
    'X': ('101', '101', '010', '101', '101'),
    'Y': ('101', '101', '010', '010', '010'),
    'Z': ('111', '001', '010', '100', '111'),
    '-': ('000', '000', '111', '000', '000'),
    '+': ('000', '010', '111', '010', '000'),
    '.': ('000', '000', '000', '000', '010'),
    ':': ('000', '010', '000', '010', '000'),
    '/': ('001', '001', '010', '100', '100'),
    '_': ('000', '000', '000', '000', '111'),
    '[': ('110', '100', '100', '100', '110'),
    ']': ('011', '001', '001', '001', '011'),
    '(': ('010', '100', '100', '100', '010'),
    ')': ('010', '001', '001', '001', '010'),
    '#': ('101', '111', '101', '111', '101'),
    '!': ('010', '010', '010', '000', '010'),
    '?': ('111', '001', '011', '000', '010'),
}


def _render(scene):
    import bpy
    return bpy.ops.render.render(scene=scene.name, write_still=True)


def _format_frame(frame):
    if int(frame) == frame:
        return str(int(frame))
    return f'{frame:.3f}'.rstrip('0').rstrip('.')


def _draw_label(rows, x0, y0, max_width, text, scale):
    step = 4 * scale
    max_chars = max(1, (max_width - 4) // step)
    upper = text.upper()
    if len(upper) > max_chars:
        upper = upper[:max(1, max_chars - 2)] + '..' if max_chars >= 3 else upper[:max_chars]
    fg = b'\xff\xff\xff\xff' * scale
    for ci, ch in enumerate(upper):
        glyph = _FONT_3X5.get(ch, _FONT_3X5['?'])
        cx = x0 + 2 + ci * step
        for gy, bits in enumerate(glyph):
            for gx, bit in enumerate(bits):
                if bit == '1':
                    px = (cx + gx * scale) * 4
                    for dy in range(scale):
                        rows[y0 + gy * scale + dy][px:px + 4 * scale] = fg


def _encode_sheet_png(tiles, render_w, render_h, columns):
    """Build one labeled RGBA8 PNG contact sheet from validated tile rows."""
    cols = min(columns, len(tiles))
    grid_rows = math.ceil(len(tiles) / cols)
    scale = max(1, min(3, render_w // 120))
    header_h = 5 * scale + 6
    pad = 2
    cell_w = render_w
    cell_h = header_h + render_h
    sheet_w = cols * cell_w + (cols + 1) * pad
    sheet_h = grid_rows * cell_h + (grid_rows + 1) * pad
    bg = b'\x14\x14\x18\xff'
    bar = b'\x24\x24\x2c\xff'
    sheet_rows = [bytearray(bg * sheet_w) for _ in range(sheet_h)]
    for idx, (label, tile_rows) in enumerate(tiles):
        col = idx % cols
        row_idx = idx // cols
        x0 = pad + col * (cell_w + pad)
        y0 = pad + row_idx * (cell_h + pad)
        for hy in range(header_h):
            sheet_rows[y0 + hy][x0 * 4:(x0 + cell_w) * 4] = bar * cell_w
        _draw_label(sheet_rows, x0, y0 + 3, cell_w, label, scale)
        for ty, trow in enumerate(tile_rows):
            offset = x0 * 4
            sheet_rows[y0 + header_h + ty][offset:offset + cell_w * 4] = trow

    def chunk(kind, data):
        return (struct.pack('>I', len(data)) + kind + data
                + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff))

    raw = b''.join(b'\0' + row for row in sheet_rows)
    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>IIBBBBB', sheet_w, sheet_h, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw))
            + chunk(b'IEND', b'')), sheet_w, sheet_h


def _validate_args(frames, out_dir, tile_width, tile_height, columns, labels, filename, engine, budget_s):
    if (type(frames) not in (list, tuple) or not 1 <= len(frames) <= 32
            or any(not sampling.number(f) for f in frames)
            or len(set(frames)) != len(frames)):
        raise sampling.SamplingError('invalid_input')
    if type(tile_width) is not int or not 32 <= tile_width <= 1024:
        raise sampling.SamplingError('invalid_input')
    if tile_height is not None and (type(tile_height) is not int or not 32 <= tile_height <= 1024):
        raise sampling.SamplingError('invalid_input')
    if type(columns) is not int or not 1 <= columns <= 16:
        raise sampling.SamplingError('invalid_input')
    if type(engine) is not str or engine not in ('BLENDER_WORKBENCH', 'SCENE'):
        raise sampling.SamplingError('invalid_input')
    if not sampling.number(budget_s, minimum=0) or budget_s > 60:
        raise sampling.SamplingError('invalid_input')
    if type(filename) is not str or not filename or len(filename) > 128:
        raise sampling.SamplingError('invalid_input')
    if (any(sep in filename for sep in ('/', '\\', '\0'))
            or filename in ('.', '..') or not filename.lower().endswith('.png')):
        raise sampling.SamplingError('invalid_input')
    if labels is not None:
        if (type(labels) not in (list, tuple) or len(labels) != len(frames)
                or any(type(lbl) is not str or len(lbl) > 32
                       or any(not (32 <= ord(c) <= 126) for c in lbl) for lbl in labels)):
            raise sampling.SamplingError('invalid_input')
    if type(out_dir) is not str and not isinstance(out_dir, Path):
        raise sampling.SamplingError('invalid_input')
    raw_dir = str(out_dir)
    if not raw_dir or '\0' in raw_dir:
        raise sampling.SamplingError('invalid_input')
    try:
        root = Path(raw_dir).expanduser().resolve()
        repo = Path(__file__).resolve().parents[1]
        if not root.is_dir() or root == repo or repo in root.parents:
            raise ValueError
    except (OSError, ValueError):
        raise sampling.SamplingError('invalid_input') from None
    out_path = root / filename
    if out_path.exists() or out_path.is_symlink():
        raise sampling.SamplingError('output_exists')
    return list(frames), out_path


def _aspect_tile_size(scene, tile_width, tile_height):
    rx, ry = scene.render.resolution_x, scene.render.resolution_y
    pax, pay = scene.render.pixel_aspect_x, scene.render.pixel_aspect_y
    if rx <= 0 or ry <= 0 or not sampling.number(pax, positive=True) or not sampling.number(pay, positive=True):
        raise sampling.SamplingError('invalid_render_settings')
    aspect = (rx * pax) / (ry * pay)
    if tile_height is None:
        rw = tile_width
        rh = max(16, int(round(tile_width / aspect)))
        if rh > 1024:
            rh = 1024
            rw = max(16, int(round(1024 * aspect)))
    else:
        if tile_width / tile_height > aspect:
            rh = tile_height
            rw = max(16, int(round(tile_height * aspect)))
        else:
            rw = tile_width
            rh = max(16, int(round(tile_width / aspect)))
    return rw, rh, aspect


def camera_contact_sheet(
    camera,
    frames,
    *,
    out_dir,
    allow_evaluation=False,
    tile_width=320,
    tile_height=None,
    columns=4,
    labels=None,
    filename='camera_contact_sheet.png',
    engine='BLENDER_WORKBENCH',
    budget_s=10.0,
):
    """Render bounded camera views into one labeled PNG outside the repository.

    Requires allow_evaluation=True (acknowledges frame/graph/render handler
    effects). Preserves aspect ratio and restores scene frame and temporary
    render settings in finally; handler side effects and Render Result remain.
    """
    result = _envelope()
    result['tool'] = 'camera_contact_sheet'
    result['truncated']['narrow_by'] = ['frames', 'tile_width']
    rows, reasons = [], set()
    try:
        if allow_evaluation is not True:
            raise sampling.SamplingError('evaluation_not_authorized')
        frame_list, out_path = _validate_args(
            frames, out_dir, tile_width, tile_height, columns, labels, filename, engine, budget_s
        )
        if threading.current_thread() is not threading.main_thread():
            raise sampling.SamplingError('main_thread_required')
        import bpy
        if not is_supported_blender(bpy.app.version):
            raise sampling.SamplingError('unsupported_blender')
        result['blender_version'] = bpy.app.version_string
        if bpy.context.mode.startswith('EDIT_'):
            raise sampling.SamplingError('edit_mode')
        scene, view = bpy.context.scene, bpy.context.view_layer
        if not isinstance(camera, bpy.types.Object) or camera.type != 'CAMERA':
            raise sampling.SamplingError('invalid_camera')
        if scene.objects.get(camera.name) != camera or view.objects.get(camera.name) != camera:
            raise sampling.SamplingError('object_not_in_view_layer')
        if any(f < scene.frame_start or f > scene.frame_end for f in frame_list):
            raise sampling.SamplingError('frame_out_of_range')
        if (not sampling.number(scene.render.fps, positive=True)
                or not sampling.number(scene.render.fps_base, positive=True)):
            raise sampling.SamplingError('invalid_time_settings')
        render_w, render_h, aspect = _aspect_tile_size(scene, tile_width, tile_height)
        cols = min(columns, len(frame_list))
        grid_rows = math.ceil(len(frame_list) / cols)
        if (cols * render_w) * (grid_rows * (render_h + 24)) > 16_777_216:
            raise sampling.SamplingError('invalid_input')

        cam_ident = sampling.identity(camera)
        cam_uid, cam_name = camera.session_uid, camera.name
        cam_data_uid = camera.data.session_uid
        scene_uid, view_pointer = scene.session_uid, view.as_pointer()
        before = [scene.frame_current, scene.frame_subframe]

        r = scene.render
        img = r.image_settings
        saved_camera = scene.camera
        saved_render = (
            r.engine, r.filepath, r.resolution_x, r.resolution_y,
            r.resolution_percentage, r.pixel_aspect_x, r.pixel_aspect_y,
            r.use_border, r.use_multiview, r.use_sequencer,
        )
        saved_img = (img.file_format, img.color_mode, img.color_depth)

        state = dict(
            before=before, after=before[:],
            restoration_attempted=False, restoration_succeeded=False, restoration_error=None,
            settings_restored=False, evaluation_occurred=False,
            scene_side_effects='possible_not_rolled_back',
            render_result_note='Render Result datablock may remain in bpy.data.images',
            handlers={name: len(getattr(bpy.app.handlers, name)) for name in HANDLERS},
        )
        result['checks_run'] = ['camera_contact_sheet']
        result['data'].update(
            camera=cam_ident,
            requested_frames=len(frame_list),
            completed_frames=0,
            captured_frames=[],
            missing_frames=frame_list[:],
            tile_dimensions=[render_w, render_h],
            source_aspect_ratio=aspect,
            grid=[cols, grid_rows],
            sheet_dimensions=None,
            engine_used=saved_render[0] if engine == 'SCENE' else engine,
            saved=False,
            output_path=None,
        )

        tiles = []
        captured = []
        error = None
        deadline = time.monotonic() + budget_s
        try:
            scene.camera = camera
            if engine != 'SCENE':
                r.engine = engine
            r.resolution_x = render_w
            r.resolution_y = render_h
            r.resolution_percentage = 100
            r.pixel_aspect_x = 1.0
            r.pixel_aspect_y = 1.0
            r.use_border = False
            r.use_multiview = False
            r.use_sequencer = False
            img.file_format = 'PNG'
            img.color_mode = 'RGBA'
            img.color_depth = '8'

            with tempfile.TemporaryDirectory(prefix='aiball-sheet-') as tmpdir:
                for idx, frame in enumerate(frame_list):
                    if time.monotonic() >= deadline:
                        reasons.add('budget')
                        break
                    state['evaluation_occurred'] = True
                    integer = math.floor(frame)
                    scene.frame_set(integer, subframe=frame - integer)
                    if (bpy.context.scene.session_uid != scene_uid
                            or bpy.context.view_layer.as_pointer() != view_pointer
                            or bpy.context.mode.startswith('EDIT_')):
                        raise sampling.SamplingError('context_changed')
                    if not math.isclose(scene.frame_current + scene.frame_subframe, frame, abs_tol=1e-6, rel_tol=0):
                        raise sampling.SamplingError('sample_time_changed')
                    live_cam = scene.objects.get(cam_name)
                    if (live_cam is None or live_cam.session_uid != cam_uid
                            or view.objects.get(cam_name) != live_cam
                            or live_cam.type != 'CAMERA'
                            or live_cam.data.session_uid != cam_data_uid):
                        raise sampling.SamplingError('identity_changed')
                    scene.camera = live_cam
                    tile_path = Path(tmpdir) / f'tile_{idx:03d}.png'
                    r.filepath = str(tile_path)
                    if _render(scene) != {'FINISHED'}:
                        raise sampling.SamplingError('render_failed')
                    tile_rows = _decode_png(tile_path.read_bytes(), render_w, render_h)
                    ftext = _format_frame(frame)
                    lbl = f'F{ftext}' if labels is None else (f'F{ftext} {labels[idx]}' if labels[idx] else f'F{ftext}')
                    tiles.append((lbl, tile_rows))
                    captured.append(frame)
                    if time.monotonic() >= deadline and idx + 1 < len(frame_list):
                        reasons.add('budget')
                        break

            if tiles:
                png_bytes, sheet_w, sheet_h = _encode_sheet_png(tiles, render_w, render_h, columns)
                fd = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                try:
                    with os.fdopen(fd, 'wb') as handle:
                        handle.write(png_bytes)
                except Exception:
                    try:
                        out_path.unlink(missing_ok=True)
                    except OSError:
                        pass
                    raise
                result['data'].update(
                    saved=True,
                    output_path=str(out_path),
                    sheet_dimensions=[sheet_w, sheet_h],
                    grid=[min(columns, len(tiles)), math.ceil(len(tiles) / min(columns, len(tiles)))],
                )
        except sampling.SamplingError as exc:
            error = exc.args[0]
            reasons.add(error)
        except (OSError, ValueError, zlib.error):
            error = 'capture_io'
            reasons.add(error)
        except Exception:
            error = 'evaluation_error'
            reasons.add(error)
        finally:
            try:
                (r.engine, r.filepath, r.resolution_x, r.resolution_y,
                 r.resolution_percentage, r.pixel_aspect_x, r.pixel_aspect_y,
                 r.use_border, r.use_multiview, r.use_sequencer) = saved_render
                img.file_format, img.color_mode, img.color_depth = saved_img
                scene.camera = saved_camera
                state['settings_restored'] = (
                    (r.engine, r.filepath, r.resolution_x, r.resolution_y,
                     r.resolution_percentage, r.pixel_aspect_x, r.pixel_aspect_y,
                     r.use_border, r.use_multiview, r.use_sequencer) == saved_render
                    and (img.file_format, img.color_mode, img.color_depth) == saved_img
                    and scene.camera == saved_camera
                )
            except Exception:
                state['settings_restored'] = False
            if not state['settings_restored']:
                reasons.add('settings_restoration_failed')
            state['restoration_attempted'] = True
            state['evaluation_occurred'] = True
            try:
                original_time = before[0] + before[1]
                original_integer = math.floor(original_time)
                scene.frame_set(original_integer, subframe=original_time - original_integer)
                state['after'] = [scene.frame_current, scene.frame_subframe]
                state['restoration_succeeded'] = state['after'] == before
                if not state['restoration_succeeded']:
                    state['restoration_error'] = 'restoration_mismatch'
            except Exception:
                state['restoration_error'] = 'restoration_failed'
                try:
                    state['after'] = [scene.frame_current, scene.frame_subframe]
                except Exception:
                    state['after'] = None
            if state['restoration_error']:
                reasons.add(state['restoration_error'])
                error = error or state['restoration_error']

        missing = [f for f in frame_list if f not in captured]
        result['data'].update(
            sampling=state,
            completed_frames=len(captured),
            captured_frames=captured,
            missing_frames=missing,
        )
        if error:
            result.update(ok=False, error=dict(type=error))
        complete = (not error) and len(captured) == len(frame_list) and result['data']['saved'] and not reasons
        verdict = 'FAIL' if error else ('PASS' if complete else 'UNKNOWN')
        rows.append(dict(
            code='CAMERA_CONTACT_SHEET',
            verdict=verdict,
            subject=cam_ident,
            observed=dict(
                saved=result['data']['saved'],
                completed_frames=len(captured),
                requested_frames=len(frame_list),
                tile_dimensions=[render_w, render_h],
                sheet_dimensions=result['data']['sheet_dimensions'],
                settings_restored=state['settings_restored'],
            ),
            expected=dict(requested_frames=len(frame_list)),
            reason='rendered_workbench_camera_views' if engine == 'BLENDER_WORKBENCH' else 'rendered_scene_engine_views',
        ))
    except sampling.SamplingError as exc:
        code = exc.args[0]
        reasons.add(code)
        result.update(ok=False, error=dict(type=code))
    except ImportError:
        reasons.add('blender_unavailable')
        result.update(ok=False, error=dict(type='blender_unavailable'))
    except Exception:
        reasons.add('backend_error')
        result.update(ok=False, error=dict(type='backend_error'))
    return _finish(result, rows, reasons)
