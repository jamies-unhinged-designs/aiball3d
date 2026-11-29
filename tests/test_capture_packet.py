# SPDX-License-Identifier: GPL-3.0-or-later
import copy
import json
import unittest
from unittest.mock import patch

from aiball3d import capture_packet as wire
from aiball3d.capture_geometry import GeometryTransferError, capture_arguments
from tests.test_capture_geometry import packet


class PacketTests(unittest.TestCase):
    def rejected(self, code, function, value):
        with self.assertRaises(GeometryTransferError) as cm:
            function(value)
        self.assertEqual(cm.exception.code, code)

    def test_determinism_roundtrip_and_provenance(self):
        original = packet()
        original['source_object']['name'] = 'Cube \N{SNOWMAN}\n'
        before = copy.deepcopy(original)
        encoded = wire.dumps(original)
        reordered = dict(reversed(list(original.items())))
        self.assertEqual(encoded, wire.dumps(reordered))
        decoded = wire.loads(encoded)
        self.assertEqual(wire.dumps(decoded), encoded)
        self.assertEqual(decoded['source_object'], original['source_object'])
        self.assertEqual(capture_arguments(decoded), capture_arguments(original))
        self.assertEqual(original, before)

    def test_limits_and_types(self):
        self.rejected('packet_too_large', wire.loads, b' ' * (wire.MAX_PACKET_BYTES + 1))
        for value in ('{}', bytearray(b'{}'), None):
            self.rejected('invalid_packet', wire.loads, value)
        # At the limit, valid JSON whitespace still reaches packet validation.
        self.rejected('invalid_packet', wire.loads, b'{}' + b' ' * (wire.MAX_PACKET_BYTES - 2))
        encoded = wire.dumps(packet())
        self.assertEqual(wire.loads(encoded + b' ' * (wire.MAX_PACKET_BYTES - len(encoded))),
                         wire.loads(encoded))
        with patch.object(wire, 'MAX_PACKET_BYTES', len(encoded) - 1):
            self.rejected('packet_too_large', wire.dumps, packet())

    def test_malformed_or_ambiguous_json(self):
        for value in (b'', b'{', b'{} trailing', b'\xff', b'{"x":1,"x":2}',
                      b'{"x":NaN}', b'{"x":Infinity}', b'[' * 2000 + b']' * 2000,
                      b'{"x":' + b'9' * 5000 + b'}'):
            self.rejected('invalid_packet', wire.loads, value)
        data = wire.dumps(packet()).replace(b'"uid":"1"', b'"uid":"1","uid":"1"', 1)
        self.rejected('invalid_packet', wire.loads, data)

    def test_incomplete_unsupported_and_inconsistent(self):
        for changes in ({'schema': 'aiball3d.capture_geometry/2'}, {'geometry': 'evaluated'},
                        {'coordinate_system': 'LOCAL'}, {'modifiers_excluded': False},
                        {'source_mesh': {'name': 'x', 'uid': '0'}}, {'extra': 'exec()'}):
            value = packet() | changes
            self.rejected('invalid_packet', wire.dumps, value)
            self.rejected('invalid_packet', wire.loads, json.dumps(value).encode())
        value = packet()
        del value['source_object']
        self.rejected('invalid_packet', wire.dumps, value)
        value = packet()
        value['vertices'].append((0, 0, 0))
        self.rejected('incomplete_geometry', wire.dumps, value)
        self.rejected('incomplete_geometry', wire.loads, json.dumps(value).encode())
        value = packet() | {'faces': [[0, 1, 2, 3, 4]]}
        self.rejected('invalid_geometry', wire.dumps, value)


if __name__ == '__main__': unittest.main()
