# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure contract, bounded-work and failure-isolation tests for T4."""

import ast
import json
from pathlib import Path
import subprocess
import sys
import tracemalloc
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from aiball3d import run_guard as tool


class Blocks(list):
    active = None


def block(uid, name='Part'):
    values = {field: None for field in tool.FIELDS['objects']}
    values.update(name=name, session_uid=uid, users=1, use_fake_user=False,
                  library=None, modifiers=[], material_slots=[], constraints=[],
                  select_get=lambda **kw: False, location=(0.0, 0.0, 0.0))
    return NS(**values)


def backend(objects=None):
    objects = Blocks(objects or [])
    data = NS(objects=objects, texts=[], bl_rna=NS(properties=[
        NS(identifier=kind, type='COLLECTION') for kind in ('objects', 'texts')]))
    return NS(app=NS(version=(5, 2, 4), version_string='5.2.4'), data=data,
              context=NS(mode='OBJECT', scene=block(99, 'Scene'),
                         view_layer=NS(name='ViewLayer', objects=objects)))


def mesh_backend():
    bpy = backend()
    mesh = block(10, 'Mesh')
    mesh.is_editmode = mesh.is_evaluated = False
    mesh.vertices = [NS(co=(0.0, 0.0, 0.0)), NS(co=(1.0, 0.0, 0.0))]
    mesh.edges = [NS(vertices=(0, 1))]
    mesh.polygons = [NS(loop_start=0, loop_total=2)]
    mesh.loops = [NS(vertex_index=0, edge_index=0), NS(vertex_index=1, edge_index=0)]
    mesh.materials = []
    bpy.data.meshes = [mesh]
    bpy.data.bl_rna.properties.append(NS(identifier='meshes', type='COLLECTION'))
    return bpy, mesh


