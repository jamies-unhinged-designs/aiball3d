# SPDX-License-Identifier: GPL-3.0-or-later
"""T4 synthetic fixtures, official bpy 5.2 LTS / 5.3 / Python 3.13, temporary cloud only.

Run python -B tests/blender_run_guard.py through blender_no_network.py with
external timeout/prlimit. No Bridge, owner assets, installed add-ons or renders.
"""

from contextlib import contextmanager
import ctypes
import json
import os
from pathlib import Path
import sys
import struct
import tempfile
import time
import tracemalloc
import unittest
import zlib
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bpy
from aiball3d import run_guard as tool
from aiball3d._compat import is_supported_runtime
from aiball3d.scene_digest import scene_digest
from aiball3d.blender_spatial import spatial_map
from tests.blender_scene_digest import state
from tests.blender_mesh_audit import full_state
from tests.blender_spatial_adapter import cube, square, identity, context_identity


def tiny_png(path):
    def chunk(kind, data):
        return (struct.pack('>I', len(data)) + kind + data +
                struct.pack('>I', zlib.crc32(kind + data)))
    path.write_bytes(b'\x89PNG\r\n\x1a\n' +
                     chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0)) +
                     chunk(b'IDAT', zlib.compress(b'\x00\xff\x00\x00')) + chunk(b'IEND', b''))


@contextmanager
def watch_image_reads(path):
    """Watch only this tiny fixture for opens/reads, with no resource scan."""
    lib = ctypes.CDLL(None, use_errno=True)
    lib.inotify_init1.argtypes = [ctypes.c_int]
    lib.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
    fd = lib.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    if fd < 0:
        raise OSError(ctypes.get_errno(), 'inotify_init1')
    try:
        if lib.inotify_add_watch(fd, os.fsencode(path), 0x01 | 0x20) < 0:  # ACCESS | OPEN
            raise OSError(ctypes.get_errno(), 'inotify_add_watch')
        yield fd
    finally:
        os.close(fd)


