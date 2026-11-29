# SPDX-License-Identifier: GPL-3.0-or-later
import sys
import unittest
from unittest.mock import patch
from aiball3d import capture_packet
from aiball3d.capture_geometry import GeometryTransferError
from aiball3d.multi_capture_geometry import (
    SCHEMA, extract_capture_geometries, multi_arguments, _visibility,
)
from types import SimpleNamespace as NS
from aiball3d.external_capture import _packet, _result
from tests.test_capture_geometry import packet


def fixture(n=2):
    records = []
    for i in range(n):
        p = packet()
        p['source_object'] = dict(name='duplicate', uid=str(i+1))
        p['vertices'] = [(x+i*3, y, z) for x,y,z in p['vertices']]
        records.append(p)
    return dict(schema=SCHEMA, objects=records)


class MultiPacketTests(unittest.TestCase):
    def test_roundtrip_ranges_and_legacy(self):
        p = fixture(4)
        data = capture_packet.dumps(p)
        decoded, geometry = _packet(data)
        result = _result(decoded, ())
        self.assertEqual(len(geometry['vertices']), 32)
        self.assertEqual(result.sources[1]['vertex_range'], (8, 16))
        self.assertEqual(result.sources[1]['face_range'], (6, 12))
        self.assertEqual(geometry['faces'][6], tuple(i+8 for i in p['objects'][1]['faces'][0]))
        self.assertEqual([s['source_object']['name'] for s in result.sources], ['duplicate']*4)
        self.assertEqual(capture_packet.loads(data)['schema'], SCHEMA)
        legacy, _ = _packet(capture_packet.dumps(packet()))
        self.assertEqual(_result(legacy, ()).source_object, packet()['source_object'])

    def test_local_view_refused(self):
        area = NS(type='VIEW_3D', spaces=NS(active=NS(local_view=object())))
        ctx = NS(view_layer=object(), window_manager=NS(windows=[NS(screen=NS(areas=[area]))]))
        with self.assertRaises(GeometryTransferError) as error:
            _visibility([], ctx, lambda: None)
        self.assertEqual(error.exception.code, 'visibility_unavailable')

    def test_invalid_and_aggregate_limits(self):
        bad = [dict(schema=SCHEMA, objects=[]), dict(schema=SCHEMA, objects=[packet()]*33)]
        duplicate = fixture(); duplicate['objects'][1]['source_object']['uid'] = '01'; bad.append(duplicate)
        invalid = fixture(); invalid['objects'][1]['faces'][0] = [0,0,0]; bad.append(invalid)
        excessive = fixture(); excessive['objects'][0]['faces'] *= 1000; excessive['objects'][1]['faces'] *= 1000; bad.append(excessive)
        for p in bad:
            with self.subTest(p=p.get('schema')), self.assertRaises(GeometryTransferError): capture_packet.dumps(p)
        with self.assertRaises(GeometryTransferError): capture_packet.loads(b'x'*(capture_packet.MAX_PACKET_BYTES+1))

    def test_version_gate(self):
        for bad_ver in ((5, 1, 0), (5, 4, 0)):
            with self.subTest(bad_ver=bad_ver):
                with patch.dict(sys.modules, {'bpy': NS(app=NS(version=bad_ver))}):
                    with self.assertRaises(GeometryTransferError) as error:
                        extract_capture_geometries([None])
                self.assertEqual(error.exception.code, 'unsupported_blender')
        expected = 'backend_error' if sys.version_info[:2] == (3, 13) else 'unsupported_blender'
        for ok_ver in ((5, 2, 4), (5, 3, 0)):
            with self.subTest(ok_ver=ok_ver):
                with patch.dict(sys.modules, {'bpy': NS(app=NS(version=ok_ver))}):
                    with self.assertRaises(GeometryTransferError) as error:
                        extract_capture_geometries([None])
                self.assertEqual(error.exception.code, expected)

if __name__ == '__main__': unittest.main()
