# SPDX-License-Identifier: GPL-3.0-or-later
"""Linux-only test launcher; fail closed if syscall isolation is unavailable.

Usage: python3.13 -S -B tests/blender_no_network.py blender <Blender flags>
Apply external prlimit/timeout as documented in tests/BLENDER_STEP1B.md.
Requires the host's libseccomp.so.2; installs nothing. The filter survives exec
and denies socket I/O and io_uring (including inherited socket descriptors).
"""

import ctypes
import errno
import os
import socket
import stat
import sys


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def main():
    require(len(sys.argv) > 1, 'Supply the Blender binary and arguments')
    lib = ctypes.CDLL('libseccomp.so.2', use_errno=True)
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_syscall_resolve_name.restype = ctypes.c_int
    lib.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    lib.seccomp_load.argtypes = [ctypes.c_void_p]
    lib.seccomp_release.argtypes = [ctypes.c_void_p]
    ctx = lib.seccomp_init(0x7fff0000)  # SCMP_ACT_ALLOW
    require(ctx, 'Cannot create seccomp filter')
    try:
        for name in ('socket', 'socketpair', 'connect', 'bind', 'listen', 'accept', 'accept4',
                     'sendto', 'sendmsg', 'sendmmsg', 'recvfrom', 'recvmsg', 'recvmmsg',
                     'io_uring_setup', 'io_uring_enter', 'io_uring_register'):
            number = lib.seccomp_syscall_resolve_name(name.encode())
            require(number >= 0, 'Unknown syscall: ' + name)
            status = lib.seccomp_rule_add(ctx, 0x00050000 | errno.EPERM, number, 0)
            require(status == 0, 'Cannot add syscall rule: ' + name)
        require(lib.seccomp_load(ctx) == 0, 'Cannot load seccomp filter')
    finally:
        lib.seccomp_release(ctx)
    # Socket-specific filters also cover inherited descriptors; close all
    # non-stdio descriptors so read/write cannot use an inherited connection.
    for fd in (0, 1, 2):
        require(not stat.S_ISSOCK(os.fstat(fd).st_mode), 'Socket used for standard I/O')
    for entry in os.listdir('/proc/self/fd'):
        if int(entry) > 2:
            try:
                os.close(int(entry))
            except OSError:
                pass  # The directory enumeration descriptor may already be closed.
    for family in (socket.AF_INET, socket.AF_INET6, socket.AF_UNIX):
        try:
            probe = socket.socket(family)
        except PermissionError:
            continue
        else:
            probe.close()
            raise SystemExit('Network syscall unexpectedly permitted')
    print('ISOLATION: socket syscalls denied by inherited seccomp filter', flush=True)
    os.execvp(sys.argv[1], sys.argv[1:])


if __name__ == '__main__':
    main()