class BlenderGuardTests(unittest.TestCase):
    def setUp(self):
        if bpy.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        for blocks in (bpy.data.meshes, bpy.data.materials, bpy.data.lights):
            for block in list(blocks):
                if block.users == 0:
                    blocks.remove(block)

    def result(self, g):
        text = g.report()
        self.assertLessEqual(len(text.encode()), tool.MAX_BYTES)
        self.assertEqual(g.report(), text)
        self.assertIsNone(g._before)
        self.assertIsNone(g._bpy)
        return json.loads(text)

    def test_known_object_and_mesh_additions(self):
        with tool.guard('build hull', checkpoint='none') as g:
            obj = cube('Hull')
            expected = state()
        self.assertEqual(state(), expected)
        result = self.result(g)
        self.assertTrue(result['ok'])
        self.assertTrue(result['observation_complete'])
        self.assertEqual(result['counts']['objects'], [0, 1, 1])
        self.assertEqual(result['changes']['added']['objects'],
                         {'total': 1, 'items': [identity(obj)]})
        self.assertEqual(result['changes']['added']['meshes']['total'], 1)
        self.assertNotIn('all_ids', result['counts'])
        print('T4_SUCCESS', g.report(), flush=True)

    def test_removal_preserves_old_identity_and_orphan_mesh(self):
        obj = cube('Remove')
        old = identity(obj)
        with tool.guard('remove') as g:
            bpy.data.objects.remove(obj, do_unlink=True)
        result = self.result(g)
        self.assertEqual(result['counts']['objects'], [1, 0, -1])
        self.assertEqual(result['changes']['removed']['objects']['items'], [old])
        self.assertEqual(result['changes']['removed'].get('meshes'), None)
        self.assertEqual(result['changes']['modified']['meshes']['items'][0]['fields'], ['users'])

    def test_property_changes_and_rename_keep_identity(self):
        obj = cube('Before')
        uid = str(obj.session_uid)
        with tool.guard('properties') as g:
            obj.name = 'After'
            obj.location.x = 2
            obj.hide_render = True
        item = self.result(g)['changes']['modified']['objects']['items'][0]
        self.assertEqual(item['uid'], uid)
        self.assertEqual(item['name'], 'After')
        self.assertEqual(item['fields'], ['hide_render', 'location', 'name'])

    def test_same_name_replacement_is_remove_and_add(self):
        obj = cube('Same')
        old = identity(obj)
        with tool.guard('replace') as g:
            bpy.data.objects.remove(obj, do_unlink=True)
            new = cube('Same')
        result = self.result(g)
        self.assertEqual(result['changes']['removed']['objects']['items'], [old])
        self.assertEqual(result['changes']['added']['objects']['items'], [identity(new)])
        self.assertNotEqual(old['uid'], str(new.session_uid))

    def test_intentional_exception_and_partial_change(self):
        failure = RuntimeError('intentional fixture failure')
        try:
            with tool.guard('failure') as g:
                cube('Partial')
                expected = state()
                line = sys._getframe().f_lineno + 1
                raise failure
        except RuntimeError as caught:
            self.assertIs(caught, failure)
        self.assertEqual(state(), expected)
        result = self.result(g)
        self.assertFalse(result['ok'])
        self.assertEqual(result['error']['location']['line'], line)
        self.assertEqual(result['error']['location']['file'], __file__)
        self.assertEqual(result['error']['type'], 'RuntimeError')
        self.assertEqual(result['error']['message'], str(failure))
        self.assertEqual(result['changes']['added']['objects']['total'], 1)
        print('T4_FAILURE', g.report(), flush=True)

    def test_nested_failure_uses_innermost_source(self):
        def inner():
            line = sys._getframe().f_lineno + 1
            raise ValueError(line)
        try:
            with tool.guard('nested') as g:
                inner()
        except ValueError as exc:
            line = exc.args[0]
        result = self.result(g)
        self.assertEqual(result['error']['location']['line'], line)
        self.assertEqual(result['error']['location']['function'], 'inner')

    def test_noop_and_repeated_guards_are_read_only(self):
        obj = cube('Stable')
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        before = state()
        for _ in range(3):
            with tool.guard('unchanged') as g:
                pass
            result = self.result(g)
            self.assertEqual(result['changes'], dict(added={}, removed={}, modified={}))
            self.assertTrue(result['observation_complete'])
            self.assertEqual(state(), before)

    def test_selection_active_and_mode_changes(self):
        obj = cube('Edit')
        with tool.guard('select and edit') as g:
            obj.select_set(True)
            bpy.context.view_layer.objects.active = obj
            bpy.ops.object.mode_set(mode='EDIT')
            expected = state()
        self.assertEqual(state(), expected)
        result = self.result(g)
        self.assertTrue(result['context']['selection_changed'])
        self.assertEqual(result['context']['selected_counts'], [0, 1])
        self.assertEqual(result['context']['before']['mode'], 'OBJECT')
        self.assertEqual(result['context']['after']['mode'], 'EDIT_MESH')
        self.assertTrue(result['context']['mode_changed'])
        self.assertEqual(result['context']['after']['active'], identity(obj))

    def test_edit_mode_noop_has_no_false_changes(self):
        obj = cube('Edit stable')
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode='EDIT')
        before = state()
        with tool.guard('edit noop') as g:
            pass
        self.assertEqual(state(), before)
        result = self.result(g)
        self.assertEqual(result['changes'], dict(added={}, removed={}, modified={}))
        self.assertFalse(result['observation_complete'])
        self.assertIn('mesh_edit_mode_unknown', result['snapshots'][0]['reasons'])

    def test_nonobject_datablock_modifications(self):
        material = bpy.data.materials.new('Paint')
        light = bpy.data.lights.new('Lamp', 'POINT')
        with tool.guard('settings') as g:
            material.diffuse_color = (0.2, 0.3, 0.4, 1)
            light.energy = 123
        result = self.result(g)
        self.assertIn('diffuse_color', result['changes']['modified']['materials']['items'][0]['fields'])
        self.assertIn('energy', result['changes']['modified']['lights']['items'][0]['fields'])

    def test_unloaded_file_image_is_not_opened_or_loaded_by_empty_guard(self):
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / 'unloaded.png'
            tiny_png(path)
            image = bpy.data.images.load(str(path), check_existing=False)
            try:
                self.assertFalse(image.has_data)
                with watch_image_reads(path) as fd:
                    with tool.guard('unloaded image') as g:
                        pass
                    self.assertFalse(image.has_data)
                    fields = tool._fingerprint(image, 'images')
                    self.assertEqual(fields['source'], 'FILE')
                    self.assertIs(fields['has_data'], False)
                    self.assertNotIn('size', fields)
                    with self.assertRaises(BlockingIOError):
                        os.read(fd, 4096)
                    # Prove the watcher detects a real buffer load by the
                    # caller, after all observation assertions above.
                    self.assertEqual(tuple(image.size), (1, 1))
                    self.assertTrue(image.has_data)
                    self.assertTrue(os.read(fd, 4096))
                result = self.result(g)
                self.assertFalse(result['observation_complete'])
                self.assertEqual(result['changes'], dict(added={}, removed={}, modified={}))
                for snapshot in result['snapshots']:
                    self.assertIn('image_buffer_unknown', snapshot['reasons'])
                    self.assertTrue(snapshot['counts_complete'])
                print('T4_IMAGE_NO_LOAD has_data=False->False file_opens=0 '
                      'observation_complete=False', len(g.report().encode()), 'bytes', flush=True)
            finally:
                bpy.data.images.remove(image)

    def test_image_metadata_changes_remain_observable_without_reading_size(self):
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / 'metadata.png'
            tiny_png(path)
            image = bpy.data.images.load(str(path), check_existing=False)
            try:
                with tool.guard('image metadata') as g:
                    image.use_fake_user = True
                self.assertFalse(image.has_data)
                result = self.result(g)
                item = result['changes']['modified']['images']['items'][0]
                self.assertEqual(item['uid'], str(image.session_uid))
                self.assertIn('use_fake_user', item['fields'])
                self.assertFalse(result['observation_complete'])
                with tool.guard('caller loads image') as g:
                    self.assertEqual(tuple(image.size), (1, 1))
                result = self.result(g)
                item = result['changes']['modified']['images']['items'][0]
                self.assertEqual(item['fields'], ['has_data'])
                self.assertFalse(result['snapshots'][0]['complete'])
                self.assertTrue(result['snapshots'][1]['complete'])
            finally:
                bpy.data.images.remove(image)

    def test_exception_formatting_never_moves_objects_or_replaces_body_exception(self):
        obj = cube('Exception callbacks')
        for behavior in ('move', 'interrupt'):
            for budget_s in (2, 0):
                with self.subTest(behavior=behavior, budget_s=budget_s):
                    calls = []
                    class UnsafeError(Exception):
                        def __str__(self):
                            calls.append('str')
                            if behavior == 'move':
                                obj.location.x = 100
                                return 'moved'
                            raise KeyboardInterrupt('replacement')
                        def __repr__(self):
                            calls.append('repr')
                            raise KeyboardInterrupt('repr')
                        def __format__(self, spec):
                            calls.append('format')
                            raise KeyboardInterrupt('format')
                    failure = UnsafeError('original body argument')
                    before = state()
                    original_tb = None
                    try:
                        with tool.guard('unsafe exception', budget_s=budget_s) as g:
                            try:
                                line = sys._getframe().f_lineno + 1
                                raise failure
                            except UnsafeError as body_error:
                                original_tb = body_error.__traceback__
                                raise
                    except UnsafeError as caught:
                        self.assertIs(caught, failure)
                        self.assertIs(caught.__traceback__, original_tb)
                    self.assertEqual(calls, [])
                    self.assertEqual(obj.location.x, 0)
                    self.assertEqual(state(), before)
                    result = self.result(g)
                    self.assertEqual(result['error']['type'], 'UnsafeError')
                    self.assertEqual(result['error']['message'], 'original body argument')
                    self.assertEqual(result['error']['location']['line'], line)
                    self.assertEqual(result['error']['location']['file'], __file__)
                    self.assertEqual(result['observation_complete'], budget_s > 0)
                    self.assertEqual(result['changes'], dict(added={}, removed={}, modified={}))
                    print('T4_EXCEPTION_SAFE', behavior, 'budget', budget_s,
                          'callbacks=0 x=0 original_exception=True traceback_preserved=True',
                          len(g.report().encode()), 'bytes', flush=True)

    def test_vertex_moved_counts_unchanged_and_custom_properties_remain_unknown(self):
        obj = cube('Geometry')
        counts = tuple(len(getattr(obj.data, c)) for c in ('vertices', 'edges', 'polygons'))
        with tool.guard('interior edits') as g:
            obj.data.vertices[0].co.x += 0.5
            obj['custom'] = 123
            expected = full_state()
        self.assertEqual(full_state(), expected)
        result = self.result(g)
        self.assertTrue(result['observation_complete'])
        self.assertEqual(tuple(len(getattr(obj.data, c)) for c in
                               ('vertices', 'edges', 'polygons')), counts)
        self.assertEqual(result['changes']['modified'], {'meshes': {'total': 1, 'items': [
            dict(identity(obj.data), fields=['geometry'])]}})
        self.assertIn('custom-property interiors unknown', result['warnings'][0])
        print('T4_SHAPE', len(g.report().encode()), 'bytes counts unchanged; mesh uid',
              obj.data.session_uid, 'geometry detected', flush=True)

    def test_vertex_moved_and_restored_has_no_net_change(self):
        mesh = cube('Restored').data
        before = full_state()
        with tool.guard('restored') as g:
            original = mesh.vertices[0].co.copy()
            mesh.vertices[0].co.x += 0.5
            mesh.vertices[0].co = original
        self.assertEqual(full_state(), before)
        result = self.result(g)
        self.assertTrue(result['observation_complete'])
        self.assertEqual(result['changes']['modified'], {})

    def test_edge_and_face_topology_changes_with_unchanged_counts(self):
        for channel in ('edge', 'face'):
            with self.subTest(channel=channel):
                obj = cube('Topology ' + channel)
                mesh = obj.data
                sizes = [len(mesh.vertices), len(mesh.edges), len(mesh.polygons), len(mesh.loops)]
                with tool.guard('topology ' + channel) as g:
                    if channel == 'edge':
                        edge = mesh.edges[0]
                        edge.vertices[0] = (edge.vertices[0] + 2) % len(mesh.vertices)
                    else:
                        # Reverse one face's winding in the stored loop data.
                        face = mesh.polygons[0]
                        ids = list(range(face.loop_start, face.loop_start + face.loop_total))
                        values = [(mesh.loops[i].vertex_index, mesh.loops[i].edge_index) for i in ids]
                        for i, (vertex, edge) in zip(ids, reversed(values)):
                            mesh.loops[i].vertex_index = vertex
                            mesh.loops[i].edge_index = edge
                    expected = full_state()
                self.assertEqual(full_state(), expected)
                self.assertEqual([len(mesh.vertices), len(mesh.edges), len(mesh.polygons),
                                  len(mesh.loops)], sizes)
                item = self.result(g)['changes']['modified']['meshes']['items'][0]
                self.assertEqual(item, dict(identity(mesh), fields=['geometry']))

    def test_shared_mesh_edit_reports_datablock_once_and_transform_only_stays_object(self):
        obj = cube('Shared A')
        other = bpy.data.objects.new('Shared B', obj.data)
        bpy.context.collection.objects.link(other)
        with patch.object(tool, '_mesh_geometry', wraps=tool._mesh_geometry) as observe:
            with tool.guard('shared shape') as g:
                other.data.vertices[3].co.z += 0.25
        self.assertEqual(observe.call_count, 2)  # Once per snapshot, never per user.
        result = self.result(g)
        self.assertEqual(result['changes']['modified'], {'meshes': {'total': 1, 'items': [
            dict(identity(obj.data), fields=['geometry'])]}})
        with tool.guard('transform only') as g:
            other.location.x = 3
        self.assertEqual(self.result(g)['changes']['modified'], {'objects': {'total': 1, 'items': [
            dict(identity(other), fields=['location'])]}})

    def test_large_mesh_skips_hash_with_bounded_memory_and_explicit_unknown(self):
        mesh = bpy.data.meshes.new('Oversize')
        mesh.vertices.add(tool.MAX_GEOMETRY_ITEMS + 1)
        started = time.monotonic()
        tracemalloc.start()
        try:
            with tool.guard('large mesh') as g:
                mesh.vertices[-1].co.x = 1
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        result = self.result(g)
        self.assertLess(peak, 2_000_000)
        self.assertFalse(result['observation_complete'])
        self.assertEqual(result['changes']['modified'], {})
        for snapshot in result['snapshots']:
            self.assertIn('mesh_geometry_limit', snapshot['reasons'])
        print('T4_GEOMETRY_LIMIT', len(mesh.vertices), 'vertices peak Python bytes', peak,
              'seconds', round(time.monotonic() - started, 4),
              'JSON bytes', len(g.report().encode()), flush=True)

    def test_exact_geometry_allowance_streams_full_hash_with_constant_memory(self):
        mesh = bpy.data.meshes.new('Exact allowance')
        mesh.vertices.add(tool.MAX_GEOMETRY_ITEMS)
        started = time.monotonic()
        with tool.guard('exact allowance') as g:
            mesh.vertices[-1].co.z = 0.125
        elapsed = time.monotonic() - started
        result = self.result(g)
        self.assertTrue(result['observation_complete'])
        self.assertEqual(result['changes']['modified']['meshes']['items'][0],
                         dict(identity(mesh), fields=['geometry']))
        tracemalloc.start()
        try:
            shape, used, reason = tool._mesh_geometry(mesh, tool.MAX_GEOMETRY_ITEMS, lambda: False)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertIsNotNone(shape)
        self.assertIsNone(reason)
        self.assertEqual(used, tool.MAX_GEOMETRY_ITEMS)
        self.assertLess(peak, 32768)
        print('T4_EXACT_ALLOWANCE', used, 'records; guard seconds', round(elapsed, 4),
              'stream hash peak Python bytes', peak, flush=True)

    def test_geometry_deadline_never_compares_partial_hash_and_exception_propagates(self):
        obj = cube('Deadline')
        original = tool._mesh_geometry
        def expire(mesh, remaining, stopped):
            calls = iter([False, False, True])
            return original(mesh, remaining, lambda: next(calls))
        failure = RuntimeError('shape body failure')
        with patch.object(tool, '_mesh_geometry', side_effect=expire):
            try:
                with tool.guard('shape deadline') as g:
                    obj.data.vertices[0].co.x += 0.25
                    expected = full_state()
                    raise failure
            except RuntimeError as caught:
                self.assertIs(caught, failure)
        self.assertEqual(full_state(), expected)
        result = self.result(g)
        self.assertFalse(result['observation_complete'])
        self.assertEqual(result['changes']['modified'], {})
        self.assertIn('mesh_geometry_deadline', result['snapshots'][0]['reasons'])

    def test_edit_bmesh_change_is_unknown_without_synchronizing_or_mutating_it(self):
        import bmesh
        obj = cube('Edit unknown')
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode='EDIT')
        bm = bmesh.from_edit_mesh(obj.data)
        bm.verts.ensure_lookup_table()
        stored = tuple(tuple(v.co) for v in obj.data.vertices)
        with tool.guard('edit bmesh') as g:
            bm.verts[0].co.x += 0.25
            edit_state = tuple(tuple(v.co) for v in bm.verts)
            expected = full_state()
        self.assertEqual(full_state(), expected)
        self.assertEqual(tuple(tuple(v.co) for v in obj.data.vertices), stored)
        self.assertEqual(tuple(tuple(v.co) for v in bm.verts), edit_state)
        result = self.result(g)
        self.assertFalse(result['observation_complete'])
        self.assertEqual(result['changes']['modified'], {})
        self.assertIn('mesh_edit_mode_unknown', result['snapshots'][1]['reasons'])

    def test_pending_graph_handlers_and_full_state_are_preserved(self):
        obj = cube('Pending graph')
        obj.modifiers.new('Bevel', 'BEVEL')
        bpy.context.view_layer.update()  # Fixture setup only.
        scene = bpy.context.scene
        scene['t4_handler_calls'] = 0
        def persistent_change(scene, graph):
            scene['t4_handler_calls'] += 1
        bpy.app.handlers.depsgraph_update_post.append(persistent_change)
        try:
            obj.location.x = 4  # Leave transform and geometry updates pending.
            obj.data.vertices[0].co.z += 0.125
            before = full_state()
            with tool.guard('pending graph') as g:
                pass
            self.assertEqual(full_state(), before)
            self.assertEqual(scene['t4_handler_calls'], 0)
            self.assertEqual(obj.matrix_world.translation.x, 0)
            result = self.result(g)
            self.assertTrue(result['observation_complete'])
            self.assertEqual(result['changes']['modified'], {})
            self.assertIn('evaluated/Edit Mode geometry unknown', result['warnings'][1])
            # Positive control outside guard proves the handler was live.
            bpy.context.evaluated_depsgraph_get()
            self.assertGreater(scene['t4_handler_calls'], 0)
            self.assertEqual(obj.matrix_world.translation.x, 4)
            print('T4_READ_ONLY full_state unchanged; handler calls=0; refreshing control=',
                  scene['t4_handler_calls'], flush=True)
        finally:
            bpy.app.handlers.depsgraph_update_post.remove(persistent_change)
            del scene['t4_handler_calls']

    def test_many_shape_changes_preserve_totals_under_json_cap(self):
        objects = [cube('形状' * 10 + '%02d' % i) for i in range(80)]
        with tool.guard('many shapes') as g:
            for obj in objects:
                obj.data.vertices[0].co.x += 0.125
        result = self.result(g)
        self.assertTrue(result['observation_complete'])
        self.assertEqual(result['changes']['modified']['meshes']['total'], 80)
        self.assertEqual(result['truncated']['total'], 80)
        self.assertLess(result['truncated']['shown'], 80)
        self.assertIn('item_limit', result['truncated']['reasons'])
        self.assertIn('bytes', result['truncated']['reasons'])
        print('T4_SHAPE_TRUNCATION', len(g.report().encode()), 'bytes',
              result['truncated'], flush=True)

    def test_large_scene_output_and_time_are_bounded(self):
        mesh = bpy.data.meshes.new('Shared')
        for i in range(1500):
            obj = bpy.data.objects.new('Part%04d' % i, mesh)
            bpy.context.collection.objects.link(obj)
        started = time.monotonic()
        with tool.guard('large changes') as g:
            for obj in bpy.data.objects:
                obj.location.x += 1
        result = self.result(g)
        self.assertLess(time.monotonic() - started, 10)
        self.assertTrue(result['observation_complete'])
        self.assertEqual(result['changes']['modified']['objects']['total'], 1500)
        self.assertLessEqual(result['truncated']['shown'], 20)
        self.assertIn('item_limit', result['truncated']['reasons'])
        print('T4_LARGE', len(g.report().encode()), 'bytes',
              round(time.monotonic() - started, 4), 'seconds', flush=True)

    def test_50_object_rebuild_retrieves_all_observed_change_groups(self):
        objects = [cube('OriginalPart%02d' % i) for i in range(40)]
        removed = {str(obj.session_uid): obj.name for obj in objects[:20]}
        with tool.guard('fixture rebuild') as g:
            for obj in objects[:20]:
                bpy.data.objects.remove(obj, do_unlink=True)
            for obj in objects[20:]:
                obj.location.x += 1
                obj.name += '_rebuilt'
            modified = {str(obj.session_uid): obj.name for obj in objects[20:]}
            added = {}
            for i in range(30):
                obj = cube('NewFixturePart%02d' % i)
                added[str(obj.session_uid)] = obj.name
        default = g.report()
        result = self.result(g)
        self.assertTrue(result['observation_complete'])
        self.assertFalse(result['truncated']['output_complete'])
        self.assertEqual(result['summary']['objects'], [40, 50])
        before = full_state()
        for category, expected in (('added', added), ('removed', removed), ('modified', modified)):
            offset, seen, sizes, page_sizes = 0, {}, [], []
            for _ in range(50):
                kwargs = dict(category=category, datablock_type='objects', offset=offset)
                text = g.report(**kwargs)
                self.assertEqual(text, g.report(**kwargs))
                self.assertLessEqual(len(text.encode()), tool.MAX_BYTES)
                result = json.loads(text)
                self.assertTrue(result['observation_complete'])
                rows = result['changes'][category]['objects']['items']
                trunc = result['truncated']
                self.assertEqual(trunc['total'], len(expected))
                self.assertEqual(trunc['shown'], len(rows))
                self.assertEqual(trunc['omitted'], len(expected) - len(rows))
                self.assertTrue(rows)
                for row in rows:
                    self.assertNotIn(row['uid'], seen)
                    seen[row['uid']] = row['name']
                    if category == 'modified':
                        self.assertEqual(row['fields'], ['location', 'name'])
                sizes.append(len(text.encode()))
                page_sizes.append(len(rows))
                next_offset = result['detail_scope']['next_offset']
                if next_offset is None:
                    break
                self.assertEqual(next_offset, offset + len(rows))
                offset = next_offset
            self.assertEqual(seen, expected)
            print('T4_PAGING', category, len(expected), 'objects', len(sizes), 'calls',
                  'rows', page_sizes, 'max_bytes', max(sizes), 'all unique', flush=True)
        self.assertEqual(g.report(), default)
        self.assertEqual(full_state(), before)

    def test_scan_cap_and_partial_order_shift_do_not_invent_changes(self):
        for i in range(10):
            cube('Part%02d' % i)
        with tool.guard('partial', max_items=2) as g:
            bpy.data.objects.remove(bpy.data.objects[0], do_unlink=True)
        result = self.result(g)
        self.assertFalse(result['observation_complete'])
        self.assertEqual(result['changes']['added'], {})
        self.assertEqual(result['changes']['removed'], {})
        self.assertEqual(result['counts']['objects'], [10, 9, -1])
        self.assertIn('scan_limit', result['snapshots'][0]['reasons'])

    def test_zero_deadline_and_zero_item_limit(self):
        cube('Existing')
        for kwargs in ({'budget_s': 0}, {'max_items': 0}):
            with tool.guard('limits', **kwargs) as g:
                cube('Added')
            result = self.result(g)
            self.assertFalse(result['observation_complete'])
            self.assertEqual(result['changes']['added'], {})

    def test_object_cap_also_bounds_selection(self):
        for i in range(6):
            obj = cube('Cap%02d' % i)
            obj.select_set(True)
        with patch.object(tool, 'MAX_OBJECTS', 3):
            with tool.guard('object cap') as g:
                pass
        result = self.result(g)
        self.assertEqual(result['summary']['objects'], [6, 6])
        self.assertFalse(result['observation_complete'])
        self.assertEqual(result['context']['selected_counts'], [3, 3])
        self.assertEqual(result['context']['selection_complete'], [False, False])
        self.assertIsNone(result['context']['selection_changed'])
        self.assertEqual(result['changes'], dict(added={}, removed={}, modified={}))

    def test_after_read_failure_never_reports_removals(self):
        cube('Retained')
        with patch.object(tool, '_fingerprint', wraps=tool._fingerprint) as fingerprint:
            with tool.guard('after read failure') as g:
                fingerprint.side_effect = RuntimeError('read')
        result = self.result(g)
        self.assertFalse(result['observation_complete'])
        self.assertEqual(result['changes']['removed'], {})
        self.assertEqual(result['summary']['objects'], [1, 1])

    def test_byte_truncation_unicode_names_and_identity(self):
        with tool.guard('雪' * 50) as g:
            for i in range(30):
                cube('雪"; __import__("os"); #\u202e' + str(i))
        result = self.result(g)
        self.assertIn('bytes', result['truncated']['reasons'])
        self.assertNotIn('\u202e', g.report())
        self.assertEqual(result['changes']['added']['objects']['total'], 30)
        self.assertLess(result['truncated']['shown'], result['truncated']['total'])
        for kind in result['changes']['added'].values():
            self.assertTrue(all('uid' in row for row in kind['items']))

    def test_observer_error_path_preserves_exception_and_state(self):
        obj = cube('Keep')
        before = state()
        with patch.object(tool, '_snapshot', side_effect=RuntimeError('backend')):
            try:
                with tool.guard('observer failure') as g:
                    raise KeyError('caller')
            except KeyError:
                pass
        self.assertEqual(state(), before)
        self.assertIn(obj, list(bpy.data.objects))
        result = self.result(g)
        self.assertFalse(result['observation_complete'])
        self.assertEqual(result['error']['type'], 'KeyError')
        self.assertEqual(result['summary']['objects'], [None, None])

    def test_no_guard_created_orphans_with_body_failure(self):
        cube('Keep')
        before = state()
        try:
            with tool.guard('fail noop') as g:
                raise ZeroDivisionError('no changes')
        except ZeroDivisionError:
            pass
        self.assertEqual(state(), before)
        self.assertEqual(self.result(g)['changes'], dict(added={}, removed={}, modified={}))

    def test_compatibility_with_t5_and_t11(self):
        subject, support = square('Subject'), square('Support', extent=2)
        bpy.context.view_layer.update()
        request = {'context': context_identity(), 'subject': identity(subject),
                   'support': identity(support), 'tolerance_m': 0.002}
        before = state()
        with tool.guard('inspect T5/T11') as g:
            digest = json.loads(scene_digest())
            spatial = json.loads(spatial_map(request))
        self.assertEqual(state(), before)
        self.assertTrue(digest['ok'])
        self.assertEqual(spatial['state'], 'complete')
        self.assertEqual(self.result(g)['changes'], dict(added={}, removed={}, modified={}))


if __name__ == '__main__':
    print('BLENDER_RUNTIME', bpy.app.version_string, 'PYTHON', sys.version.split()[0], flush=True)
    assert is_supported_runtime(bpy.app.version, sys.version_info), (bpy.app.version_string, sys.version)
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(BlenderGuardTests))
    if not result.wasSuccessful():
        raise SystemExit(1)
