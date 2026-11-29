# SPDX-License-Identifier: GPL-3.0-or-later
"""Capture evaluated mesh objects in a disposable Workbench scene (main thread)."""
from dataclasses import asdict
import json
import math
from pathlib import Path
from uuid import uuid4

import bpy
from mathutils import Matrix, Vector
from .ortho_projection import OrthoProjection
from .perspective_projection import PerspectiveProjection

_VIEWS = {'front': ((1, 0, 0), (0, 0, 1)),
          'side': ((0, 1, 0), (0, 0, 1)),
          'top': ((1, 0, 0), (0, 1, 0))}


def _render(scene):
    return bpy.ops.render.render(scene=scene.name, write_still=True)


def _capture_scene_views(objects, *, out_dir, views=('front', 'side', 'top'),
                        perspective=False, size=768, margin=0.08, unique_run_suffix=False):
    """Render selected mesh objects; return JSON with image paths and calibration.

    Call from Blender's main thread in Object Mode. Output filenames must not
    already exist. Coordinates are world units and top-left pixel-edge pixels.
    """
    objects = tuple(objects)
    views = tuple(views)
    if (not objects or len(set(objects)) != len(objects) or
            any(o.type != 'MESH' or o.name not in bpy.context.view_layer.objects for o in objects)):
        raise ValueError('distinct mesh objects in the active view layer required')
    if not views or len(set(views)) != len(views) or any(v not in _VIEWS for v in views):
        raise ValueError('views must be distinct front, side or top')
    if type(perspective) is not bool or type(size) is not int or not 16 <= size <= 1024:
        raise ValueError('invalid perspective or size')
    if type(unique_run_suffix) is not bool:
        raise ValueError('unique_run_suffix must be a boolean')
    if type(margin) not in (int, float) or not math.isfinite(margin) or not 0 <= margin < .5:
        raise ValueError('margin must be in [0, 0.5)')
    root = Path(out_dir).expanduser().resolve()
    repo = Path(__file__).resolve().parents[1]
    if not root.is_dir() or root == repo or repo in root.parents:
        raise ValueError('out_dir must be an existing directory outside the repository')
    suffix = f'-{uuid4().hex}' if unique_run_suffix else ''
    paths = {v: root / f'{v}{suffix}.png' for v in views}
    if any(p.exists() or p.is_symlink() for p in paths.values()):
        raise FileExistsError('capture output already exists')

    # Explicit update gives evaluated modifiers and pending transforms their current values.
    graph = bpy.context.evaluated_depsgraph_get()
    points = []
    for obj in objects:
        evaluated = obj.evaluated_get(graph)
        mesh = evaluated.to_mesh()
        if mesh is None:
            raise ValueError('evaluated mesh unavailable')
        try:
            points.extend(evaluated.matrix_world @ v.co for v in mesh.vertices)
        finally:
            evaluated.to_mesh_clear()
    if not points or any(not math.isfinite(c) for p in points for c in p):
        raise ValueError('finite nonempty geometry required')
    lo = Vector(tuple(min(p[i] for p in points) for i in range(3)))
    hi = Vector(tuple(max(p[i] for p in points) for i in range(3)))
    centre = (lo + hi) / 2
    scene = camera_data = camera = None
    try:
        scene = bpy.data.scenes.new('AIBall3D capture')
        for obj in objects:
            scene.collection.objects.link(obj)
        camera_data = bpy.data.cameras.new('AIBall3D capture')
        camera = bpy.data.objects.new('AIBall3D capture', camera_data)
        scene.collection.objects.link(camera)
        scene.camera = camera
        scene.render.engine = 'BLENDER_WORKBENCH'
        scene.render.resolution_x = scene.render.resolution_y = size
        scene.render.resolution_percentage = 100
        scene.render.film_transparent = True
        scene.render.image_settings.file_format = 'PNG'
        scene.render.image_settings.color_mode = 'RGBA'
        scene.view_settings.view_transform = 'Standard'
        scene.display.shading.light = 'FLAT'
        scene.display.shading.show_shadows = False
        scene.display.shading.show_cavity = False
        scene.display.shading.show_object_outline = False
        scene.display.render_aa = 'OFF'
        results = {}
        for view in views:
            right, up = _VIEWS[view]
            r, u = Vector(right), Vector(up)
            normal = r.cross(u)
            offsets = [p - centre for p in points]
            extent = max(max(abs(p.dot(r)), abs(p.dot(u))) for p in offsets)
            depth = max(abs(p.dot(normal)) for p in offsets)
            span = max(2 * extent / (1 - 2 * margin), 1e-4)
            camera_data.type = 'PERSP' if perspective else 'ORTHO'
            camera_data.sensor_fit = 'HORIZONTAL'
            camera_data.ortho_scale = span
            tan_half = camera_data.sensor_width / (2 * camera_data.lens)
            distance = (depth + max(extent / ((1 - 2 * margin) * tan_half), 1e-3)
                        if perspective else depth + max(span, 1.0))
            camera_data.clip_start = max(distance * 1e-6, 1e-6)
            camera_data.clip_end = max(distance + depth + span * 2, camera_data.clip_start * 2)
            matrix = Matrix((right, up, tuple(normal))).transposed().to_4x4()
            matrix.translation = centre + normal * distance
            camera.matrix_world = matrix
            if perspective:
                projection = PerspectiveProjection(tuple(matrix.translation), right, up,
                    tuple(-normal), tan_half, size, size)
            else:
                projection = OrthoProjection(tuple(centre), right, up, span, span, size, size)
            results[view] = {'path': str(paths[view]), 'calibration': asdict(projection)}
        result = json.dumps({'views': results}, separators=(',', ':'), allow_nan=False)
        if len(result.encode('utf-8')) > 1536:
            raise ValueError('capture result exceeds 1.5 KiB; use a shorter output path')
        for view in views:
            # Reconstruct the camera for each already-calibrated view.
            cal = results[view]['calibration']
            right, up = _VIEWS[view]
            normal = Vector(right).cross(Vector(up))
            matrix = Matrix((right, up, tuple(normal))).transposed().to_4x4()
            if perspective:
                matrix.translation = Vector(cal['position'])
                camera_data.type = 'PERSP'
            else:
                matrix.translation = centre + normal * (max(abs((p-centre).dot(normal)) for p in points) + max(cal['span_x'], 1.0))
                camera_data.type = 'ORTHO'
                camera_data.ortho_scale = cal['span_x']
            camera.matrix_world = matrix
            # Recalculate clipping for this view.
            max_depth = max(abs((p-centre).dot(normal)) for p in points)
            distance = (matrix.translation-centre).length
            camera_data.clip_start = max(distance * 1e-6, 1e-6)
            camera_data.clip_end = distance + max_depth + max(1.0, distance)
            scene.render.filepath = str(paths[view])
            if _render(scene) != {'FINISHED'}:
                raise RuntimeError('render failed')
        return result
    finally:
        if scene is not None:
            bpy.data.scenes.remove(scene)
        if camera is not None:
            bpy.data.objects.remove(camera, do_unlink=True)
        if camera_data is not None:
            bpy.data.cameras.remove(camera_data)


def capture_scene_views(objects, *, out_dir, views=('front', 'side', 'top'),
                        perspective=False, size=768, margin=0.08, unique_run_suffix=False):
    """Capture on Blender's main thread, optionally sharing a unique suffix across views."""
    mode = bpy.context.mode
    if mode not in ('OBJECT', 'EDIT_MESH'):
        raise ValueError('Object or mesh Edit Mode required')
    if mode == 'EDIT_MESH':
        if bpy.ops.object.mode_set(mode='OBJECT') != {'FINISHED'}:
            raise RuntimeError('could not leave Edit Mode')
    try:
        return _capture_scene_views(objects, out_dir=out_dir, views=views,
                                    perspective=perspective, size=size, margin=margin,
                                    unique_run_suffix=unique_run_suffix)
    finally:
        if mode == 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='EDIT')
