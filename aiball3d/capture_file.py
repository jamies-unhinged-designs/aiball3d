# SPDX-License-Identifier: GPL-3.0-or-later
"""Explicit file handoff for bounded T3 packets; no transport or scene access."""
import os
import stat

from .capture_packet import dumps, loads, MAX_PACKET_BYTES


def write_new(path, data):
    """Create a new file exclusively, removing it if writing or closing fails."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600)
    try:
        with os.fdopen(fd, 'wb') as stream:
            fd = None
            if stream.write(data) != len(data):
                raise OSError('short write')
    except BaseException:
        if fd is not None:
            os.close(fd)
        try:
            os.unlink(path)
        except OSError:
            pass
        raise


def write_packet(path, packet):
    """Validate and serialize the caller's packet before exclusively creating path."""
    write_new(path, dumps(packet))


def read_packet(path):
    """Read at most one byte beyond the packet limit, then validate all data."""
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError('packet must be a regular file')
        with os.fdopen(fd, 'rb') as stream:
            fd = None
            data = stream.read(MAX_PACKET_BYTES + 1)
    finally:
        if fd is not None:
            os.close(fd)
    return loads(data)
