# SPDX-License-Identifier: GPL-3.0-or-later
"""Private, copied worker. Run only by isolated_capture in an empty temp cwd."""
import json
import os
from pathlib import Path
import resource
import sys
import time


def main():
    root = Path.cwd()
    # Limits apply before importing Blender or parsing geometry. Core dumps and
    # logs are disabled; Blender/driver caches and user paths point into root.
    for key, value in ((resource.RLIMIT_AS, 8 * 1024**3), (resource.RLIMIT_CPU, 60),
                       (resource.RLIMIT_FSIZE, 8 * 1024**2), (resource.RLIMIT_NOFILE, 128),
                       (resource.RLIMIT_CORE, 0)):
        resource.setrlimit(key, (value, value))
    if not sys.flags.isolated:
        raise RuntimeError('unsupported runtime')
    if (root / 'request.json').stat().st_size > 1024 * 1024:
        raise RuntimeError('request too large')
    request = json.loads((root / 'request.json').read_bytes())
    # Only our copied helper modules are available from the temp directory.
    sys.path.insert(0, str(root))
    from _compat import is_supported_blender, is_supported_python
    if not is_supported_python(sys.version_info):
        raise RuntimeError('unsupported runtime')
    from ortho_projection import OrthoProjection
    if request.get('projection') == 'perspective':
        from perspective_projection import PerspectiveProjection
    import bpy
    from mathutils import Matrix, Vector
    if not is_supported_blender(bpy.app.version) or not bpy.app.background or bpy.data.filepath:
        raise RuntimeError('unsupported Blender')
    # The official wheel initializes bundled factory add-ons on import. Empty
    # user paths prevent owner add-ons/profiles; unregister every factory add-on
    # and clear private startup callbacks before constructing/rendering anything.
    bpy.ops.wm.read_factory_settings(use_empty=True)
    factory_addons = len(bpy.context.preferences.addons)
    for addon in list(bpy.context.preferences.addons):
        bpy.ops.preferences.addon_disable(module=addon.module)
    for key in dir(bpy.app.handlers):
        handlers = getattr(bpy.app.handlers, key)
        if isinstance(handlers, list): handlers.clear()
    if bpy.context.preferences.addons:
        raise RuntimeError('unexpected add-ons')
    scene = bpy.context.scene
    mesh = bpy.data.meshes.new('Synthetic')
    mesh.from_pydata(request['vertices'], [], request['faces'])
    obj = bpy.data.objects.new('Synthetic', mesh)
    scene.collection.objects.link(obj)
    camera_data = bpy.data.cameras.new('Capture')
    camera = bpy.data.objects.new('Capture', camera_data)
    scene.collection.objects.link(camera)
    views = {'front': ((1, 0, 0), (0, 0, 1)),
             'side': ((0, 1, 0), (0, 0, 1)),
             'top': ((1, 0, 0), (0, 1, 0))}
    perspective = request.get('projection') == 'perspective'
    if perspective:
        cal = request['calibration']
        right, up, forward = cal['right'], cal['up'], cal['forward']
        normal = -Vector(forward)
        rotation = Matrix((right, up, normal)).transposed().to_4x4()
        rotation.translation = Vector(cal['position'])
        camera.matrix_world = rotation
        camera_data.type = 'PERSP'
        camera_data.sensor_fit = 'HORIZONTAL'
        camera_data.sensor_width = 36
        camera_data.lens = 50
    else:
        right, up = views[request['view']]
        normal = Vector(right).cross(Vector(up))
        rotation = Matrix((right, up, normal)).transposed().to_4x4()
        rotation.translation = Vector(request['centre']) + normal * 10000
        camera.matrix_world = rotation
        camera_data.type = 'ORTHO'
        camera_data.sensor_fit = 'HORIZONTAL'
        camera_data.ortho_scale = request['span_x']
    camera_data.clip_start = .1
    camera_data.clip_end = 20000
    scene.camera = camera
    scene.render.engine = 'BLENDER_WORKBENCH'
    scene.render.resolution_x = request['width']
    scene.render.resolution_y = request['height']
    scene.render.resolution_percentage = 100
    scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.render.image_settings.color_depth = '8'
    # Blender writes enabled stamp fields into PNG metadata even when text is
    # not burned into the pixels. Exclude timestamps/render durations for byte
    # determinism and avoid leaking host/file metadata.
    for prop in scene.render.bl_rna.properties:
        if prop.identifier.startswith('use_stamp') and prop.type == 'BOOLEAN':
            setattr(scene.render, prop.identifier, False)
    scene.view_settings.view_transform = 'Standard'
    scene.display.shading.light = 'FLAT'
    scene.display.shading.color_type = 'SINGLE'
    scene.display.shading.single_color = (1, 1, 1)
    scene.display.shading.show_shadows = False
    scene.display.shading.show_cavity = False
    scene.display.shading.show_object_outline = False
    scene.display.render_aa = 'OFF'
    scene.render.filepath = str(root / 'capture.png')
    frame = camera_data.view_frame(scene=scene)
    left, right_edge = min(v.x for v in frame), max(v.x for v in frame)
    bottom, top = min(v.y for v in frame), max(v.y for v in frame)
    if perspective:
        matrix = camera.matrix_world
        projection = PerspectiveProjection(tuple(matrix.translation), tuple(matrix.col[0][:3]),
                                           tuple(matrix.col[1][:3]), tuple(-v for v in matrix.col[2][:3]),
                                           (right_edge-left)/(2 * abs(frame[0].z)),
                                           request['width'], request['height'])
    else:
        frame_centre = (Vector(request['centre']) + Vector(right) * (left + right_edge) / 2
                        + Vector(up) * (bottom + top) / 2)
        projection = OrthoProjection(tuple(frame_centre), right, up, right_edge - left,
                                     top - bottom, request['width'], request['height'])
    start = time.monotonic()
    render_handlers = sum(len(getattr(bpy.app.handlers, key)) for key in dir(bpy.app.handlers)
                          if isinstance(getattr(bpy.app.handlers, key), list))
    if render_handlers or bpy.context.preferences.addons or bpy.data.filepath:
        raise RuntimeError('unexpected render state')
    if bpy.ops.render.render(write_still=True) != {'FINISHED'}:
        raise RuntimeError('render failed')
    render_s = time.monotonic() - start
    # Decode with Blender too; parent independently verifies CRCs, scanlines,
    # filters and the complete bounded zlib stream after this process exits.
    image = bpy.data.images.load(str(root / 'capture.png'), check_existing=False)
    try:
        if tuple(image.size) != (projection.width, projection.height) or not image.has_data:
            raise RuntimeError('invalid render output')
        if len(image.pixels) != projection.width * projection.height * 4:
            raise RuntimeError('invalid pixel buffer')
    finally:
        bpy.data.images.remove(image)
    common = dict(schema='aiball3d.isolated_capture/1', pid=os.getpid(),
                  blender=list(bpy.app.version), python=list(sys.version_info[:3]),
                  build=bpy.app.build_hash.decode('ascii'), engine=scene.render.engine,
                  coordinate_system='WORLD_BU',
                  pixel_origin='top_left_edge', pixel_centres='i+0.5,j+0.5',
                  render_s=render_s, peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                  factory_addons_disabled=factory_addons,
                  render_addons=len(bpy.context.preferences.addons), render_handlers=render_handlers)
    if perspective:
        calibration = {key: getattr(projection, key) for key in
                       ('position', 'right', 'up', 'forward', 'tan_half_x', 'width', 'height')}
        result = dict(common, projection='perspective', calibration=calibration,
                      clip_start=camera_data.clip_start, clip_end=camera_data.clip_end)
    else:
        calibration = {key: getattr(projection, key) for key in
                       ('centre', 'right', 'up', 'span_x', 'span_y', 'width', 'height')}
        affine = [[projection.width * r / projection.span_x for r in right],
                  [-projection.height * u / projection.span_y for u in up]]
        origin = projection.world_to_pixel((0, 0, 0))
        for row, offset in zip(affine, origin): row.append(offset)
        result = dict(common, view=request['view'], calibration=calibration,
                      world_to_pixel_2x4=affine, toward_camera=list(projection.normal),
                      ortho_scale=camera_data.ortho_scale)
    (root / 'result.json').write_text(json.dumps(result, allow_nan=False), encoding='utf-8')
    # All Blender state is private. Process exit frees scenes, meshes, cameras,
    # render buffers and GPU contexts; the parent removes the entire directory.


if __name__ == '__main__':
    main()
