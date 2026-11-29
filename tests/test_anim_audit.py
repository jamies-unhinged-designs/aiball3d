# SPDX-License-Identifier: GPL-3.0-or-later
import json
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aiball3d import anim_audit as audit


class AnimAuditTests(unittest.TestCase):
    def test_no_eager_blender_import(self):
        code = 'import sys; from aiball3d.anim_audit import anim_audit; assert "bpy" not in sys.modules'
        subprocess.run([sys.executable, '-S', '-B', '-c', code], check=True)

    def test_validation(self):
        cases = [dict(objects=[]), dict(objects='Cube'), dict(objects=[None]*9),
                 dict(checks=[]), dict(checks=['curves', 'curves']), dict(checks=['motion']),
                 dict(checks='curves'), dict(max_items=True), dict(max_items=-1),
                 dict(max_items=65), dict(budget_s=float('nan')), dict(budget_s=float('inf')),
                 dict(budget_s=-1), dict(budget_s=2.1), dict(budget_s=True), dict(budget_s=10**500)]
        for case in cases:
            args = dict(objects=[None], checks=('curves',), max_items=64, budget_s=.1)
            args.update(case)
            with self.subTest(case=case):
                result = json.loads(audit.anim_audit(**args))
                self.assertFalse(result['ok'])
                self.assertEqual(result['error']['type'], 'invalid_input')
                self.assertFalse(result['truncated']['complete'])

    def test_environment_errors(self):
        with patch.dict(sys.modules, {'bpy': None}):
            report = json.loads(audit.anim_audit([None]))
        self.assertEqual(report['error']['type'], 'blender_unavailable')
        for bad_ver in ((5, 1, 0), (5, 4, 0)):
            with self.subTest(bad_ver=bad_ver):
                fake = SimpleNamespace(app=SimpleNamespace(version=bad_ver))
                with patch.dict(sys.modules, {'bpy': fake}):
                    result = json.loads(audit.anim_audit([None]))
                self.assertEqual(result['error']['type'], 'unsupported_blender')
        for ok_ver, vstr in (((5, 2, 4), '5.2.4'), ((5, 3, 0), '5.3.0')):
            with self.subTest(ok_ver=ok_ver):
                fake = SimpleNamespace(app=SimpleNamespace(version=ok_ver, version_string=vstr))
                with patch.dict(sys.modules, {'bpy': fake}):
                    result = json.loads(audit.anim_audit([None]))
                self.assertEqual(result['error']['type'], 'backend_error')
        outputs = []
        thread = threading.Thread(target=lambda: outputs.append(json.loads(audit.anim_audit([None]))))
        thread.start()
        thread.join()
        self.assertEqual(outputs[0]['error']['type'], 'main_thread_required')

    def test_scan_and_budget(self):
        reader = audit._Reader(2, None, 64)
        reader.records = 4096
        with self.assertRaisesRegex(audit._Stop, 'scan_limit'):
            reader.tick()
        reader = audit._Reader(0, None, 64)
        with self.assertRaisesRegex(audit._Stop, 'budget'):
            reader.tick()
        reader = audit._Reader(2, None, 64)
        with patch.object(audit.time, 'monotonic', return_value=reader.deadline + 1):
            with self.assertRaisesRegex(audit._Stop, 'budget'):
                next(reader.walk(range(100000)))
        self.assertEqual(reader.records, 0)

    def _result(self):
        # Obtain the real envelope without depending on bpy's installation.
        with patch.dict(sys.modules, {'bpy': None}):
            result = json.loads(audit.anim_audit([None]))
        result.update(ok=True, error=None)
        return result

    def test_bytes_whole_rows_known_totals_stable_json(self):
        reader = audit._Reader(2, None, 64)
        subject = reader.ident(SimpleNamespace(session_uid=11, name='雪\n\u0001'*100, id_type='OBJECT'))
        for index in range(64):
            reader.row('ISSUE', 'FAIL', subject, {'i': index, 'text': reader.text('🎥'*200)})
        result = self._result()
        first = audit._finish(result, reader, set())
        self.assertLessEqual(len(first.encode()), 3072)
        parsed = json.loads(first)
        self.assertTrue(parsed['summary']['observation_complete'])
        self.assertFalse(parsed['summary']['output_complete'])
        self.assertEqual(parsed['summary']['verdict_counts']['FAIL'], 64)
        self.assertEqual(parsed['truncated']['total'], 64)
        self.assertEqual(first, audit._json(parsed))
        self.assertIn('text_limit', parsed['truncated']['reasons'])
        for row in parsed['data']['items']:
            self.assertEqual(set(row), {'code', 'verdict', 'subject', 'observed', 'expected', 'reason'})
            self.assertEqual(row['subject']['uid'], 11)
            self.assertTrue(row['subject']['name']['truncated'])

    def test_partial_totals_unknown(self):
        reader = audit._Reader(2, None, 0)
        reader.row('ISSUE', 'WARN', None, 1)
        parsed = json.loads(audit._finish(self._result(), reader, {'scan_limit'}))
        self.assertIsNone(parsed['truncated']['total'])
        self.assertTrue(parsed['summary']['counts_are_lower_bounds'])
        self.assertFalse(parsed['summary']['observation_complete'])
        self.assertEqual(parsed['summary']['verdict_counts']['WARN'], 1)
        self.assertEqual(parsed['data']['items'], [])

    def test_complete_traversal_includes_every_matching_bag(self):
        owner = SimpleNamespace(session_uid=1, name='Owner', id_type='OBJECT')
        slot = SimpleNamespace(handle=3, target_id_type='OBJECT', identifier='OBOwner')
        def curve(index):
            return SimpleNamespace(data_path='location', array_index=index, mute=False,
                keyframe_points=[SimpleNamespace(co=(1, index), interpolation='LINEAR',
                    handle_left_type='VECTOR', handle_right_type='VECTOR')],
                sampled_points=[], modifiers=[])
        wrong = SimpleNamespace(slot_handle=999, fcurves=[curve(99)])
        def layer(index):
            bag = SimpleNamespace(slot_handle=3, fcurves=[curve(index)])
            return SimpleNamespace(strips=[SimpleNamespace(type='KEYFRAME', channelbags=[wrong, bag])])
        action = SimpleNamespace(session_uid=2, name='Clip', id_type='ACTION',
                                 slots=[slot], layers=[layer(0), layer(1)])
        scene = SimpleNamespace(frame_start=1, frame_end=10)
        reader = audit._Reader(2, scene, 64)
        reader.binding(owner, action, slot, 'active', ('curves',))
        self.assertEqual([r['observed']['index'] for r in reader.rows], [0, 1])
        self.assertEqual([r['observed']['binding']['layer'] for r in reader.rows], [0, 1])

    def test_nested_nla_is_explicit_unknown_and_partial(self):
        ad = SimpleNamespace(use_nla=True, use_tweak_mode=False, action_blend_type='REPLACE',
            action_extrapolation='HOLD', action_influence=1, action=None,
            nla_tracks=[SimpleNamespace(strips=[SimpleNamespace(type='META')])])
        owner = SimpleNamespace(session_uid=1, name='Owner', id_type='OBJECT', users=1,
            library=None, override_library=None, get=lambda key: None, animation_data=ad)
        reader = audit._Reader(2, None, 64)
        reader.owner(owner, ('nla',))
        result = json.loads(audit._finish(self._result(), reader, set()))
        self.assertIn('unsupported_nla_strip', result['truncated']['reasons'])
        self.assertFalse(result['summary']['observation_complete'])
        self.assertTrue(any(r['code'] == 'UNSUPPORTED_NLA_STRIP' and r['verdict'] == 'UNKNOWN'
                            for r in result['data']['items']))

    def test_forbidden_calls_absent(self):
        import ast
        tree = ast.parse(Path(audit.__file__).read_text())
        forbidden = {'frame_set', 'evaluate', 'evaluated_get', 'evaluated_depsgraph_get',
                     'update', 'path_resolve', 'ensure', 'mode_set', 'keyframe_insert'}
        # update on ordinary dicts/sets is safe; RNA calls must never be added.
        forbidden.remove('update')
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                self.assertNotIn(node.func.attr, forbidden)
        self.assertNotIn('bpy.ops', Path(audit.__file__).read_text())


if __name__ == '__main__':
    unittest.main()