class RunGuardTests(unittest.TestCase):
    def run_body(self, body=lambda bpy: None, **kwargs):
        bpy = backend()
        with patch.dict(sys.modules, {'bpy': bpy}):
            with tool.guard('test', **kwargs) as g:
                body(bpy)
        text = g.report()
        self.assertEqual(text, g.report())
        self.assertLessEqual(len(text.encode()), tool.MAX_BYTES)
        self.assertIsNone(g._before)
        self.assertIsNone(g._bpy)
        return json.loads(text)

    def test_lazy_import(self):
        result = subprocess.run([sys.executable, '-S', '-B', '-c',
            'import sys; from aiball3d.run_guard import guard; '
            'assert "bpy" not in sys.modules'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_rejects_invalid_input_and_checkpoints_before_body(self):
        cases = (
            ({'label': 7}, r'label'),
            ({'label': 'x' * 257}, r'label'),
            ({'checkpoint': 'undo'}, r'checkpoint=none'),
            ({'checkpoint': 'file'}, r'checkpoint=none'),
            ({'checkpoint': None}, r'checkpoint=none'),
            ({'budget_s': -1}, r'budget_s.*0\.\.2'),
            ({'budget_s': 3}, r'budget_s.*0\.\.2'),
            ({'budget_s': True}, r'budget_s.*0\.\.2'),
            ({'budget_s': float('nan')}, r'budget_s.*0\.\.2'),
            ({'budget_s': float('inf')}, r'budget_s.*0\.\.2'),
            ({'max_items': 20001}, r'max_items.*0\.\.20000'),
            ({'max_items': -1}, r'max_items.*0\.\.20000'),
            ({'max_items': True}, r'max_items.*0\.\.20000'),
        )
        for kwargs, pattern in cases:
            args = dict(label='test', **{k: v for k, v in kwargs.items() if k != 'label'})
            args.update({k: v for k, v in kwargs.items() if k == 'label'})
            with self.subTest(kwargs=kwargs):
                with self.assertRaisesRegex(ValueError, pattern) as ctx:
                    tool.guard(**args)
                if 'checkpoint' not in kwargs:
                    self.assertNotIn('checkpoint=none', str(ctx.exception))

    def test_lifecycle_and_no_false_positives(self):
        g = tool.guard('empty')
        with self.assertRaises(RuntimeError):
            g.__exit__(None, None, None)
        with self.assertRaises(RuntimeError):
            g.report()
        with patch.dict(sys.modules, {'bpy': backend()}):
            with g:
                with self.assertRaises(RuntimeError):
                    g.report()
                with self.assertRaises(RuntimeError):
                    g.__enter__()
            with self.assertRaises(RuntimeError):
                g.__enter__()
            with self.assertRaises(RuntimeError):
                g.__exit__(None, None, None)
        result = json.loads(g.report())
        self.assertTrue(result['ok'])
        self.assertTrue(result['observation_complete'])
        self.assertEqual(result['changes'], dict(added={}, removed={}, modified={}))
        self.assertFalse(result['context']['selection_changed'])

    def test_addition_and_counts(self):
        result = self.run_body(lambda bpy: bpy.data.objects.append(block(7)))
        self.assertEqual(result['changes']['added']['objects']['items'],
                         [{'name': 'Part', 'uid': '7'}])
        self.assertEqual(result['counts']['objects'], [0, 1, 1])
        self.assertEqual(result['summary']['datablocks'], [0, 1])

    def test_main_thread_and_version_preconditions(self):
        with patch.object(tool.threading, 'current_thread', return_value=object()):
            with self.assertRaisesRegex(RuntimeError, 'main_thread'):
                tool.guard('worker').__enter__()
        for bad_ver in ((5, 1, 0), (5, 4, 0)):
            bpy = backend()
            bpy.app.version = bad_ver
            with patch.dict(sys.modules, {'bpy': bpy}):
                with self.assertRaisesRegex(RuntimeError, 'unsupported_blender'):
                    tool.guard('version').__enter__()
        for good_ver in ((5, 2, 4), (5, 3, 0)):
            bpy = backend()
            bpy.app.version = good_ver
            with patch.dict(sys.modules, {'bpy': bpy}):
                with tool.guard('version') as g:
                    pass
                self.assertTrue(json.loads(g.report())['ok'])

    def test_exception_propagates_with_original_identity_and_location(self):
        failure = ValueError('intentional failure')
        with patch.dict(sys.modules, {'bpy': backend()}):
            try:
                with tool.guard('failure') as g:
                    line = sys._getframe().f_lineno + 1
                    raise failure
            except ValueError as caught:
                self.assertIs(caught, failure)
        result = json.loads(g.report())
        self.assertFalse(result['ok'])
        self.assertEqual(result['error']['type'], 'ValueError')
        self.assertEqual(result['error']['message'], 'intentional failure')
        self.assertEqual(result['error']['location']['line'], line)
        self.assertEqual(result['error']['location']['file'], __file__)
        self.assertIsNone(g._before)
        self.assertIsNone(g._bpy)

    def test_exception_callbacks_never_execute_or_replace_the_body_error(self):
        for behavior in ('move', 'interrupt'):
            for observer_failure in (False, True):
                with self.subTest(behavior=behavior, observer_failure=observer_failure):
                    obj = block(1)
                    bpy = backend([obj])
                    calls = []
                    class UnsafeError(Exception):
                        def __str__(self):
                            calls.append('str')
                            if behavior == 'move':
                                obj.location = (100, 0, 0)
                                return 'mutated'
                            raise KeyboardInterrupt('replacement')
                        def __repr__(self):
                            calls.append('repr')
                            raise KeyboardInterrupt('repr')
                        def __format__(self, spec):
                            calls.append('format')
                            raise KeyboardInterrupt('format')
                    failure = UnsafeError('raw body argument')
                    original_tb = None
                    with patch.dict(sys.modules, {'bpy': bpy}):
                        try:
                            with tool.guard('unsafe callbacks') as g:
                                # Exercise the independent emergency path too.
                                if observer_failure:
                                    observer_patch = patch.object(tool, '_diff', side_effect=RuntimeError)
                                    observer_patch.start()
                                try:
                                    line = sys._getframe().f_lineno + 1
                                    raise failure
                                except UnsafeError as body_error:
                                    original_tb = body_error.__traceback__
                                    raise
                        except UnsafeError as caught:
                            self.assertIs(caught, failure)
                            self.assertIs(caught.__traceback__, original_tb)
                        finally:
                            if observer_failure:
                                observer_patch.stop()
                    self.assertEqual(calls, [])
                    self.assertEqual(obj.location, (0, 0, 0))
                    result = json.loads(g.report())
                    self.assertEqual(result['error']['message'], 'raw body argument')
                    self.assertEqual(result['error']['location']['line'], line)
                    self.assertFalse(result['ok'])
                    self.assertEqual(result['observation_complete'], not observer_failure)
                    self.assertLessEqual(len(g.report().encode()), tool.MAX_BYTES)
                    self.assertIsNone(g._before)
                    self.assertIsNone(g._bpy)

    def test_error_metadata_bypasses_instance_and_metaclass_callbacks(self):
        calls = []
        class Meta(type):
            def __getattribute__(cls, name):
                calls.append(('class', name))
                raise KeyboardInterrupt('class attribute')
        class UnsafeError(Exception, metaclass=Meta):
            def __getattribute__(self, name):
                calls.append(('instance', name))
                raise KeyboardInterrupt('instance attribute')
            @property
            def args(self):
                calls.append('args')
                raise KeyboardInterrupt('args')
        failure = UnsafeError('stored argument')
        calls.clear()
        result, reasons = tool._error(failure, None)
        self.assertEqual(calls, [])
        self.assertEqual(result['type'], 'UnsafeError')
        self.assertEqual(result['message'], 'stored argument')
        self.assertEqual(reasons, [])

    def test_unsafe_message_payloads_are_not_formatted(self):
        calls = []
        class Payload:
            def __str__(self):
                calls.append('str')
                raise KeyboardInterrupt('payload')
            def __repr__(self):
                calls.append('repr')
                raise KeyboardInterrupt('payload')
        class String(str):
            def __len__(self):
                calls.append('len')
                raise KeyboardInterrupt('string')
            def __getitem__(self, key):
                calls.append('slice')
                raise KeyboardInterrupt('string')
        for args in ((), (Payload(),), ('prefix', Payload()), (String('unsafe'),), (123,)):
            result, reasons = tool._error(RuntimeError(*args), None)
            self.assertEqual(result['message'], '<exception message unavailable>')
            self.assertIn('error_message_unavailable', reasons)
        self.assertEqual(calls, [])

    def test_image_fingerprint_never_accesses_buffer_getters(self):
        class Image:
            name, users, use_fake_user, library = 'Image', 0, False, None
            source, has_data = 'FILE', False
            @property
            def size(self):
                self.fail('image.size loads the buffer')
            @property
            def pixels(self):
                self.fail('image.pixels loads the buffer')
            def fail(self, reason):
                raise AssertionError(reason)
        image = Image()
        fields = tool._fingerprint(image, 'images')
        self.assertEqual(fields['source'], 'FILE')
        self.assertIs(fields['has_data'], False)
        self.assertNotIn('size', fields)
        self.assertNotIn('pixels', fields)

    def test_snapshot_failure_does_not_imply_empty_scene(self):
        with patch.object(tool, '_snapshot', side_effect=RuntimeError('private backend')):
            result = self.run_body()
        self.assertTrue(result['ok'])
        self.assertFalse(result['observation_complete'])
        self.assertEqual(result['summary']['datablocks'], [None, None])
        self.assertNotIn('private backend', tool._json(result))
        self.assertIn('snapshot_error', result['snapshots'][0]['reasons'])

    def test_diff_failure_never_masks_body_exception(self):
        with patch.dict(sys.modules, {'bpy': backend()}), patch.object(
                tool, '_diff', side_effect=RuntimeError('private backend')):
            try:
                with tool.guard('failure') as g:
                    raise LookupError('body')
            except LookupError:
                pass
        result = json.loads(g.report())
        self.assertFalse(result['ok'])
        self.assertEqual(result['error']['message'], 'body')
        self.assertIn('observer_error', result['truncated']['reasons'])
        self.assertNotIn('private backend', g.report())
        with patch.object(tool, '_diff', side_effect=RuntimeError):
            self.assertTrue(self.run_body()['ok'])

    def test_packer_failure_and_base_exception_still_clean_up(self):
        for failure in (KeyboardInterrupt('stop'), SystemExit(3)):
            with patch.dict(sys.modules, {'bpy': backend()}), patch.object(
                    tool, '_pack', side_effect=RuntimeError('packer')):
                try:
                    with tool.guard('failure') as g:
                        raise failure
                except BaseException as caught:
                    self.assertIs(caught, failure)
            result = json.loads(g.report())
            self.assertFalse(result['ok'])
            self.assertEqual(result['error']['type'], type(failure).__name__)
            self.assertIn('observer_error', result['truncated']['reasons'])
            self.assertIsNone(g._before)
            self.assertIsNone(g._bpy)
            self.assertLessEqual(len(g.report().encode()), tool.MAX_BYTES)

    def test_emergency_envelope_bounds_non_bmp_exception_metadata(self):
        error_class = type('💥' * 128, (Exception,), {})
        def fail():
            raise error_class('💥' * 1000)
        fail.__code__ = fail.__code__.replace(co_filename='💥' * 256,
                                               co_name='💥' * 128)
        with patch.dict(sys.modules, {'bpy': backend()}), patch.object(
                tool, '_pack', side_effect=RuntimeError('packer')):
            try:
                with tool.guard('💥' * 256) as g:
                    fail()
            except error_class:
                pass
        self.assertLessEqual(len(g.report().encode()), tool.MAX_BYTES)
        self.assertIn('detail_omission', json.loads(g.report())['truncated']['reasons'])

    def test_type_limit_and_count_failure_are_unknown(self):
        bpy = backend([block(1)])
        with patch.object(tool, 'MAX_TYPES', 1):
            snap = tool._snapshot(bpy, 2, 20)
        self.assertFalse(snap['counts_complete'])
        self.assertIn('type_limit', snap['reasons'])
        class BadCount(list):
            def __len__(self):
                raise RuntimeError('count')
        bpy.data.texts = BadCount()
        snap = tool._snapshot(bpy, 2, 20)
        self.assertFalse(snap['counts_complete'])
        self.assertIn('count_error:texts', snap['reasons'])
        self.assertNotIn('texts', snap['counts'])

    def test_diff_deadline_is_reported_separately_from_snapshot_limits(self):
        bpy = backend([block(1)])
        before = tool._snapshot(bpy, 2, 20)
        bpy.data.objects[0].location = (1, 2, 3)
        after = tool._snapshot(bpy, 2, 20)
        changes, complete = tool._diff(before, after, 0)
        self.assertFalse(complete)
        self.assertEqual(changes, dict(added={}, removed={}, modified={}))

    def test_zero_budget_is_explicit_and_counts_still_known(self):
        result = self.run_body(lambda bpy: bpy.data.objects.append(block(1)), budget_s=0)
        self.assertFalse(result['observation_complete'])
        self.assertEqual(result['counts']['objects'], [0, 1, 1])
        self.assertIn('deadline', result['snapshots'][1]['reasons'])
        self.assertEqual(result['changes']['added'], {})

    def test_partial_snapshots_do_not_invent_additions_or_removals(self):
        bpy = backend([block(1), block(2), block(3)])
        with patch.dict(sys.modules, {'bpy': bpy}):
            with tool.guard('partial', max_items=1) as g:
                bpy.data.objects.pop(0)
        result = json.loads(g.report())
        self.assertFalse(result['observation_complete'])
        self.assertEqual(result['changes']['added'], {})
        self.assertEqual(result['changes']['removed'], {})
        self.assertEqual(result['counts']['objects'], [3, 2, -1])
        self.assertIsNone(result['context']['selection_changed'])

    def test_read_error_preserves_other_types_and_partial_records(self):
        bpy = backend([block(1), block(2)])
        del bpy.data.objects[1].users
        snap = tool._snapshot(bpy, 2, 20)
        self.assertEqual(len(snap['records']['objects']), 1)
        self.assertNotIn('objects', snap['complete_types'])
        self.assertIn('texts', snap['complete_types'])
        self.assertIn('read_error:objects', snap['reasons'])

    def test_pointer_fallback_is_explicit(self):
        obj = block(0)
        obj.as_pointer = lambda: 1234
        snap = tool._snapshot(backend([obj]), 2, 20)
        self.assertIn('pointer_identity', snap['reasons'])
        self.assertEqual(tool._identity(obj), {'name': 'Part', 'pointer': '1234'})

    def test_scan_cap_bounds_work(self):
        bpy = backend([block(i + 1) for i in range(500)])
        with patch.object(tool, '_fingerprint', wraps=tool._fingerprint) as fingerprint:
            snap = tool._snapshot(bpy, 2, 3)
        self.assertEqual(fingerprint.call_count, 3)
        self.assertEqual(snap['scanned'], 3)
        self.assertEqual(snap['counts']['objects'], 500)

    def test_exception_string_failure_and_extreme_unicode(self):
        class BadError(Exception):
            def __str__(self):
                raise RuntimeError('broken string')
        self.assertEqual(tool._error(BadError(), None)[0]['message'],
                         '<exception message unavailable>')
        with patch.dict(sys.modules, {'bpy': backend()}):
            try:
                with tool.guard('雪' * 256) as g:
                    raise ValueError('雪' * 10000)
            except ValueError:
                pass
        self.assertLessEqual(len(g.report().encode()), tool.MAX_BYTES)
        self.assertIn('error_text', json.loads(g.report())['truncated']['reasons'])

    def test_output_limit_counts_omissions_and_names_remain_data(self):
        name = '\n"}; __import__("os"); #雪\u202e'
        def operation(bpy):
            bpy.data.objects.extend(block(i + 1, name + str(i)) for i in range(100))
        result = self.run_body(operation)
        self.assertEqual(result['changes']['added']['objects']['total'], 100)
        self.assertEqual(result['truncated']['total'], 100)
        self.assertLess(result['truncated']['shown'], 100)
        self.assertIn('item_limit', result['truncated']['reasons'])
        self.assertNotIn('\u202e', tool._json(result))
        self.assertTrue(result['changes']['added']['objects']['items'][0]['name'].startswith(name))

    def test_nonfinite_fields_compare_without_invalid_json(self):
        obj = block(1)
        obj.location = (float('nan'), float('inf'), -float('inf'))
        bpy = backend([obj])
        with patch.dict(sys.modules, {'bpy': bpy}):
            with tool.guard('nonfinite') as g:
                pass
        self.assertEqual(json.loads(g.report())['changes']['modified'], {})

    def test_medium_scene_filtered_pages_retrieve_frozen_changes_once(self):
        bpy = backend([block(i + 1, 'Original%02d' % i) for i in range(40)])
        removed = {str(obj.session_uid): obj.name for obj in bpy.data.objects[:20]}
        with patch.dict(sys.modules, {'bpy': bpy}):
            with tool.guard('room rebuild') as g:
                del bpy.data.objects[:20]
                for obj in bpy.data.objects:
                    obj.name += '_renamed'
                    obj.location = (1, 0, 0)
                modified = {str(obj.session_uid): obj.name for obj in bpy.data.objects}
                bpy.data.objects.extend(block(i + 100, 'Added%02d' % i) for i in range(30))
                added = {str(obj.session_uid): obj.name for obj in bpy.data.objects[20:]}
                bpy.data.texts.append(block(200, 'BuildScript'))
        default = g.report()
        self.assertTrue(json.loads(default)['observation_complete'])
        self.assertFalse(json.loads(default)['truncated']['output_complete'])
        def assert_scalar_tree(value):
            self.assertIn(type(value), (dict, list, tuple, str, int, float, bool, type(None)))
            if isinstance(value, dict):
                for key, item in value.items():
                    assert_scalar_tree(key)
                    assert_scalar_tree(item)
            elif isinstance(value, (tuple, list)):
                for item in value:
                    assert_scalar_tree(item)
        assert_scalar_tree(g._report)
        # Later Blender edits and observer failures cannot change saved details.
        for obj in bpy.data.objects:
            obj.name = 'Later edit'
        with patch.object(tool, '_snapshot', side_effect=AssertionError('unexpected read')):
            for category, expected in (('added', added), ('removed', removed), ('modified', modified)):
                offset, seen = 0, {}
                for _ in range(50):
                    args = dict(category=category, datablock_type='objects', offset=offset)
                    text = g.report(**args)
                    self.assertEqual(text, g.report(**args))
                    self.assertLessEqual(len(text.encode()), tool.MAX_BYTES)
                    result = json.loads(text)
                    self.assertEqual(result['counts'], json.loads(default)['counts'])
                    self.assertEqual(result['detail_scope']['category'], category)
                    group = result['changes'][category]['objects']
                    trunc = result['truncated']
                    self.assertEqual(group['total'], len(expected))
                    self.assertEqual(trunc['total'], len(expected))
                    self.assertEqual(trunc['shown'], len(group['items']))
                    self.assertEqual(trunc['omitted'], len(expected) - len(group['items']))
                    self.assertTrue(group['items'])
                    for row in group['items']:
                        self.assertNotIn(row['uid'], seen)
                        seen[row['uid']] = row['name']
                        if category == 'modified':
                            self.assertEqual(row['fields'], ['location', 'name'])
                    next_offset = result['detail_scope']['next_offset']
                    if next_offset is None:
                        break
                    self.assertEqual(next_offset, offset + len(group['items']))
                    offset = next_offset
                self.assertEqual(seen, expected)
        self.assertEqual(default, g.report())
        text = g.report(category='added', datablock_type='texts')
        self.assertTrue(json.loads(text)['truncated']['output_complete'])
        for offset in (30, 40000):
            result = json.loads(g.report(category='added', datablock_type='objects', offset=offset))
            self.assertEqual(result['truncated']['total'], 30)
            self.assertEqual(result['truncated']['omitted'], 30)
            self.assertFalse(result['truncated']['output_complete'])
            self.assertIsNone(result['detail_scope']['next_offset'])

    def test_targeted_oversized_rows_stop_explicitly_without_skipping(self):
        with patch.dict(sys.modules, {'bpy': backend()}):
            with tool.guard('oversized') as g:
                g._bpy.data.objects.extend([block(1, '💥' * 300), block(2, 'Fits')])
        result = json.loads(g.report(category='added', datablock_type='objects'))
        self.assertEqual(result['truncated']['total'], 2)
        self.assertEqual(result['truncated']['shown'], 0)
        self.assertEqual(result['truncated']['omitted'], 2)
        self.assertFalse(result['truncated']['output_complete'])
        self.assertIn('bytes', result['truncated']['reasons'])
        self.assertIsNone(result['detail_scope']['next_offset'])
        self.assertLessEqual(len(tool._json(result).encode()), tool.MAX_BYTES)
        # An explicit offset can bypass an unreturnable row; it isn't silently
        # counted as shown, shortened again, or substituted with another ID.
        result = json.loads(g.report(category='added', datablock_type='objects', offset=1))
        self.assertEqual(result['changes']['added']['objects']['items'],
                         [{'name': 'Fits', 'uid': '2'}])

    def test_report_validation_edges_and_partial_observation(self):
        with patch.dict(sys.modules, {'bpy': backend([block(1), block(2)])}):
            with tool.guard('partial', max_items=1) as g:
                pass
        for kwargs in ({'category': 'added'}, {'datablock_type': 'objects'}, {'offset': 1},
                       {'category': []}, {'category': 'unknown', 'datablock_type': 'objects'},
                       {'category': 'added', 'datablock_type': 'a.b'},
                       {'offset': True}, {'offset': 40001}, {'offset': -1}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                g.report(**kwargs)
        for offset in (0, 40000):
            result = json.loads(g.report(category='removed', datablock_type='objects', offset=offset))
            self.assertFalse(result['observation_complete'])
            self.assertFalse(result['truncated']['output_complete'])
            self.assertEqual(result['truncated']['shown'], 0)
            self.assertIsNone(result['detail_scope']['next_offset'])

    def test_mesh_hash_is_deterministic_and_covers_each_geometry_channel(self):
        _, mesh = mesh_backend()
        def digest():
            shape, used, reason = tool._mesh_geometry(mesh, 6, lambda: False)
            self.assertEqual(used, 6)
            self.assertIsNone(reason)
            self.assertEqual(len(shape), 64)
            return shape
        original = digest()
        self.assertEqual(original, digest())
        for item, field, changed in (
                (mesh.vertices[0], 'co', (0.125, 0, 0)),
                (mesh.edges[0], 'vertices', (1, 0)),
                (mesh.polygons[0], 'loop_start', 1),
                (mesh.polygons[0], 'loop_total', 1),
                (mesh.loops[0], 'vertex_index', 1),
                (mesh.loops[0], 'edge_index', 1)):
            old = getattr(item, field)
            setattr(item, field, changed)
            self.assertNotEqual(original, digest(), field)
            setattr(item, field, old)
            self.assertEqual(original, digest(), field)
        mesh.vertices[0].co = (-0.0, 0, 0)
        self.assertEqual(original, digest())

    def test_mesh_global_allowance_and_incomplete_coverage_never_invent_changes(self):
        bpy, mesh = mesh_backend()
        second = NS(**vars(mesh))
        second.session_uid = 11
        bpy.data.meshes.append(second)
        with patch.object(tool, 'MAX_GEOMETRY_ITEMS', 6):
            before = tool._snapshot(bpy, 2, 20)
        self.assertIsNotNone(before['records']['meshes'][('uid', '10')][1]['geometry'])
        self.assertIsNone(before['records']['meshes'][('uid', '11')][1]['geometry'])
        self.assertIn('mesh_geometry_limit', before['reasons'])
        self.assertIn('meshes', before['complete_types'])  # ID scan still complete.
        after = tool._snapshot(bpy, 2, 20)
        self.assertEqual(tool._diff(before, after, 2)[0]['modified'], {})
        with patch.object(tool, 'MAX_GEOMETRY_ITEMS', 0), patch.dict(sys.modules, {'bpy': bpy}):
            with tool.guard('over limit') as g:
                mesh.vertices[0].co = (9, 0, 0)
        result = json.loads(g.report())
        self.assertFalse(result['observation_complete'])
        self.assertEqual(result['changes']['modified'], {})

    def test_mesh_deadline_discards_partial_hash_and_keeps_counts_and_metadata(self):
        bpy, mesh = mesh_backend()
        original = tool._mesh_geometry
        def expire(mesh, remaining, stopped):
            calls = iter([False, False, True])
            return original(mesh, remaining, lambda: next(calls))
        with patch.object(tool, '_mesh_geometry', side_effect=expire), patch.dict(
                sys.modules, {'bpy': bpy}):
            with tool.guard('geometry deadline') as g:
                mesh.name = 'Renamed'
                mesh.vertices[0].co = (9, 0, 0)
        result = json.loads(g.report())
        self.assertFalse(result['observation_complete'])
        self.assertEqual(result['changes']['modified']['meshes']['items'][0]['fields'], ['name'])
        self.assertEqual(result['counts']['meshes'], [1, 1, 0])
        for snap in result['snapshots']:
            self.assertIn('mesh_geometry_deadline', snap['reasons'])
        # Exercise the actual snapshot deadline inside geometry, after ID reads.
        clock = [0.0]
        class SlowVertex:
            @property
            def co(self):
                clock[0] = 3.0
                return (0, 0, 0)
        mesh.vertices[0] = SlowVertex()
        with patch.object(tool.time, 'monotonic', side_effect=lambda: clock[0]):
            snap = tool._snapshot(bpy, 2, 20)
        self.assertIsNone(snap['records']['meshes'][('uid', '10')][1]['geometry'])
        self.assertIn('deadline', snap['reasons'])
        self.assertIn('mesh_geometry_deadline', snap['reasons'])

    def test_mesh_edit_and_evaluated_geometry_are_explicitly_unknown(self):
        _, mesh = mesh_backend()
        for flag, reason in (('is_editmode', 'mesh_edit_mode_unknown'),
                             ('is_evaluated', 'mesh_evaluated_unknown')):
            setattr(mesh, flag, True)
            self.assertEqual(tool._mesh_geometry(mesh, 6, lambda: False), (None, 0, reason))
            setattr(mesh, flag, False)

    def test_mesh_read_failure_does_not_hide_metadata_or_replace_body_error(self):
        bpy, mesh = mesh_backend()
        mesh.vertices[0] = NS()  # Broken coordinate getter.
        failure = ValueError('original')
        with patch.dict(sys.modules, {'bpy': bpy}):
            try:
                with tool.guard('read failure') as g:
                    mesh.use_fake_user = True
                    raise failure
            except ValueError as caught:
                self.assertIs(caught, failure)
        result = json.loads(g.report())
        self.assertFalse(result['observation_complete'])
        self.assertEqual(result['changes']['modified']['meshes']['items'][0]['fields'], ['use_fake_user'])
        self.assertIn('mesh_geometry_read_error', result['snapshots'][0]['reasons'])

    def test_large_mesh_preflight_does_not_read_geometry_or_allocate_by_mesh_size(self):
        _, mesh = mesh_backend()
        class Huge:
            def __len__(self):
                return 10**9
            def __iter__(self):
                raise AssertionError('over-limit collection read')
        mesh.vertices = mesh.polygons = mesh.loops = Huge()
        tracemalloc.start()
        try:
            self.assertEqual(tool._mesh_geometry(mesh, tool.MAX_GEOMETRY_ITEMS, lambda: False),
                             (None, 0, 'mesh_geometry_limit'))
            self.assertLess(tracemalloc.get_traced_memory()[1], 32768)
        finally:
            tracemalloc.stop()

    def test_ngon_hash_uses_fixed_size_loop_reads_without_copying_face_vertices(self):
        _, mesh = mesh_backend()
        class Polygon:
            loop_start, loop_total = 0, 2
            @property
            def vertices(self):
                raise AssertionError('unbounded polygon vertex copy')
        mesh.polygons = [Polygon()]
        self.assertIsNotNone(tool._mesh_geometry(mesh, 6, lambda: False)[0])

    def test_no_writes_execution_operators_network_or_dependencies(self):
        tree = ast.parse(Path(tool.__file__).read_text())
        modules = {n.names[0].name for n in ast.walk(tree) if isinstance(n, ast.Import)}
        modules |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertTrue(modules <= {'_compat', 'itertools', 'hashlib', 'struct', 'json',
                                    'math', 'threading', 'time', 'bpy'})
        calls = {ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and ast.unparse(n.func) != 'digest.update'}
        for forbidden in ('eval', 'exec', 'open', 'bpy.ops', 'to_mesh', 'select_set',
                          'evaluated_depsgraph_get', 'evaluated_get', 'frame_set',
                          'validate', 'update'):
            self.assertFalse(any(c == forbidden or c.endswith('.' + forbidden) or
                                 c.startswith(forbidden + '.') for c in calls), forbidden)


if __name__ == '__main__':
    unittest.main()
