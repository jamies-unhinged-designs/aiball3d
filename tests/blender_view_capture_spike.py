# SPDX-License-Identifier: GPL-3.0-or-later
"""Disposable cloud feasibility tests, NOT a callable capture backend.

Official bpy 5.2 LTS / 5.3 / Python 3.13; tiny synthetic scenes only. This script renders
and invokes Blender handlers. Never run in an owner session or with owner data.
Use blender_no_network.py plus external memory/CPU/file limits. No Bridge use.
"""
from contextlib import contextmanager, ExitStack
from pathlib import Path
import hashlib
import itertools
import json
import math
import platform
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy
from mathutils import Matrix, Vector
from bpy_extras.object_utils import world_to_camera_view
from aiball3d.ortho_projection import OrthoProjection
from tests.blender_spatial_adapter import cube
from tests.blender_mesh_audit import full_state


# View right/up/toward-camera axes; image y is downward.
VIEWS = {'front': ((1,0,0),(0,0,1),(0,-1,0)),
         'side': ((0,1,0),(0,0,1),(1,0,0)),
         'top': ((1,0,0),(0,1,0),(0,0,1))}


def inventory():
    return {p.identifier: tuple((x.session_uid,x.name,x.users) for x in getattr(bpy.data,p.identifier))
            for p in bpy.data.bl_rna.properties
            if p.type == 'COLLECTION' and p.identifier != 'all_ids'}


def scalar_settings(block):
    result={}
    for p in block.bl_rna.properties:
        if p.type in ('BOOLEAN','INT','FLOAT','STRING','ENUM'):
            value=getattr(block,p.identifier)
            result[p.identifier]=tuple(value) if getattr(p,'is_array',False) else value
    return result


def source_state():
    scene=bpy.context.scene
    return (full_state(), inventory(), scalar_settings(scene.render),
            scalar_settings(scene.render.image_settings), scalar_settings(scene.view_settings),
            scalar_settings(scene.display.shading), scalar_settings(scene.cycles),
            bpy.context.window, bpy.context.window.scene, bpy.context.screen,
            bpy.context.area, bpy.context.region, bpy.context.view_layer,
            bpy.context.preferences.edit.use_global_undo,
            scene.world, scene.frame_current, scene.frame_subframe,
            tuple((name,tuple(getattr(bpy.app.handlers,name))) for name in dir(bpy.app.handlers)
                  if isinstance(getattr(bpy.app.handlers,name),list)))


@contextmanager
def temporary_scene(target, view='top', width=64, height=64, centre=(0,0,0), fail=None):
    """Test-only scene linking, with cleanup registered after each allocation."""
    with ExitStack() as stack:
        scene=bpy.data.scenes.new('T3_SPIKE_TEMP')
        stack.callback(bpy.data.scenes.remove,scene)
        if fail == 'scene': raise RuntimeError('injected after scene')
        scene.collection.objects.link(target)
        camera_data=bpy.data.cameras.new('T3_SPIKE_CAMERA')
        stack.callback(bpy.data.cameras.remove,camera_data)
        if fail == 'camera_data': raise RuntimeError('injected after camera data')
        camera=bpy.data.objects.new('T3_SPIKE_CAMERA',camera_data)
        stack.callback(bpy.data.objects.remove,camera,do_unlink=True)
        scene.collection.objects.link(camera)
        right,up,normal=VIEWS[view]
        rotation=Matrix((right,up,normal)).transposed().to_4x4()
        rotation.translation=Vector(centre)+Vector(normal)*10
        camera.matrix_world=rotation
        camera_data.type='ORTHO'
        camera_data.ortho_scale=4
        scene.camera=camera
        scene.render.engine='BLENDER_WORKBENCH'
        scene.render.resolution_x=width
        scene.render.resolution_y=height
        scene.render.resolution_percentage=100
        scene.render.film_transparent=True
        scene.render.image_settings.file_format='PNG'
        scene.render.image_settings.color_mode='RGBA'
        scene.render.image_settings.color_depth='8'
        scene.view_settings.view_transform='Standard'
        scene.display.shading.light='FLAT'
        scene.display.shading.show_shadows=False
        scene.display.shading.show_cavity=False
        scene.display.shading.show_object_outline=False
        scene.display.render_aa='OFF'
        if fail == 'camera': raise RuntimeError('injected after camera')
        yield scene,camera


