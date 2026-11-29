# SPDX-License-Identifier: GPL-3.0-or-later
"""Explicit, bounded JSON bytes for capture_geometry/1; no transport or I/O."""
import json

from .capture_geometry import GeometryTransferError, capture_arguments

MAX_PACKET_BYTES = 1024 * 1024


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate key')
        result[key] = value
    return result


def _constant(_value):
    raise ValueError('non-finite number')


def _validate(packet):
    from .multi_capture_geometry import SCHEMA, multi_arguments
    if type(packet) is dict and packet.get('schema') == SCHEMA:
        multi_arguments(packet)
    else:
        capture_arguments(packet)


def dumps(packet):
    """Validate a complete packet and return deterministic UTF-8 JSON bytes.

    Callers own transfer and storage. Provenance is untrusted descriptive data.
    No framing, executable code, networking or rendering is included.
    """
    _validate(packet)
    try:
        data = json.dumps(packet, ensure_ascii=True, allow_nan=False, sort_keys=True,
                          separators=(',', ':')).encode('ascii')
    except (TypeError, ValueError, OverflowError, RecursionError):
        raise GeometryTransferError('invalid_packet') from None
    if len(data) > MAX_PACKET_BYTES:
        raise GeometryTransferError('packet_too_large')
    return data


def loads(data):
    """Decode bounded UTF-8 JSON bytes, rejecting ambiguity and invalid packets."""
    if type(data) is not bytes:
        raise GeometryTransferError('invalid_packet')
    if len(data) > MAX_PACKET_BYTES:
        raise GeometryTransferError('packet_too_large')
    try:
        packet = json.loads(data.decode('utf-8'), object_pairs_hook=_pairs,
                            parse_constant=_constant)
    except (UnicodeError, ValueError, TypeError, OverflowError, RecursionError):
        raise GeometryTransferError('invalid_packet') from None
    _validate(packet)
    return packet
