# SPDX-License-Identifier: GPL-3.0-or-later
"""Atomic, no-clobber publication for the external Linux capture API."""
import ctypes
import os
from pathlib import Path
import secrets

from .isolated_capture import CaptureError
from dataclasses import replace

# Four colours, four masks and one sheet; sheet dimensions <= 4096 x 1047.
MAX_OUTPUT_FILE = 20 * 1024 * 1024
OUTPUT_DIRECTORY = 'aiball3d-capture'


def _open_directory(path):
    path = os.fspath(path)
    if not isinstance(path, str) or not os.path.isabs(path) or '..' in path.split('/'):
        raise ValueError
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for part in path.split('/'):
            if part in ('', '.'):
                continue
            new = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            os.close(fd)
            fd = new
        return fd, Path(os.path.normpath(path))
    except BaseException:
        os.close(fd)
        raise


class Publisher:
    def __init__(self, path):
        self.parent = self.stage = None
        self.names = []
        self.stage_name = None
        try:
            self.parent, self.path = _open_directory(path)
            # Refuse collisions before workers; renameat2 checks again at publication.
            try:
                os.stat(OUTPUT_DIRECTORY, dir_fd=self.parent, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise FileExistsError
            stage_name = '.aiball3d-' + secrets.token_hex(16)
            os.mkdir(stage_name, 0o700, dir_fd=self.parent)
            self.stage_name = stage_name
            self.stage = os.open(self.stage_name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=self.parent)
            libc = ctypes.CDLL(None, use_errno=True)
            self.rename = libc.renameat2
            self.rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
            self.rename.restype = ctypes.c_int
        except (OSError, ValueError, TypeError, AttributeError):
            self.close()
            raise CaptureError('capture_output') from None

    def _copy(self, source, name):
        # Read bounded scratch output before creating the destination file.
        with open(source, 'rb') as src:
            data = src.read(MAX_OUTPUT_FILE + 1)
        if not data or len(data) > MAX_OUTPUT_FILE:
            raise ValueError
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=self.stage)
        self.names.append(name)
        with os.fdopen(fd, 'wb') as dst:
            dst.write(data)

    def publish(self, result):
        try:
            root = self.path / OUTPUT_DIRECTORY
            views = []
            for name, capture in result.views:
                # Only names chosen by the adapter, never packet identities.
                if name not in ('front', 'side', 'top', 'persp', 'perspective'):
                    raise ValueError
                filename = ('persp' if name == 'perspective' else name) + '.png'
                self._copy(capture.png_path, filename)
                views.append((name, replace(capture, png_path=root / filename)))
            masks = []
            for name, path in result.silhouette_paths:
                if name not in ('front', 'side', 'top', 'persp', 'perspective'):
                    raise ValueError
                filename = ('persp' if name == 'perspective' else name) + '-silhouette.png'
                self._copy(path, filename)
                masks.append((name, root / filename))
            sheet = None
            if result.contact_sheet_path is not None:
                self._copy(result.contact_sheet_path, 'contact-sheet.png')
                sheet = root / 'contact-sheet.png'
            published = replace(result, views=tuple(views), silhouette_paths=tuple(masks), contact_sheet_path=sheet)
            if self.rename(self.parent, os.fsencode(self.stage_name), self.parent,
                           os.fsencode(OUTPUT_DIRECTORY), 1) != 0:  # RENAME_NOREPLACE
                raise OSError(ctypes.get_errno(), 'publication failed')
            self.stage_name = None
            self.names.clear()
            return published
        except (OSError, ValueError, TypeError):
            raise CaptureError('capture_output') from None

    def close(self):
        if self.stage is not None:
            for name in self.names:
                try:
                    os.unlink(name, dir_fd=self.stage)
                except FileNotFoundError:
                    pass
            os.close(self.stage)
            self.stage = None
        if self.parent is not None:
            if self.stage_name is not None:
                try:
                    os.rmdir(self.stage_name, dir_fd=self.parent)
                except FileNotFoundError:
                    pass
            os.close(self.parent)
            self.parent = None
