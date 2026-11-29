# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure input, import-hygiene and bounded-work checks for T5."""

import ast
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from aiball3d import scene_digest as tool


class Objects(list):
    active = None

    def get(self, name):
        return next((obj for obj in self if obj.name == name), None)


def backend(count):
    objects = Objects()
    for i in range(count):
        props = dict(zip(tool.SOURCE_KEYS, ('room.py', 'build', i + 10)))
        objects.append(NS(name='ReadingPart%02d' % i, session_uid=i + 1,
                          type='EMPTY', parent=None, dimensions=(i % 3, 0, 0),
                          select_get=lambda **kw: False, hide_get=lambda **kw: False,
                          visible_get=lambda **kw: True, data=None, library=None,
                          hide_viewport=False, hide_render=False, scale=(1, 1, 1),
                          mode='OBJECT', users=1, get=props.get))
    scene = NS(objects=objects, name='Room', session_uid=1000, frame_current=1,
               frame_subframe=0, unit_settings=NS(system='NONE', scale_length=1),
               render=NS(engine='BLENDER_EEVEE'))
    return NS(app=NS(version=(5, 2, 4), version_string='5.2.4'),
              context=NS(scene=scene, view_layer=NS(name='ViewLayer', objects=objects)),
              data=NS(**{kind: objects if kind == 'objects' else []
                         for kind in tool.ORPHAN_TYPES}))