def render(scene,path):
    scene.render.filepath=str(path)
    start=time.monotonic()
    result=bpy.ops.render.render(scene=scene.name,write_still=True)
    if result != {'FINISHED'}: raise RuntimeError('render did not finish')
    print('T3_RENDER',json.dumps(dict(seconds=time.monotonic()-start,
          bytes=path.stat().st_size, width=scene.render.resolution_x,
          height=scene.render.resolution_y)),flush=True)


def image_alpha(path):
    # Blender's own decoder, no Pillow dependency; remove only the loaded ID.
    image=bpy.data.images.load(str(path),check_existing=False)
    try:
        width,height=image.size
        alpha=list(image.pixels)[3::4]
        return width,height,alpha
    finally:
        bpy.data.images.remove(image)


class ViewCaptureSpikeTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(bpy.app.background, 'disposable background process required')
        self.assertEqual(bpy.data.filepath, '', 'never run against a loaded file')
        from aiball3d._compat import is_supported_runtime
        self.assertTrue(is_supported_runtime(bpy.app.version, sys.version_info),
                        (bpy.app.version, sys.version_info[:2]))
        # This process contains only factory and synthetic data.
        for obj in list(bpy.data.objects): bpy.data.objects.remove(obj,do_unlink=True)
        for mesh in list(bpy.data.meshes):
            if not mesh.users: bpy.data.meshes.remove(mesh)
        self.target=cube('Synthetic cube')
        self.target.select_set(True)
        bpy.context.view_layer.objects.active=self.target
        scene=bpy.context.scene
        scene.render.engine='CYCLES'
        scene.render.resolution_x=317
        scene.render.resolution_y=211
        scene.render.resolution_percentage=37
        scene.render.pixel_aspect_x=1.25
        scene.render.filepath='/tmp/t3-never-write-source'
        scene.render.film_transparent=False
        scene.cycles.samples=7
        scene.frame_set(7,subframe=.25)
        scene.unit_settings.system='METRIC'
        scene.unit_settings.scale_length=.01
        # Keep a non-null source camera to check identity/settings preservation.
        cam=bpy.data.cameras.new('Source camera')
        self.camera=bpy.data.objects.new('Source camera',cam)
        scene.collection.objects.link(self.camera)
        scene.camera=self.camera
        bpy.context.view_layer.update()
        self.scratch=tempfile.TemporaryDirectory(prefix='t3-spike-')
        self.addCleanup(self.scratch.cleanup)
        self.root=Path(self.scratch.name)

    def test_projection_vertices_three_views_rectangles_and_shifts(self):
        worst_px=worst_bu=0.
        before=source_state()
        centre=(2,-3,1)
        for view,(right,up,normal) in VIEWS.items():
            for width,height,shift,aspect in ((64,64,0,1),(96,64,.17,1),(64,96,-.23,1),(96,64,.12,1.5)):
                with temporary_scene(self.target,view,width,height,centre) as (scene,camera):
                    scene.render.pixel_aspect_y=aspect
                    camera.data.shift_x=shift
                    camera.data.shift_y=-shift/2
                    # Camera basis/frame access does not refresh the source graph.
                    frame=camera.data.view_frame(scene=scene)
                    left,right_edge=min(v.x for v in frame),max(v.x for v in frame)
                    bottom,top=min(v.y for v in frame),max(v.y for v in frame)
                    frame_centre=Vector(centre)+Vector(right)*(left+right_edge)/2+Vector(up)*(bottom+top)/2
                    p=OrthoProjection(tuple(frame_centre),right,up,right_edge-left,top-bottom,width,height)
                    projection=camera.calc_matrix_camera(bpy.context.view_layer.depsgraph,
                                x=width,y=height,scale_x=scene.render.pixel_aspect_x,
                                scale_y=scene.render.pixel_aspect_y)
                    inverse=camera.matrix_world.inverted()
                    for xyz in itertools.product((-1,1),repeat=3):
                        point=Vector(xyz)+Vector(centre)
                        clip=projection@inverse@point.to_4d()
                        expected=((clip.x/clip.w+1)*width/2,(1-clip.y/clip.w)*height/2)
                        measured=p.world_to_pixel(tuple(point))
                        helper=world_to_camera_view(scene,camera,point)
                        for a,b,c in zip(measured,expected,(helper.x*width,(1-helper.y)*height)):
                            worst_px=max(worst_px,abs(a-b),abs(a-c))
                        depth=(point-frame_centre).dot(Vector(normal))
                        restored=p.pixel_to_world(*measured,depth=depth)
                        worst_bu=max(worst_bu,max(abs(a-b) for a,b in zip(restored,point)))
        self.assertEqual(before,source_state())
        self.assertLess(worst_px,1e-4)
        self.assertLess(worst_bu,1e-6)
        print('T3_PROJECTION',json.dumps(dict(vertices=96,max_error_px=worst_px,
              inverse_error_bu=worst_bu)),flush=True)

    def test_workbench_pixels_cycles_source_and_repeatability(self):
        before=source_state()
        for view in VIEWS:
            hashes=[]
            for repeat in range(2):
                path=self.root/(view+str(repeat)+'.png')
                with temporary_scene(self.target,view) as (scene,camera): render(scene,path)
                self.assertEqual(before,source_state())
                w,h,alpha=image_alpha(path)
                self.assertEqual((w,h),(64,64))
                pixels={(i%w,i//w) for i,a in enumerate(alpha) if a>.5}
                self.assertEqual(pixels,{(x,y) for x in range(16,48) for y in range(16,48)})
                self.assertTrue(all(a in (0.,1.) for a in alpha))
                hashes.append(hashlib.sha256(bytes(int(a) for a in alpha)).hexdigest())
                self.assertEqual(before,source_state())
            self.assertEqual(hashes[0],hashes[1])
        print('T3_MASK area=1024 expected=1024 edge_error_px=0 repeated_masks_equal=true',flush=True)

    def test_injected_allocation_and_post_render_failures(self):
        for stage in ('scene','camera_data','camera','after_render'):
            before=source_state()
            with self.assertRaisesRegex(RuntimeError,'injected'):
                with temporary_scene(self.target,fail=stage) as (scene,camera):
                    render(scene,self.root/'failure.png')
                    raise RuntimeError('injected after render')
            self.assertEqual(before,source_state(),stage)

    def test_actual_render_exception_cleanup(self):
        before=source_state()
        with self.assertRaises(RuntimeError):
            with temporary_scene(self.target) as (scene,camera):
                scene.camera=None
                scene.collection.objects.unlink(camera)
                render(scene,self.root/'missing-camera.png')
        self.assertEqual(before,source_state())
        self.assertFalse((self.root/'missing-camera.png').exists())

    def test_hidden_for_render_target_is_skipped(self):
        self.target.hide_render=True
        before=source_state()
        with temporary_scene(self.target) as (scene,camera): render(scene,self.root/'hidden.png')
        self.assertFalse(any(a>.5 for a in image_alpha(self.root/'hidden.png')[2]))
        self.assertEqual(before,source_state())

    def test_edit_mode_context_success_and_failure(self):
        bpy.ops.object.mode_set(mode='EDIT')  # fixture setup only
        try:
            before=source_state()
            with temporary_scene(self.target) as (scene,camera):
                render(scene,self.root/'edit.png')
            self.assertEqual(before,source_state())
            with self.assertRaisesRegex(RuntimeError,'injected'):
                with temporary_scene(self.target,fail='camera'):
                    pass
            self.assertEqual(before,source_state())
            self.assertEqual(bpy.context.mode,'EDIT_MESH')
        finally:
            bpy.ops.object.mode_set(mode='OBJECT')

    def test_render_invokes_handlers_and_synchronizes_pending_source(self):
        events=[]
        source=bpy.context.scene
        def graph(scene,*args): events.append(('graph',scene.name))
        def pre(scene,*args):
            events.append(('render',scene.name))
            source['t3_handler_effect']=True
        bpy.app.handlers.depsgraph_update_post.append(graph)
        bpy.app.handlers.render_pre.append(pre)
        try:
            self.target.location.x=2  # deliberately leave source graph stale
            before_matrix=tuple(self.target.matrix_world.translation)
            with temporary_scene(self.target) as (scene,camera): render(scene,self.root/'callbacks.png')
            after_matrix=tuple(self.target.matrix_world.translation)
            self.assertTrue(source['t3_handler_effect'])
            self.assertNotEqual(before_matrix,after_matrix)
            self.assertIn(('graph',source.name),events)
            self.assertTrue(any(kind=='render' for kind,name in events))
            print('T3_SIDE_EFFECTS',json.dumps(dict(events=events,before_matrix=before_matrix,
                  after_matrix=after_matrix,handler_mutated_source=True)),flush=True)
        finally:
            bpy.app.handlers.depsgraph_update_post.remove(graph)
            bpy.app.handlers.render_pre.remove(pre)
            if 't3_handler_effect' in source: del source['t3_handler_effect']

    def test_render_result_replacement_while_scenes_exist(self):
        with temporary_scene(self.target,width=32,height=32) as (seed,camera):
            render(seed,self.root/'seed.png')
            result=bpy.data.images['Render Result']
            result.save_render(str(self.root/'before.png'),scene=seed)
            first=image_alpha(self.root/'before.png')
            with temporary_scene(self.target,width=64,height=64) as (scene,camera):
                render(scene,self.root/'next.png')
                self.assertEqual(bpy.data.images['Render Result'],result)
                result.save_render(str(self.root/'during.png'),scene=scene)
                second=image_alpha(self.root/'during.png')
            # Explicitly observe what remains after capture-scene cleanup.
            try:
                result.save_render(str(self.root/'after.png'),scene=seed)
                restored=image_alpha(self.root/'after.png')
                self.assertEqual(restored,first)
                after=restored[:2]
            except RuntimeError:
                after='unavailable'
            self.assertEqual(first[:2],(32,32))
            self.assertEqual(second[:2],(64,64))
            print('T3_RENDER_RESULT',json.dumps(dict(same_id=True,before=first[:2],
                  during=second[:2],after_cleanup=after)),flush=True)

    def test_z_absent_render_result_is_created(self):
        # This special global ID is factory data here, never an owner image.
        old=bpy.data.images.get('Render Result')
        if old is not None: bpy.data.images.remove(old)
        before=inventory()
        try:
            with temporary_scene(self.target) as (scene,camera):
                render(scene,self.root/'new-result.png')
            result=bpy.data.images.get('Render Result')
            self.assertIsNotNone(result)
            after=inventory()
            changed=[key for key in before if before[key]!=after[key]]
            self.assertEqual(changed,['images'])
            print('T3_NEW_RENDER_RESULT persists_after_scene_cleanup=true',flush=True)
        finally:
            result=bpy.data.images.get('Render Result')
            if result is not None: bpy.data.images.remove(result)


if __name__ == '__main__':
    print('T3_ENV',json.dumps(dict(blender=bpy.app.version_string,build=bpy.app.build_hash.decode(),
          python=platform.python_version(),platform=platform.platform(),background=bpy.app.background)),flush=True)
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(ViewCaptureSpikeTests)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    import gpu
    print('T3_GPU',gpu.platform.vendor_get(),gpu.platform.renderer_get(),
          gpu.platform.version_get(),gpu.platform.backend_type_get(),flush=True)
    sys.exit(not result.wasSuccessful())