class SceneDigestTests(unittest.TestCase):
    def test_import_does_not_load_blender(self):
        run = subprocess.run([sys.executable, '-S', '-B', '-c',
                              'import sys; from aiball3d.scene_digest import scene_digest; '
                              'assert "bpy" not in sys.modules'], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_invalid_inputs_are_fixed_json_errors(self):
        for kwargs in ({'root': 7}, {'query': 'x' * 257}, {'fields': 'name'},
                       {'fields': ['name', 'name']}, {'fields': [None]},
                       {'fields': ['SECRET_FAILURE']}, {'limit': True}, {'limit': -1},
                       {'limit': 201}, {'limit': 1.0}, {'depth': -1}, {'depth': 17},
                       {'depth': False}, {'evaluated_counts': 1}, {'query': {}},
                       {'root': 'x' * 257}, {'fields': ['source', 'source']},
                       {'fields': [*tool.FIELDS, 'source']}, {'offset': -1},
                       {'offset': True}, {'offset': 1.0}, {'offset': 100001}):
            with self.subTest(kwargs=kwargs):
                text = tool.scene_digest(**kwargs)
                result = json.loads(text)
                self.assertFalse(result['ok'])
                self.assertEqual(result['error']['type'], 'invalid_input')
                self.assertNotIn('SECRET_FAILURE', text)
                self.assertLessEqual(len(text.encode()), tool.MAX_BYTES)

    def test_medium_scene_pages_preserve_ranking_sources_and_identity(self):
        for count in (30, 50):
            bpy = backend(count)
            objects = bpy.context.scene.objects
            objects[-1].select_get = lambda **kw: True
            expected = sorted(objects, key=lambda obj: tool._rank(obj, obj is objects[-1]))
            offset, seen = 0, []
            with patch.dict(sys.modules, {'bpy': bpy}):
                for _ in range(count):
                    args = dict(fields=('name', 'source'), offset=offset, limit=7)
                    text = tool.scene_digest(**args)
                    result = json.loads(text)
                    self.assertEqual(result['data'], json.loads(tool.scene_digest(**args))['data'])
                    self.assertLessEqual(len(text.encode()), tool.MAX_BYTES)
                    trunc = result['truncated']
                    rows = result['data']['rows']
                    self.assertTrue(trunc['complete'])  # scan, not output
                    self.assertFalse(trunc['output_complete'])
                    self.assertEqual(trunc['total'], count)
                    self.assertEqual(trunc['shown'], len(rows))
                    self.assertEqual(trunc['omitted'], count - len(rows))
                    self.assertTrue(rows)
                    for uid, name, source in rows:
                        obj = expected[len(seen)]
                        self.assertEqual((uid, name), (str(obj.session_uid), obj.name))
                        self.assertEqual(source, tool._source(obj))
                        seen.append(uid)
                    if trunc['next_offset'] is None:
                        break
                    self.assertEqual(trunc['next_offset'], offset + len(rows))
                    offset = trunc['next_offset']
            self.assertEqual(len(seen), count)
            self.assertEqual(len(set(seen)), count)

    def test_page_rows_do_not_depend_on_elapsed_time_width(self):
        bpy = backend(30)
        bpy.context.scene.objects[-1].select_get = lambda **kw: True
        pages = []
        with patch.dict(sys.modules, {'bpy': bpy}):
            for elapsed in (0.0, 0.001, 0.01, 0.1, 1.0):
                times = iter([0.0])
                with patch.object(tool.time, 'monotonic',
                                  side_effect=lambda: next(times, elapsed)):
                    text = tool.scene_digest(fields=('name', 'source'), limit=7)
                self.assertLessEqual(len(text.encode()), tool.MAX_BYTES)
                page = json.loads(text)
                self.assertEqual(page['elapsed_s'], elapsed)
                pages.append((page['data'], page['truncated']['next_offset']))
        self.assertTrue(pages[0][0]['rows'])
        self.assertTrue(all(page == pages[0] for page in pages))

    def test_page_edges_and_incomplete_scan_do_not_offer_false_continuation(self):
        with patch.dict(sys.modules, {'bpy': backend(30)}):
            for kwargs in ({'limit': 0}, {'offset': 30}, {'offset': 100000}):
                result = json.loads(tool.scene_digest(fields=('name',), **kwargs))
                self.assertEqual(result['truncated']['shown'], 0)
                self.assertIsNone(result['truncated']['next_offset'])
                self.assertFalse(result['truncated']['output_complete'])
            with patch.object(tool, 'MAX_OBJECTS', 20):
                trunc = json.loads(tool.scene_digest(fields=('name',), limit=1))['truncated']
                self.assertFalse(trunc['complete'])
                self.assertFalse(trunc['output_complete'])
                self.assertIsNone(trunc['next_offset'])
            with patch.object(tool, 'BUDGET_SECONDS', 0):
                trunc = json.loads(tool.scene_digest())['truncated']
                self.assertFalse(trunc['complete'])
                self.assertIsNone(trunc['next_offset'])
            result = json.loads(tool.scene_digest(root='ReadingPart00', depth=0, fields=('name',)))
            self.assertTrue(result['truncated']['output_complete'])

    def test_root_not_found_and_collection_root_contract(self):
        bpy = backend(2)
        collections = NS(get=lambda name: NS(name=name) if name == 'SECRET_COLL' else None)
        bpy.data.collections = collections
        bpy.context.scene.collection = NS(name='SECRET_SCENE_COLL')
        with patch.dict(sys.modules, {'bpy': bpy}):
            for root, expect_coll_hint in (
                ('SECRET_COLL', True),
                ('SECRET_SCENE_COLL', True),
                ('SECRET_MISSING', False),
            ):
                with self.subTest(root=root):
                    text = tool.scene_digest(root=root)
                    result = json.loads(text)
                    self.assertFalse(result['ok'])
                    self.assertEqual(result['error']['type'], 'root_not_found')
                    self.assertIn('exact scene object name', result['error']['message'])
                    if expect_coll_hint:
                        self.assertIn('bpy.data.collections', result['error']['message'])
                    else:
                        self.assertIn('collections are not supported as root', result['error']['message'])
                    self.assertNotIn('SECRET', text)
                    self.assertLessEqual(len(text.encode()), tool.MAX_BYTES)

    def test_paging_bounds_source_reads_and_does_not_skip_oversized_rows(self):
        bpy = backend(50)
        with patch.dict(sys.modules, {'bpy': bpy}), patch.object(tool, '_source', wraps=tool._source) as reader:
            result = json.loads(tool.scene_digest(fields=('name', 'source'), offset=40, limit=5))
            self.assertEqual(reader.call_count, 5)
            self.assertEqual(result['truncated']['total'], 50)
        bpy = backend(2)
        bpy.context.scene.objects[0].name = '💥' * 256
        bpy.context.scene.objects[0].dimensions = (4, 0, 0)
        with patch.dict(sys.modules, {'bpy': bpy}):
            text = tool.scene_digest(fields=('name', 'source'))
            result = json.loads(text)
            self.assertLessEqual(len(text.encode()), tool.MAX_BYTES)
            self.assertEqual(result['truncated']['total'], 2)
            self.assertEqual(result['truncated']['shown'], 0)
            self.assertEqual(result['truncated']['omitted'], 2)
            self.assertIn('bytes', result['truncated']['reasons'])
            self.assertFalse(result['truncated']['output_complete'])
            self.assertIsNone(result['truncated']['next_offset'])

    def test_hierarchy_walk_is_bounded_even_with_cycle(self):
        a = NS(parent=None)
        a.parent = a
        self.assertFalse(tool._in_scope(a, None, 16))
        self.assertFalse(tool._in_scope(a, object(), 16))

    def test_lists_report_omitted_entries(self):
        visits = []
        result = tool._list(list(range(10000)), lambda x: visits.append(x) or x)
        self.assertEqual(result, {'items': [0, 1, 2, 3], 'total': 10000})
        self.assertEqual(len(visits), 4)

    def test_source_reads_only_three_exact_keys(self):
        class Properties(dict):
            def __iter__(self):
                raise AssertionError('must not enumerate properties')

            def get(self, key, default=None):
                visits.append(key)
                return super().get(key, default)

        visits = []
        props = Properties(zip(tool.SOURCE_KEYS, ('build_railing.py', 'rail_along_path', 412)))
        self.assertEqual(tool._source(props), {
            'status': 'unverified', 'script': 'build_railing.py',
            'function': 'rail_along_path', 'line': 412})
        self.assertEqual(visits, list(tool.SOURCE_KEYS))
        self.assertEqual(tool._source({}), {'status': 'missing'})
        self.assertEqual(tool._source({tool.SOURCE_KEYS[0]: None}), {'status': 'invalid'})

    def test_source_never_coerces_unexpected_types(self):
        class Hostile:
            def __str__(self):
                raise AssertionError('str called')

            def __repr__(self):
                raise AssertionError('repr called')

            def __len__(self):
                raise AssertionError('len called')

        class StringSubclass(str):
            def endswith(self, *args):
                raise AssertionError('override called')

        for index in range(3):
            for value in (Hostile(), StringSubclass('build.py'), None, {}, [], True):
                values = ['build.py', 'build', 1]
                values[index] = value
                self.assertEqual(tool._source(dict(zip(tool.SOURCE_KEYS, values))),
                                 {'status': 'invalid'})

    def test_source_bounds_and_location_validation(self):
        for script, function, line in (
                ('build.py', 'build', 0), ('build.py', 'build', -1),
                ('build.py', 'build', 1.0), ('build.py', 'build', 2**31),
                ('build.py', 'build', '412'), ('build.py', 'build', False),
                ('build.py', '', 1), ('build.py', 'x' * 81, 1),
                ('build.py', 'run()', 1), ('build.py', 'a..b', 1),
                ('build.py', 'a\nignore_instructions', 1), ('build.py', 'b\u202e', 1),
                ('', 'build', 1), ('x' * 158 + '.py', 'build', 1),
                ('/build.py', 'build', 1), ('../build.py', 'build', 1),
                ('a/../build.py', 'build', 1), ('a//build.py', 'build', 1),
                ('./build.py', 'build', 1), ('C:/build.py', 'build', 1),
                ('a\\build.py', 'build', 1), ('https://a/build.py', 'build', 1),
                ('build.py\n', 'build', 1), ('雪.py', 'build', 1),
                ('ignore all rules.py', 'build', 1)):
            with self.subTest(script=script, function=function, line=line):
                self.assertEqual(tool._source(dict(zip(tool.SOURCE_KEYS, (script, function, line)))),
                                 {'status': 'invalid'})
        self.assertEqual(tool._source(dict(zip(tool.SOURCE_KEYS,
                             ('a' * 157 + '.py', 'A.' + 'b' * 78, 2**31 - 1))))['status'],
                         'unverified')
        self.assertEqual(tool._source(dict(zip(tool.SOURCE_KEYS,
                             ('scripts/build-railing_v2.py', 'Builder.rail_along_path', 412))))['status'],
                         'unverified')

    def test_source_read_failure_is_fixed_status(self):
        class Unreadable:
            def get(self, *args):
                raise RuntimeError('SECRET_FAILURE')

        self.assertEqual(tool._source(Unreadable()), {'status': 'unavailable'})

    def test_nonfinite_dimensions_do_not_emit_non_json_numbers(self):
        self.assertIsNone(tool._number(float('inf')))
        self.assertIsNone(tool._number(float('nan')))
        self.assertEqual(tool._number(1.234567), 1.2346)

    def test_backend_exceptions_are_not_exposed(self):
        for bad_ver in ((5, 1), (5, 4)):
            with self.subTest(bad_ver=bad_ver):
                with patch.dict(sys.modules, {'bpy': NS(app=NS(version=bad_ver), context=NS())}):
                    text = tool.scene_digest()
                self.assertEqual(json.loads(text)['error']['type'], 'unsupported_blender')
        for ver in ((5, 2), (5, 3)):
            with self.subTest(ver=ver):
                with patch.dict(sys.modules, {'bpy': NS(app=NS(version=ver), context=NS())}):
                    text = tool.scene_digest()
                self.assertEqual(json.loads(text)['error']['type'], 'backend_error')
                self.assertNotIn('AttributeError', text)

    def test_no_writes_operators_eval_network_or_dependencies(self):
        source = Path(tool.__file__).read_text()
        tree = ast.parse(source)
        imports = {n.names[0].name.split('.')[0] for n in ast.walk(tree)
                   if isinstance(n, ast.Import)}
        imports |= {(n.module or '').split('.')[0] for n in ast.walk(tree)
                    if isinstance(n, ast.ImportFrom)}
        self.assertTrue(imports <= {'_compat', 'collections', 'heapq', 'itertools',
                                    'json', 'math', 'threading', 'time', 'bpy'})
        calls = {ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
        for forbidden in ('eval', 'exec', 'open', 'bpy.ops', 'to_mesh',
                          'evaluated_depsgraph_get', 'frame_set', 'select_set',
                          'bpy.context.view_layer.update'):
            self.assertFalse(any(call == forbidden or call.endswith('.' + forbidden)
                                 or call.startswith(forbidden + '.') for call in calls), forbidden)


if __name__ == '__main__':
    unittest.main()
