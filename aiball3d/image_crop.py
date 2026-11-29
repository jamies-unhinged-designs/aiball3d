# SPDX-License-Identifier: GPL-3.0-or-later
"""Token-saving image cropping, coordinate overview, and sheet-splitting tools.

Pure Python standard library at import time. Supports metadata-only inspection
for PNG, JPEG, WebP, and BMP; native standard-library pixel decoding/encoding
for PNG and uncompressed 24/32-bit BMP; Blender ``imbuf`` decoding inside
Blender 5.2 LTS / 5.3 for PNG, JPEG, WebP, BMP, TIFF, TGA, and EXR; and an
optional Pillow fallback outside Blender when installed.

Coordinates use a top-left origin with right/bottom-exclusive pixel slices
``[x0, y0, x1, y1]`` (or normalized ``[0..1]`` fractions).
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import struct
import sys
import tempfile
import time
from uuid import uuid4
import zlib

SCHEMA = "aiball3d.image_crop"
SCHEMA_VERSION = 1

MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_PIXELS = 67_108_864
MAX_DIMENSION = 16_384
MAX_CROPS = 32
MAX_PANELS = 32
DEFAULT_OVERVIEW_MAX_DIM = 768
DEFAULT_TRIM_PAD = 8
DEFAULT_BG_TOLERANCE = 18

VALID_BACKENDS = ("auto", "stdlib", "imbuf", "pillow")
VALID_COORD_MODES = ("px", "norm")
VALID_SPLIT_MODES = ("auto", "grid")
VALID_COORD_LABELS = ("norm", "px", "none")

_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
_PNG_SIG = b"\x89PNG\r\n\x1a\n"
_ADAM7_PASSES = (
    (0, 0, 8, 8),
    (4, 0, 8, 8),
    (0, 4, 4, 8),
    (2, 0, 4, 4),
    (0, 2, 2, 4),
    (1, 0, 2, 2),
    (0, 1, 1, 2),
)
_PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
_PNG_DEPTHS = {
    0: (1, 2, 4, 8, 16),
    2: (8, 16),
    3: (1, 2, 4, 8),
    4: (8, 16),
    6: (8, 16),
}

_PANEL_COLORS = (
    (220, 60, 50),
    (36, 150, 210),
    (44, 165, 90),
    (225, 145, 25),
    (155, 85, 210),
    (20, 175, 165),
)

_FONT_3X5 = {
    " ": ("000", "000", "000", "000", "000"),
    "0": ("111", "101", "101", "101", "111"),
    "1": ("010", "110", "010", "010", "111"),
    "2": ("111", "001", "111", "100", "111"),
    "3": ("111", "001", "111", "001", "111"),
    "4": ("101", "101", "111", "001", "001"),
    "5": ("111", "100", "111", "001", "111"),
    "6": ("111", "100", "111", "101", "111"),
    "7": ("111", "001", "001", "010", "010"),
    "8": ("111", "101", "111", "101", "111"),
    "9": ("111", "101", "111", "001", "111"),
    ".": ("000", "000", "000", "000", "010"),
    "P": ("110", "101", "110", "100", "100"),
    "X": ("101", "101", "010", "101", "101"),
    "Y": ("101", "101", "010", "010", "010"),
}

_IMBUF_BOTTOM_UP: bool | None = None


class ImageCropError(ValueError):
    """Structured, bounded error for image cropping and sheet splitting."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)

    def report(self) -> dict:
        return {"ok": False, "code": self.code, "message": str(self)}


@dataclass(frozen=True)
class _Image:
    width: int
    height: int
    rows: list[bytes]
    format_name: str
    backend_used: str


def _check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() >= deadline:
        raise ImageCropError("budget_exceeded", "Image operation exceeded cooperative budget_s")


def _validate_budget(budget_s: float) -> float:
    if type(budget_s) not in (int, float) or not math.isfinite(budget_s) or not 0 < budget_s <= 120:
        raise ImageCropError("invalid_input", "budget_s must be a finite number in (0, 120]")
    return time.monotonic() + float(budget_s)


def _validate_backend(backend: str) -> str:
    if type(backend) is not str or backend not in VALID_BACKENDS:
        raise ImageCropError("invalid_input", f"backend must be one of {VALID_BACKENDS}")
    return backend


def _validate_source_path(image_path: str | Path) -> tuple[Path, int]:
    if type(image_path) is not str and not isinstance(image_path, Path):
        raise ImageCropError("invalid_input", "image_path must be a string or Path")
    raw = str(image_path)
    if not raw or "\0" in raw:
        raise ImageCropError("invalid_input", "image_path must be a nonempty path without NUL")
    try:
        resolved = Path(raw).expanduser().resolve()
        if not resolved.exists() or not resolved.is_file():
            raise ImageCropError("file_not_found", f"Image file not found: {raw}")
        size = resolved.stat().st_size
    except ImageCropError:
        raise
    except OSError as exc:
        raise ImageCropError("io_error", f"Cannot access image file: {exc}") from None
    if size <= 0:
        raise ImageCropError("decode_failed", "Image file is empty")
    if size > MAX_FILE_BYTES:
        raise ImageCropError("file_too_large", f"Image exceeds {MAX_FILE_BYTES} byte limit")
    return resolved, size


def _validate_out_dir(out_dir: str | Path) -> Path:
    if type(out_dir) is not str and not isinstance(out_dir, Path):
        raise ImageCropError("invalid_input", "out_dir must be a string or Path")
    raw = str(out_dir)
    if not raw or "\0" in raw:
        raise ImageCropError("invalid_input", "out_dir must be a nonempty path without NUL")
    try:
        root = Path(raw).expanduser().resolve()
    except OSError as exc:
        raise ImageCropError("invalid_input", f"Invalid out_dir: {exc}") from None
    pkg_root = Path(__file__).resolve().parents[1]
    if root == pkg_root or pkg_root in root.parents:
        raise ImageCropError("output_in_repo", "out_dir must be outside the repository/package root")
    if not root.exists() or not root.is_dir():
        raise ImageCropError("invalid_input", "out_dir must be an existing directory")
    return root


def _sanitize_stem(name: str, *, label: str = "name") -> str:
    if type(name) is not str or not _SAFE_NAME_RE.fullmatch(name):
        raise ImageCropError(
            "invalid_input",
            f"{label} must match ^[A-Za-z0-9][A-Za-z0-9_-]{{0,63}}$ (got {name!r})",
        )
    return name


def _sanitize_png_filename(filename: str) -> str:
    if (
        type(filename) is not str
        or not filename
        or len(filename) > 128
        or any(sep in filename for sep in ("/", "\\", "\0"))
        or filename in (".", "..")
        or not filename.lower().endswith(".png")
    ):
        raise ImageCropError("invalid_input", "filename must be a simple .png filename")
    stem = filename[:-4]
    _sanitize_stem(stem, label="filename")
    return filename


def _prepare_output_path(out_dir: Path, filename: str, src_path: Path, *, overwrite: bool) -> Path:
    out_path = out_dir / filename
    if out_path.is_symlink():
        raise ImageCropError("output_exists", f"Refusing symlink output path: {out_path}")
    try:
        if out_path.resolve() == src_path.resolve():
            raise ImageCropError("source_overwrite", "Output path must not overwrite source image")
    except OSError:
        pass
    if out_path.exists() and not overwrite:
        raise ImageCropError("output_exists", f"Output already exists: {out_path}")
    return out_path


def _write_png_file(out_path: Path, src_path: Path, payload: bytes, *, overwrite: bool) -> None:
    _prepare_output_path(out_path.parent, out_path.name, src_path, overwrite=overwrite)
    if not overwrite:
        try:
            fd = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            raise ImageCropError("output_exists", f"Output already exists: {out_path}") from None
        except OSError as exc:
            raise ImageCropError("io_error", f"Failed to create output file: {exc}") from None
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
        except OSError as exc:
            try:
                out_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise ImageCropError("io_error", f"Failed writing output file: {exc}") from None
        return

    fd, tmp_name = tempfile.mkstemp(prefix=".aiball-crop-", suffix=".tmp", dir=out_path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
        os.replace(tmp_path, out_path)
    except OSError as exc:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise ImageCropError("io_error", f"Failed replacing output file: {exc}") from None


def _validate_dimensions(width: int, height: int) -> tuple[int, int]:
    if width <= 0 or height <= 0:
        raise ImageCropError("decode_failed", "Image dimensions must be positive")
    if width > MAX_DIMENSION or height > MAX_DIMENSION or width * height > MAX_PIXELS:
        raise ImageCropError(
            "image_too_large",
            f"Image {width}x{height} exceeds max {MAX_DIMENSION}px edge or {MAX_PIXELS} pixels",
        )
    return int(width), int(height)


def _inspect_header(path: Path) -> tuple[str, int, int]:
    try:
        with path.open("rb") as handle:
            head = handle.read(512 * 1024)
    except OSError as exc:
        raise ImageCropError("io_error", f"Cannot read image header: {exc}") from None

    if len(head) >= 24 and head[:8] == _PNG_SIG:
        size, kind = struct.unpack_from(">I4s", head, 8)
        if kind != b"IHDR" or size != 13:
            raise ImageCropError("decode_failed", "Malformed PNG IHDR header")
        w, h = struct.unpack_from(">II", head, 16)
        return ("PNG",) + _validate_dimensions(w, h)

    if len(head) >= 4 and head[:2] == b"\xff\xd8":
        pos = 2
        n = len(head)
        while pos < n:
            while pos < n and head[pos] == 0xFF:
                pos += 1
            if pos >= n:
                break
            marker = head[pos]
            pos += 1
            if marker == 0x00 or marker == 0x01 or (0xD0 <= marker <= 0xD9):
                if marker == 0xD9:
                    break
                continue
            if pos + 2 > n:
                break
            seg_len = struct.unpack_from(">H", head, pos)[0]
            if seg_len < 2 or pos + seg_len > n:
                break
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                if seg_len < 7:
                    raise ImageCropError("decode_failed", "Malformed JPEG SOF segment")
                h, w = struct.unpack_from(">HH", head, pos + 3)
                return ("JPEG",) + _validate_dimensions(w, h)
            if marker == 0xDA:  # Start of Scan without SOF in first 512 KiB
                break
            pos += seg_len
        raise ImageCropError("decode_failed", "Could not locate JPEG frame dimensions")

    if len(head) >= 20 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        pos = 12
        n = len(head)
        while pos + 8 <= n:
            fourcc = head[pos : pos + 4]
            chunk_size = int.from_bytes(head[pos + 4 : pos + 8], "little")
            payload_start = pos + 8
            payload_end = payload_start + chunk_size
            if payload_end > n:
                break
            if fourcc == b"VP8X" and chunk_size >= 10:
                w = 1 + int.from_bytes(head[payload_start + 4 : payload_start + 7], "little")
                h = 1 + int.from_bytes(head[payload_start + 7 : payload_start + 10], "little")
                return ("WEBP",) + _validate_dimensions(w, h)
            if fourcc == b"VP8 " and chunk_size >= 10 and head[payload_start + 3 : payload_start + 6] == b"\x9d\x01\x2a":
                w = int.from_bytes(head[payload_start + 6 : payload_start + 8], "little") & 0x3FFF
                h = int.from_bytes(head[payload_start + 8 : payload_start + 10], "little") & 0x3FFF
                return ("WEBP",) + _validate_dimensions(w, h)
            if fourcc == b"VP8L" and chunk_size >= 5 and head[payload_start] == 0x2F:
                bits = int.from_bytes(head[payload_start + 1 : payload_start + 5], "little")
                w = (bits & 0x3FFF) + 1
                h = ((bits >> 14) & 0x3FFF) + 1
                return ("WEBP",) + _validate_dimensions(w, h)
            pos = payload_end + (chunk_size & 1)
        raise ImageCropError("decode_failed", "Malformed WebP header")

    if len(head) >= 26 and head[:2] == b"BM":
        dib_size = int.from_bytes(head[14:18], "little")
        if dib_size == 12 and len(head) >= 26:
            w, h = struct.unpack_from("<HH", head, 18)
            return ("BMP",) + _validate_dimensions(w, h)
        if dib_size >= 40 and len(head) >= 26:
            w, h = struct.unpack_from("<ii", head, 18)
            return ("BMP",) + _validate_dimensions(w, abs(h))
        raise ImageCropError("decode_failed", "Unsupported BMP DIB header")

    raise ImageCropError("unsupported_format", "Unrecognized or unsupported image format")


def estimate_vision_tokens(width: int, height: int) -> dict:
    """Estimate vision-token footprint under patch-area and 512 px tile formulas."""
    if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
        raise ImageCropError("invalid_input", "width and height must be positive integers")

    patch28 = math.ceil(width / 28) * math.ceil(height / 28)

    tw, th = float(width), float(height)
    if max(tw, th) > 2048:
        scale = 2048.0 / max(tw, th)
        tw *= scale
        th *= scale
    if min(tw, th) > 768:
        scale = 768.0 / min(tw, th)
        tw *= scale
        th *= scale
    tiles = math.ceil(tw / 512.0) * math.ceil(th / 512.0)
    tile512_high = 85 + 170 * tiles

    return {
        "pixels": width * height,
        "patch28": patch28,
        "tile512_high": tile512_high,
    }


def _unfilter_scanline(method: int, row: bytearray, prev: bytearray, bpp: int) -> None:
    n = len(row)
    if method == 0:
        return
    if method == 1:
        for i in range(bpp, n):
            row[i] = (row[i] + row[i - bpp]) & 0xFF
        return
    if method == 2:
        for i in range(n):
            row[i] = (row[i] + prev[i]) & 0xFF
        return
    if method == 3:
        for i in range(bpp):
            row[i] = (row[i] + (prev[i] >> 1)) & 0xFF
        for i in range(bpp, n):
            row[i] = (row[i] + ((row[i - bpp] + prev[i]) >> 1)) & 0xFF
        return
    if method == 4:
        for i in range(bpp):
            row[i] = (row[i] + prev[i]) & 0xFF
        for i in range(bpp, n):
            a = row[i - bpp]
            b = prev[i]
            c = prev[i - bpp]
            p = a + b - c
            pa = abs(p - a)
            pb = abs(p - b)
            pc = abs(p - c)
            pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
            row[i] = (row[i] + pred) & 0xFF
        return
    raise ImageCropError("decode_failed", f"Invalid PNG scanline filter method {method}")


def _row_to_rgba8(
    row: bytearray,
    width: int,
    color_type: int,
    bit_depth: int,
    palette: list[tuple[int, int, int, int]] | None,
    trns_gray: int | None,
    trns_rgb: tuple[int, int, int] | None,
) -> bytes:
    # Fast paths for common 8-bit and 16-bit formats.
    if color_type == 6 and bit_depth == 8:
        return bytes(row)

    if color_type == 2 and bit_depth == 8 and trns_rgb is None:
        out = bytearray(width * 4)
        out[0::4] = row[0::3]
        out[1::4] = row[1::3]
        out[2::4] = row[2::3]
        out[3::4] = b"\xff" * width
        return bytes(out)

    if color_type == 0 and bit_depth == 8 and trns_gray is None:
        out = bytearray(width * 4)
        out[0::4] = row
        out[1::4] = row
        out[2::4] = row
        out[3::4] = b"\xff" * width
        return bytes(out)

    if color_type == 4 and bit_depth == 8:
        out = bytearray(width * 4)
        lum = row[0::2]
        out[0::4] = lum
        out[1::4] = lum
        out[2::4] = lum
        out[3::4] = row[1::2]
        return bytes(out)

    if color_type == 6 and bit_depth == 16:
        out = bytearray(width * 4)
        out[0::4] = row[0::8]
        out[1::4] = row[2::8]
        out[2::4] = row[4::8]
        out[3::4] = row[6::8]
        return bytes(out)

    if color_type == 2 and bit_depth == 16 and trns_rgb is None:
        out = bytearray(width * 4)
        out[0::4] = row[0::6]
        out[1::4] = row[2::6]
        out[2::4] = row[4::6]
        out[3::4] = b"\xff" * width
        return bytes(out)

    out = bytearray(width * 4)
    if color_type == 3:
        assert palette is not None
        pal_len = len(palette)
        if bit_depth == 8:
            for x in range(width):
                idx = row[x]
                if idx >= pal_len:
                    raise ImageCropError("decode_failed", "PNG palette index out of range")
                r, g, b, a = palette[idx]
                o = x * 4
                out[o], out[o + 1], out[o + 2], out[o + 3] = r, g, b, a
        else:
            mask = (1 << bit_depth) - 1
            ppb = 8 // bit_depth
            for x in range(width):
                byte_val = row[x // ppb]
                shift = 8 - bit_depth * ((x % ppb) + 1)
                idx = (byte_val >> shift) & mask
                if idx >= pal_len:
                    raise ImageCropError("decode_failed", "PNG palette index out of range")
                r, g, b, a = palette[idx]
                o = x * 4
                out[o], out[o + 1], out[o + 2], out[o + 3] = r, g, b, a
        return bytes(out)

    if color_type == 0:
        if bit_depth == 16:
            for x in range(width):
                raw_v = (row[x * 2] << 8) | row[x * 2 + 1]
                v = row[x * 2]
                a = 0 if (trns_gray is not None and raw_v == trns_gray) else 255
                o = x * 4
                out[o] = out[o + 1] = out[o + 2] = v
                out[o + 3] = a
        elif bit_depth == 8:
            for x in range(width):
                v = row[x]
                a = 0 if (trns_gray is not None and v == trns_gray) else 255
                o = x * 4
                out[o] = out[o + 1] = out[o + 2] = v
                out[o + 3] = a
        else:
            mask = (1 << bit_depth) - 1
            ppb = 8 // bit_depth
            for x in range(width):
                byte_val = row[x // ppb]
                shift = 8 - bit_depth * ((x % ppb) + 1)
                sample = (byte_val >> shift) & mask
                v = (sample * 255) // mask
                a = 0 if (trns_gray is not None and sample == trns_gray) else 255
                o = x * 4
                out[o] = out[o + 1] = out[o + 2] = v
                out[o + 3] = a
        return bytes(out)

    if color_type == 2:
        # 8-bit or 16-bit RGB with tRNS key color
        if bit_depth == 8:
            assert trns_rgb is not None
            tr, tg, tb = trns_rgb
            for x in range(width):
                s = x * 3
                r, g, b = row[s], row[s + 1], row[s + 2]
                o = x * 4
                out[o], out[o + 1], out[o + 2] = r, g, b
                out[o + 3] = 0 if (r == tr and g == tg and b == tb) else 255
        else:
            assert trns_rgb is not None
            tr, tg, tb = trns_rgb
            for x in range(width):
                s = x * 6
                rw = (row[s] << 8) | row[s + 1]
                gw = (row[s + 2] << 8) | row[s + 3]
                bw = (row[s + 4] << 8) | row[s + 5]
                o = x * 4
                out[o], out[o + 1], out[o + 2] = row[s], row[s + 2], row[s + 4]
                out[o + 3] = 0 if (rw == tr and gw == tg and bw == tb) else 255
        return bytes(out)

    if color_type == 4 and bit_depth == 16:
        out = bytearray(width * 4)
        v = row[0::4]
        out[0::4] = v
        out[1::4] = v
        out[2::4] = v
        out[3::4] = row[2::4]
        return bytes(out)

    raise ImageCropError("decode_failed", f"Unsupported PNG color_type={color_type} bit_depth={bit_depth}")


def _decode_png_bytes(data: bytes, *, backend_used: str = "stdlib", deadline: float | None = None) -> _Image:
    if len(data) < 8 or data[:8] != _PNG_SIG:
        raise ImageCropError("decode_failed", "Invalid PNG signature")
    pos = 8
    n = len(data)
    header: tuple[int, int, int, int, int, int, int] | None = None
    ended = False
    idat_done = False
    compressed = bytearray()
    plte_raw: bytes | None = None
    trns_raw: bytes | None = None

    while pos < n:
        if pos + 12 > n:
            raise ImageCropError("decode_failed", "Truncated PNG chunk")
        size, kind = struct.unpack_from(">I4s", data, pos)
        end = pos + 12 + size
        if end > n:
            raise ImageCropError("decode_failed", "Truncated PNG chunk payload")
        payload = data[pos + 8 : end - 4]
        crc = struct.unpack_from(">I", data, end - 4)[0]
        if (zlib.crc32(kind + payload) & 0xFFFFFFFF) != crc:
            raise ImageCropError("decode_failed", f"PNG CRC mismatch in {kind!r}")

        if header is None:
            if kind != b"IHDR" or size != 13:
                raise ImageCropError("decode_failed", "PNG must start with valid IHDR")
            header = struct.unpack(">IIBBBBB", payload)
            w, h, bit_depth, color_type, comp, filt, interlace = header
            _validate_dimensions(w, h)
            if comp != 0 or filt != 0 or interlace not in (0, 1):
                raise ImageCropError("decode_failed", "Unsupported PNG compression/filter/interlace")
            if color_type not in _PNG_DEPTHS or bit_depth not in _PNG_DEPTHS[color_type]:
                raise ImageCropError("decode_failed", "Unsupported PNG color type or bit depth")
        elif kind == b"IDAT":
            if idat_done:
                raise ImageCropError("decode_failed", "Non-contiguous PNG IDAT chunks")
            compressed.extend(payload)
        elif kind == b"PLTE":
            if compressed or plte_raw is not None or size == 0 or size % 3 != 0 or size > 768:
                raise ImageCropError("decode_failed", "Invalid PNG PLTE chunk")
            plte_raw = payload
        elif kind == b"tRNS":
            if compressed or trns_raw is not None:
                raise ImageCropError("decode_failed", "Invalid PNG tRNS chunk")
            trns_raw = payload
        elif kind == b"IEND":
            if size != 0 or not compressed or end != n:
                raise ImageCropError("decode_failed", "Malformed PNG IEND chunk")
            ended = True
        else:
            if kind == b"IHDR" or not (kind[0] & 32):
                raise ImageCropError("decode_failed", f"Unsupported critical PNG chunk {kind!r}")
            if compressed:
                idat_done = True
        pos = end

    if header is None or not ended:
        raise ImageCropError("decode_failed", "Incomplete PNG stream")
    w, h, bit_depth, color_type, _, _, interlace = header

    palette: list[tuple[int, int, int, int]] | None = None
    trns_gray: int | None = None
    trns_rgb: tuple[int, int, int] | None = None
    if color_type == 3:
        if plte_raw is None:
            raise ImageCropError("decode_failed", "Indexed PNG missing PLTE chunk")
        num_pal = len(plte_raw) // 3
        alphas = trns_raw if trns_raw is not None else b""
        if len(alphas) > num_pal:
            raise ImageCropError("decode_failed", "PNG tRNS exceeds palette size")
        palette = [
            (
                plte_raw[i * 3],
                plte_raw[i * 3 + 1],
                plte_raw[i * 3 + 2],
                alphas[i] if i < len(alphas) else 255,
            )
            for i in range(num_pal)
        ]
    elif trns_raw is not None:
        if color_type == 0:
            if len(trns_raw) != 2:
                raise ImageCropError("decode_failed", "Invalid grayscale PNG tRNS length")
            trns_gray = struct.unpack(">H", trns_raw)[0]
        elif color_type == 2:
            if len(trns_raw) != 6:
                raise ImageCropError("decode_failed", "Invalid RGB PNG tRNS length")
            trns_rgb = struct.unpack(">HHH", trns_raw)

    channels = _PNG_CHANNELS[color_type]
    bpp = max(1, (channels * bit_depth + 7) // 8)
    passes = _ADAM7_PASSES if interlace == 1 else ((0, 0, 1, 1),)
    pass_specs: list[tuple[int, int, int, int, int, int, int]] = []
    expected_raw = 0
    for x0, y0, xstep, ystep in passes:
        pw = ((w - x0 + xstep - 1) // xstep) if w > x0 else 0
        ph = ((h - y0 + ystep - 1) // ystep) if h > y0 else 0
        if pw <= 0 or ph <= 0:
            continue
        stride = (pw * channels * bit_depth + 7) // 8
        pass_specs.append((x0, y0, xstep, ystep, pw, ph, stride))
        expected_raw += ph * (1 + stride)

    try:
        dec = zlib.decompressobj()
        raw = dec.decompress(bytes(compressed), expected_raw + 1)
    except zlib.error as exc:
        raise ImageCropError("decode_failed", f"PNG zlib error: {exc}") from None
    if len(raw) != expected_raw or not dec.eof or dec.unused_data or dec.unconsumed_tail:
        raise ImageCropError("decode_failed", "Corrupt or oversized PNG compressed stream")

    if interlace == 0:
        _, _, _, _, _, ph, stride = pass_specs[0]
        prev = bytearray(stride)
        rows: list[bytes] = []
        offset = 0
        for y in range(ph):
            if (y & 127) == 0:
                _check_deadline(deadline)
            method = raw[offset]
            cur = bytearray(raw[offset + 1 : offset + 1 + stride])
            offset += 1 + stride
            _unfilter_scanline(method, cur, prev, bpp)
            rows.append(_row_to_rgba8(cur, w, color_type, bit_depth, palette, trns_gray, trns_rgb))
            prev = cur
        return _Image(w, h, rows, "PNG", backend_used)

    out_rows = [bytearray(w * 4) for _ in range(h)]
    offset = 0
    for x0, y0, xstep, ystep, pw, ph, stride in pass_specs:
        prev = bytearray(stride)
        for py in range(ph):
            if (py & 63) == 0:
                _check_deadline(deadline)
            method = raw[offset]
            cur = bytearray(raw[offset + 1 : offset + 1 + stride])
            offset += 1 + stride
            _unfilter_scanline(method, cur, prev, bpp)
            rgba_line = _row_to_rgba8(cur, pw, color_type, bit_depth, palette, trns_gray, trns_rgb)
            dst_row = out_rows[y0 + py * ystep]
            for px in range(pw):
                so = px * 4
                do = (x0 + px * xstep) * 4
                dst_row[do : do + 4] = rgba_line[so : so + 4]
            prev = cur
    return _Image(w, h, [bytes(r) for r in out_rows], "PNG", backend_used)


def _decode_bmp_bytes(data: bytes, *, backend_used: str = "stdlib") -> _Image:
    if len(data) < 26 or data[:2] != b"BM":
        raise ImageCropError("decode_failed", "Invalid BMP signature")
    pixel_offset = struct.unpack_from("<I", data, 10)[0]
    dib_size = struct.unpack_from("<I", data, 14)[0]
    if dib_size == 12:
        w, raw_h, planes, bpp = struct.unpack_from("<HHHH", data, 18)
        compression = 0
        top_down = False
    elif dib_size >= 40 and len(data) >= 14 + dib_size:
        w, raw_h, planes, bpp, compression = struct.unpack_from("<iiHHI", data, 18)
        top_down = raw_h < 0
        raw_h = abs(raw_h)
    else:
        raise ImageCropError("decode_failed", "Unsupported BMP DIB header")
    if planes != 1 or compression != 0 or bpp not in (24, 32):
        raise ImageCropError("unsupported_format", "Only uncompressed 24/32-bit BMP is supported")
    w, h = _validate_dimensions(w, raw_h)
    row_stride = ((w * bpp + 31) // 32) * 4
    if pixel_offset + row_stride * h > len(data):
        raise ImageCropError("decode_failed", "Truncated BMP pixel payload")

    rows: list[bytes] = [b""] * h
    opaque = b"\xff" * w
    for y in range(h):
        src_start = pixel_offset + y * row_stride
        src_row = data[src_start : src_start + w * (bpp // 8)]
        out = bytearray(w * 4)
        if bpp == 24:
            out[0::4] = src_row[2::3]
            out[1::4] = src_row[1::3]
            out[2::4] = src_row[0::3]
            out[3::4] = opaque
        else:
            out[0::4] = src_row[2::4]
            out[1::4] = src_row[1::4]
            out[2::4] = src_row[0::4]
            out[3::4] = src_row[3::4]
        dst_y = y if top_down else (h - 1 - y)
        rows[dst_y] = bytes(out)
    return _Image(w, h, rows, "BMP", backend_used)


def _encode_png_rgba(width: int, height: int, rows: list[bytes]) -> bytes:
    if width <= 0 or height <= 0 or len(rows) != height:
        raise ImageCropError("decode_failed", "Invalid row buffer for PNG encoding")
    opaque_alpha = b"\xff" * width
    all_opaque = all(row[3::4] == opaque_alpha for row in rows)
    if all_opaque:
        color_type = 2
        raw_parts: list[bytes] = []
        for row in rows:
            rgb = bytearray(width * 3)
            rgb[0::3] = row[0::4]
            rgb[1::3] = row[1::4]
            rgb[2::3] = row[2::4]
            raw_parts.append(b"\x00" + bytes(rgb))
        raw = b"".join(raw_parts)
    else:
        color_type = 6
        raw = b"".join(b"\x00" + row for row in rows)

    def chunk(kind: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    idat = zlib.compress(raw, level=6)
    return _PNG_SIG + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _calibrate_imbuf_orientation(imbuf_mod) -> bool:
    global _IMBUF_BOTTOM_UP
    if _IMBUF_BOTTOM_UP is not None:
        return _IMBUF_BOTTOM_UP
    # 1x2 PNG: top row RED (255,0,0,255), bottom row BLUE (0,0,255,255)
    cal_rows = [b"\xff\x00\x00\xff", b"\x00\x00\xff\xff"]
    cal_png = _encode_png_rgba(1, 2, cal_rows)
    ibuf = None
    try:
        if hasattr(imbuf_mod, "load_from_buffer"):
            ibuf = imbuf_mod.load_from_buffer(cal_png)
        else:
            with tempfile.TemporaryDirectory(prefix="aiball-imbuf-cal-") as tmp:
                p = Path(tmp) / "cal.png"
                p.write_bytes(cal_png)
                ibuf = imbuf_mod.load(str(p))
        if ibuf is not None and hasattr(ibuf, "with_buffer"):
            with ibuf.with_buffer(write=False) as mv:
                if mv.ndim == 3 and mv.shape[:2] == (2, 1):
                    r0, _, b0 = mv[0, 0, 0], mv[0, 0, 1], mv[0, 0, 2]
                    _IMBUF_BOTTOM_UP = bool(b0 > r0)
                    return _IMBUF_BOTTOM_UP
    except Exception:
        pass
    finally:
        if ibuf is not None:
            try:
                ibuf.free()
            except Exception:
                pass
    _IMBUF_BOTTOM_UP = True
    return True


def _decode_with_imbuf(path: Path, fmt: str, *, deadline: float | None = None) -> _Image:
    import imbuf as imbuf_mod  # lazy import inside Blender runtime

    bottom_up = _calibrate_imbuf_orientation(imbuf_mod)
    ibuf = None
    try:
        ibuf = imbuf_mod.load(str(path))
        if ibuf is None:
            raise ImageCropError("decode_failed", f"imbuf failed to load {path.name}")
        w, h = _validate_dimensions(int(ibuf.size[0]), int(ibuf.size[1]))
        _check_deadline(deadline)
        if hasattr(ibuf, "with_buffer"):
            try:
                with ibuf.with_buffer(write=False) as mv:
                    if mv.ndim == 3 and mv.shape[0] == h and mv.shape[1] == w and mv.shape[2] in (3, 4) and mv.format == "B":
                        ch = mv.shape[2]
                        raw = mv.tobytes()
                        stride = w * ch
                        rows = [raw[y * stride : (y + 1) * stride] for y in range(h)]
                        if bottom_up:
                            rows.reverse()
                        if ch == 3:
                            opaque = b"\xff" * w
                            rgba_rows: list[bytes] = []
                            for r in rows:
                                out = bytearray(w * 4)
                                out[0::4] = r[0::3]
                                out[1::4] = r[1::3]
                                out[2::4] = r[2::3]
                                out[3::4] = opaque
                                rgba_rows.append(bytes(out))
                            rows = rgba_rows
                        return _Image(w, h, rows, fmt, "imbuf")
            except (BufferError, AttributeError, ValueError, TypeError):
                pass

        # Fallback for float/16-bit buffers: round-trip through ImBuf PNG write.
        copy_buf = ibuf.copy()
        try:
            copy_buf.file_type = "PNG"
            with tempfile.TemporaryDirectory(prefix="aiball-imbuf-") as tmp:
                tmp_png = Path(tmp) / "tmp.png"
                imbuf_mod.write(copy_buf, filepath=str(tmp_png))
                img = _decode_png_bytes(tmp_png.read_bytes(), backend_used="imbuf", deadline=deadline)
                return _Image(img.width, img.height, img.rows, fmt, "imbuf")
        finally:
            try:
                copy_buf.free()
            except Exception:
                pass
    except ImageCropError:
        raise
    except Exception as exc:
        raise ImageCropError("decode_failed", f"imbuf decode error: {exc}") from None
    finally:
        if ibuf is not None:
            try:
                ibuf.free()
            except Exception:
                pass


def _decode_with_pillow(path: Path, fmt: str) -> _Image:
    from PIL import Image, ImageOps  # optional fallback only

    try:
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im)
            w, h = _validate_dimensions(*im.size)
            rgba = im.convert("RGBA")
            raw = rgba.tobytes()
    except ImageCropError:
        raise
    except Exception as exc:
        raise ImageCropError("decode_failed", f"Pillow decode error: {exc}") from None
    stride = w * 4
    rows = [raw[y * stride : (y + 1) * stride] for y in range(h)]
    return _Image(w, h, rows, fmt, "pillow")


def _load_image(path: Path, *, backend: str = "auto", deadline: float | None = None) -> _Image:
    _validate_backend(backend)
    fmt, _, _ = _inspect_header(path)
    _check_deadline(deadline)

    if backend == "imbuf":
        try:
            import imbuf as _  # noqa: F401
        except ImportError:
            raise ImageCropError("unsupported_format", "Blender imbuf backend is not available") from None
        return _decode_with_imbuf(path, fmt, deadline=deadline)

    if backend == "pillow":
        try:
            import PIL.Image as _  # noqa: F401
        except ImportError:
            raise ImageCropError("unsupported_format", "Pillow backend is not installed") from None
        return _decode_with_pillow(path, fmt)

    if backend == "stdlib":
        data = path.read_bytes()
        if fmt == "PNG":
            return _decode_png_bytes(data, backend_used="stdlib", deadline=deadline)
        if fmt == "BMP":
            return _decode_bmp_bytes(data, backend_used="stdlib")
        raise ImageCropError(
            "unsupported_format",
            f"Format '{fmt}' is not supported by pure-stdlib backend; use PNG/BMP, Blender imbuf, or Pillow",
        )

    # backend == "auto"
    try:
        import imbuf as _  # noqa: F401
        return _decode_with_imbuf(path, fmt, deadline=deadline)
    except ImportError:
        pass

    try:
        import PIL.Image as _  # noqa: F401
        return _decode_with_pillow(path, fmt)
    except ImportError:
        pass

    if fmt == "PNG":
        return _decode_png_bytes(path.read_bytes(), backend_used="stdlib", deadline=deadline)
    if fmt == "BMP":
        return _decode_bmp_bytes(path.read_bytes(), backend_used="stdlib")
    raise ImageCropError(
        "unsupported_format",
        f"Format '{fmt}' requires running inside Blender (imbuf) or an environment with Pillow; "
        "PNG and 24/32-bit BMP work natively with the standard library.",
    )


def _crop_pixels(img: _Image, box: tuple[int, int, int, int]) -> _Image:
    x0, y0, x1, y1 = box
    cw = x1 - x0
    ch = y1 - y0
    start = x0 * 4
    end = x1 * 4
    rows = [img.rows[y][start:end] for y in range(y0, y1)]
    return _Image(cw, ch, rows, "PNG", img.backend_used)


def _resize_image(img: _Image, out_w: int, out_h: int, *, deadline: float | None = None) -> _Image:
    if out_w == img.width and out_h == img.height:
        return img
    sw, sh = img.width, img.height
    src_rows = img.rows

    # Fast single-pass separable 2x2-max area/box downsampler (checks deadline every 64 rows).
    x_ranges: list[tuple[int, int]] = []
    for ox in range(out_w):
        sx0 = min(sw - 1, (ox * sw) // out_w)
        sx1 = max(sx0 + 1, min(sw, ((ox + 1) * sw + out_w - 1) // out_w))
        if sx1 - sx0 > 3:
            # Sample 3 evenly spaced taps across wide bins to preserve thin lines cleanly
            x_ranges.append((sx0 * 4, ((sx0 + sx1) // 2) * 4, (sx1 - 1) * 4))  # type: ignore[arg-type]
        elif sx1 - sx0 == 3:
            x_ranges.append((sx0 * 4, (sx0 + 1) * 4, (sx0 + 2) * 4))  # type: ignore[arg-type]
        elif sx1 - sx0 == 2:
            x_ranges.append((sx0 * 4, (sx0 + 1) * 4))
        else:
            x_ranges.append((sx0 * 4,))

    out_rows: list[bytes] = []
    out_stride = out_w * 4
    for oy in range(out_h):
        if (oy & 63) == 0:
            _check_deadline(deadline)
        sy0 = min(sh - 1, (oy * sh) // out_h)
        sy1 = max(sy0 + 1, min(sh, ((oy + 1) * sh + out_h - 1) // out_h))
        if sy1 - sy0 > 3:
            y_taps = (sy0, (sy0 + sy1) // 2, sy1 - 1)
        else:
            y_taps = tuple(range(sy0, sy1))

        row_buf = bytearray(out_stride)
        n_y = len(y_taps)
        if n_y == 1:
            srow = src_rows[y_taps[0]]
            for ox, x_taps in enumerate(x_ranges):
                do = ox * 4
                if len(x_taps) == 1:
                    so = x_taps[0]
                    row_buf[do : do + 4] = srow[so : so + 4]
                elif len(x_taps) == 2:
                    a, b = x_taps
                    row_buf[do] = (srow[a] + srow[b]) >> 1
                    row_buf[do + 1] = (srow[a + 1] + srow[b + 1]) >> 1
                    row_buf[do + 2] = (srow[a + 2] + srow[b + 2]) >> 1
                    row_buf[do + 3] = (srow[a + 3] + srow[b + 3]) >> 1
                else:
                    a, b, c = x_taps
                    row_buf[do] = (srow[a] + srow[b] + srow[c]) // 3
                    row_buf[do + 1] = (srow[a + 1] + srow[b + 1] + srow[c + 1]) // 3
                    row_buf[do + 2] = (srow[a + 2] + srow[b + 2] + srow[c + 2]) // 3
                    row_buf[do + 3] = (srow[a + 3] + srow[b + 3] + srow[c + 3]) // 3
        elif n_y == 2:
            r0, r1 = src_rows[y_taps[0]], src_rows[y_taps[1]]
            for ox, x_taps in enumerate(x_ranges):
                do = ox * 4
                if len(x_taps) == 1:
                    so = x_taps[0]
                    row_buf[do] = (r0[so] + r1[so]) >> 1
                    row_buf[do + 1] = (r0[so + 1] + r1[so + 1]) >> 1
                    row_buf[do + 2] = (r0[so + 2] + r1[so + 2]) >> 1
                    row_buf[do + 3] = (r0[so + 3] + r1[so + 3]) >> 1
                elif len(x_taps) == 2:
                    a, b = x_taps
                    row_buf[do] = (r0[a] + r0[b] + r1[a] + r1[b]) >> 2
                    row_buf[do + 1] = (r0[a + 1] + r0[b + 1] + r1[a + 1] + r1[b + 1]) >> 2
                    row_buf[do + 2] = (r0[a + 2] + r0[b + 2] + r1[a + 2] + r1[b + 2]) >> 2
                    row_buf[do + 3] = (r0[a + 3] + r0[b + 3] + r1[a + 3] + r1[b + 3]) >> 2
                else:
                    a, b, c = x_taps
                    row_buf[do] = (r0[a] + r0[b] + r0[c] + r1[a] + r1[b] + r1[c]) // 6
                    row_buf[do + 1] = (r0[a + 1] + r0[b + 1] + r0[c + 1] + r1[a + 1] + r1[b + 1] + r1[c + 1]) // 6
                    row_buf[do + 2] = (r0[a + 2] + r0[b + 2] + r0[c + 2] + r1[a + 2] + r1[b + 2] + r1[c + 2]) // 6
                    row_buf[do + 3] = (r0[a + 3] + r0[b + 3] + r0[c + 3] + r1[a + 3] + r1[b + 3] + r1[c + 3]) // 6
        else:
            r0, r1, r2 = src_rows[y_taps[0]], src_rows[y_taps[1]], src_rows[y_taps[2]]
            for ox, x_taps in enumerate(x_ranges):
                do = ox * 4
                sr = sg = sb = sa = 0
                for so in x_taps:
                    sr += r0[so] + r1[so] + r2[so]
                    sg += r0[so + 1] + r1[so + 1] + r2[so + 1]
                    sb += r0[so + 2] + r1[so + 2] + r2[so + 2]
                    sa += r0[so + 3] + r1[so + 3] + r2[so + 3]
                cnt = 3 * len(x_taps)
                row_buf[do] = sr // cnt
                row_buf[do + 1] = sg // cnt
                row_buf[do + 2] = sb // cnt
                row_buf[do + 3] = sa // cnt
        out_rows.append(bytes(row_buf))
    return _Image(out_w, out_h, out_rows, "PNG", img.backend_used)


def _target_dims_for_max_dim(w: int, h: int, max_dim: int | None) -> tuple[int, int]:
    if max_dim is None or max(w, h) <= max_dim:
        return w, h
    if w >= h:
        return max_dim, max(1, round(h * max_dim / w))
    return max(1, round(w * max_dim / h)), max_dim


def _median_rgb(samples: list[tuple[int, int, int]]) -> tuple[int, int, int]:
    rs = sorted(p[0] for p in samples)
    gs = sorted(p[1] for p in samples)
    bs = sorted(p[2] for p in samples)
    mid = len(samples) // 2
    return (rs[mid], gs[mid], bs[mid])


@dataclass(frozen=True)
class _BgModel:
    uniform: bool
    transparent: bool
    global_med: tuple[int, int, int]
    top_med: tuple[int, int, int]
    bot_med: tuple[int, int, int]
    left_med: tuple[int, int, int]
    right_med: tuple[int, int, int]
    use_gradient: bool
    tolerance: int

    def is_fg(self, r: int, g: int, b: int, a: int, fx: float, fy: float) -> bool:
        if self.transparent:
            return a >= 16
        if self.use_gradient:
            vy_r = self.top_med[0] * (1.0 - fy) + self.bot_med[0] * fy
            vy_g = self.top_med[1] * (1.0 - fy) + self.bot_med[1] * fy
            vy_b = self.top_med[2] * (1.0 - fy) + self.bot_med[2] * fy
            hx_r = self.left_med[0] * (1.0 - fx) + self.right_med[0] * fx
            hx_g = self.left_med[1] * (1.0 - fx) + self.right_med[1] * fx
            hx_b = self.left_med[2] * (1.0 - fx) + self.right_med[2] * fx
            er = int(0.5 * (vy_r + hx_r))
            eg = int(0.5 * (vy_g + hx_g))
            eb = int(0.5 * (vy_b + hx_b))
        else:
            er, eg, eb = self.global_med
        tol = self.tolerance
        return abs(r - er) > tol or abs(g - eg) > tol or abs(b - eb) > tol


def _estimate_bg_model(img: _Image, *, bg_tolerance: int = DEFAULT_BG_TOLERANCE) -> _BgModel:
    w, h = img.width, img.height
    step_x = max(1, w // 128)
    step_y = max(1, h // 128)
    top_row = img.rows[0]
    bot_row = img.rows[h - 1]

    top_samples: list[tuple[int, int, int]] = []
    bot_samples: list[tuple[int, int, int]] = []
    left_samples: list[tuple[int, int, int]] = []
    right_samples: list[tuple[int, int, int]] = []
    alphas: list[int] = []

    for x in range(0, w, step_x):
        o = x * 4
        top_samples.append((top_row[o], top_row[o + 1], top_row[o + 2]))
        bot_samples.append((bot_row[o], bot_row[o + 1], bot_row[o + 2]))
        alphas.append(top_row[o + 3])
        alphas.append(bot_row[o + 3])
    ro = (w - 1) * 4
    for y in range(0, h, step_y):
        row = img.rows[y]
        left_samples.append((row[0], row[1], row[2]))
        right_samples.append((row[ro], row[ro + 1], row[ro + 2]))
        alphas.append(row[3])
        alphas.append(row[ro + 3])

    transparent_ratio = sum(1 for a in alphas if a < 16) / max(1, len(alphas))
    if transparent_ratio >= 0.25:
        return _BgModel(
            uniform=True,
            transparent=True,
            global_med=(0, 0, 0),
            top_med=(0, 0, 0),
            bot_med=(0, 0, 0),
            left_med=(0, 0, 0),
            right_med=(0, 0, 0),
            use_gradient=False,
            tolerance=bg_tolerance,
        )

    all_samples = top_samples + bot_samples + left_samples + right_samples
    lums = sorted((299 * p[0] + 587 * p[1] + 114 * p[2]) // 1000 for p in all_samples)
    iqr = lums[(len(lums) * 3) // 4] - lums[len(lums) // 4]
    uniform = iqr <= 40

    top_med = _median_rgb(top_samples)
    bot_med = _median_rgb(bot_samples)
    left_med = _median_rgb(left_samples)
    right_med = _median_rgb(right_samples)
    global_med = _median_rgb(all_samples)
    grad_span = max(
        abs(top_med[0] - bot_med[0]),
        abs(top_med[1] - bot_med[1]),
        abs(top_med[2] - bot_med[2]),
        abs(left_med[0] - right_med[0]),
        abs(left_med[1] - right_med[1]),
        abs(left_med[2] - right_med[2]),
    )
    use_gradient = uniform and 4 < grad_span <= 70
    return _BgModel(
        uniform=uniform,
        transparent=False,
        global_med=global_med,
        top_med=top_med,
        bot_med=bot_med,
        left_med=left_med,
        right_med=right_med,
        use_gradient=use_gradient,
        tolerance=bg_tolerance,
    )


def _build_fg_grid(
    img: _Image,
    bg_model: _BgModel,
    *,
    box: tuple[int, int, int, int] | None = None,
    max_analysis_dim: int = 320,
    deadline: float | None = None,
) -> tuple[int, int, list[bytearray]]:
    """Build compact binary foreground grid covering `box` using full-image `bg_model`."""
    bx0, by0, bx1, by1 = box if box is not None else (0, 0, img.width, img.height)
    cw, ch = bx1 - bx0, by1 - by0
    aw, ah = _target_dims_for_max_dim(cw, ch, max_analysis_dim)

    x_taps: list[tuple[int, ...]] = []
    for ax in range(aw):
        sx0 = bx0 + min(cw - 1, (ax * cw) // aw)
        sx1 = bx0 + max((ax * cw) // aw + 1, min(cw, ((ax + 1) * cw + aw - 1) // aw))
        if sx1 - sx0 == 1:
            x_taps.append((sx0,))
        elif sx1 - sx0 == 2:
            x_taps.append((sx0, sx1 - 1))
        else:
            x_taps.append((sx0, (sx0 + sx1) // 2, sx1 - 1))

    y_taps_list: list[tuple[int, ...]] = []
    for ay in range(ah):
        sy0 = by0 + min(ch - 1, (ay * ch) // ah)
        sy1 = by0 + max((ay * ch) // ah + 1, min(ch, ((ay + 1) * ch + ah - 1) // ah))
        if sy1 - sy0 == 1:
            y_taps_list.append((sy0,))
        elif sy1 - sy0 == 2:
            y_taps_list.append((sy0, sy1 - 1))
        else:
            y_taps_list.append((sy0, (sy0 + sy1) // 2, sy1 - 1))

    src_rows = img.rows
    denom_x = max(1, img.width - 1)
    denom_y = max(1, img.height - 1)
    tol = bg_model.tolerance
    transparent = bg_model.transparent
    use_grad = bg_model.use_gradient
    gr, gg, gb = bg_model.global_med
    tm, bm, lm, rm = bg_model.top_med, bg_model.bot_med, bg_model.left_med, bg_model.right_med

    grid = [bytearray(aw) for _ in range(ah)]
    for ay, ys in enumerate(y_taps_list):
        if (ay & 63) == 0:
            _check_deadline(deadline)
        grow = grid[ay]
        fy = ys[0] / denom_y
        if use_grad:
            vy_r = tm[0] * (1.0 - fy) + bm[0] * fy
            vy_g = tm[1] * (1.0 - fy) + bm[1] * fy
            vy_b = tm[2] * (1.0 - fy) + bm[2] * fy
        for ax, xs in enumerate(x_taps):
            if transparent:
                if any(src_rows[sy][sx * 4 + 3] >= 16 for sy in ys for sx in xs):
                    grow[ax] = 1
                continue
            if use_grad:
                fx = xs[0] / denom_x
                er = int(0.5 * (vy_r + lm[0] * (1.0 - fx) + rm[0] * fx))
                eg = int(0.5 * (vy_g + lm[1] * (1.0 - fx) + rm[1] * fx))
                eb = int(0.5 * (vy_b + lm[2] * (1.0 - fx) + rm[2] * fx))
            else:
                er, eg, eb = gr, gg, gb
            # Mark foreground if any tap in this cell differs from background (preserves thin 1px lines!)
            hit = False
            for sy in ys:
                srow = src_rows[sy]
                for sx in xs:
                    o = sx * 4
                    if abs(srow[o] - er) > tol or abs(srow[o + 1] - eg) > tol or abs(srow[o + 2] - eb) > tol:
                        hit = True
                        break
                if hit:
                    break
            if hit:
                grow[ax] = 1
    return aw, ah, grid


def _trim_box(
    img: _Image,
    box: tuple[int, int, int, int],
    *,
    bg_model: _BgModel | None = None,
    pad: int = DEFAULT_TRIM_PAD,
    tolerance: int = DEFAULT_BG_TOLERANCE,
    deadline: float | None = None,
) -> tuple[tuple[int, int, int, int], bool]:
    x0, y0, x1, y1 = box
    cw, ch = x1 - x0, y1 - y0
    if cw < 4 or ch < 4:
        return box, False
    model = bg_model if bg_model is not None else _estimate_bg_model(img, bg_tolerance=tolerance)
    if not model.uniform:
        return box, False

    aw, ah, grid = _build_fg_grid(img, model, box=box, max_analysis_dim=256, deadline=deadline)
    row_counts = [sum(grid[y]) for y in range(ah)]
    col_counts = [sum(grid[y][x] for y in range(ah)) for x in range(aw)]

    # Strip up to 4 analysis rows/cols of edge divider residue ONLY if immediately followed by low occupancy.
    max_edge = min(4, ah // 8)
    top_trim = 0
    k = 0
    while k < max_edge and row_counts[k] >= 0.80 * aw:
        k += 1
    if 0 < k < ah and row_counts[k] < 0.45 * aw:
        top_trim = k

    bot_trim = ah
    k = 0
    while k < max_edge and row_counts[ah - 1 - k] >= 0.80 * aw:
        k += 1
    if 0 < k < (ah - top_trim) and row_counts[ah - 1 - k] < 0.45 * aw:
        bot_trim = ah - k

    max_edge_x = min(4, aw // 8)
    left_trim = 0
    k = 0
    while k < max_edge_x and col_counts[k] >= 0.80 * ah:
        k += 1
    if 0 < k < aw and col_counts[k] < 0.45 * ah:
        left_trim = k

    right_trim = aw
    k = 0
    while k < max_edge_x and col_counts[aw - 1 - k] >= 0.80 * ah:
        k += 1
    if 0 < k < (aw - left_trim) and col_counts[aw - 1 - k] < 0.45 * ah:
        right_trim = aw - k

    fg_y = [y for y in range(top_trim, bot_trim) if any(grid[y][left_trim:right_trim])]
    if not fg_y:
        return box, False
    ty0, ty1 = fg_y[0], fg_y[-1] + 1
    tx0 = right_trim
    tx1 = left_trim
    for y in range(ty0, ty1):
        grow = grid[y]
        for x in range(left_trim, right_trim):
            if grow[x]:
                if x < tx0:
                    tx0 = x
                if x + 1 > tx1:
                    tx1 = x + 1
    if tx0 >= tx1 or ty0 >= ty1:
        return box, False

    sx = cw / aw
    sy = ch / ah
    nx0 = max(x0, x0 + int(math.floor(tx0 * sx)) - pad)
    ny0 = max(y0, y0 + int(math.floor(ty0 * sy)) - pad)
    nx1 = min(x1, x0 + int(math.ceil(tx1 * sx)) + pad)
    ny1 = min(y1, y0 + int(math.ceil(ty1 * sy)) + pad)
    if nx0 >= nx1 or ny0 >= ny1:
        return box, False
    new_box = (nx0, ny0, nx1, ny1)
    return new_box, new_box != box


def _detect_panel_boxes(
    img: _Image,
    *,
    min_panel_frac: float = 0.04,
    max_panels: int = 16,
    bg_tolerance: int = DEFAULT_BG_TOLERANCE,
    bg_model: _BgModel | None = None,
    deadline: float | None = None,
) -> tuple[list[dict], bool]:
    model = bg_model if bg_model is not None else _estimate_bg_model(img, bg_tolerance=bg_tolerance)
    uniform = model.uniform
    aw, ah, grid = _build_fg_grid(img, model, max_analysis_dim=320, deadline=deadline)

    def _strip_thin_frame(bx0: int, by0: int, bx1: int, by1: int) -> tuple[int, int, int, int]:
        max_frame = 4
        if bx1 - bx0 <= max_frame * 3 or by1 - by0 <= max_frame * 3:
            return bx0, by0, bx1, by1
        rw, rh = bx1 - bx0, by1 - by0
        t_rows = [sum(grid[y][bx0:bx1]) / rw for y in range(by0, min(by1, by0 + max_frame + 2))]
        k = 0
        while k < max_frame and t_rows[k] >= 0.85:
            k += 1
        if 0 < k < len(t_rows) and t_rows[k] < 0.45:
            by0 += k

        b_rows = [sum(grid[y][bx0:bx1]) / rw for y in range(by1 - 1, max(by0 - 1, by1 - 1 - max_frame - 2), -1)]
        k = 0
        while k < max_frame and b_rows[k] >= 0.85:
            k += 1
        if 0 < k < len(b_rows) and b_rows[k] < 0.45:
            by1 -= k

        rh = by1 - by0
        if rh <= 0:
            return bx0, by0, bx1, by1
        l_cols = [sum(grid[y][x] for y in range(by0, by1)) / rh for x in range(bx0, min(bx1, bx0 + max_frame + 2))]
        k = 0
        while k < max_frame and l_cols[k] >= 0.85:
            k += 1
        if 0 < k < len(l_cols) and l_cols[k] < 0.45:
            bx0 += k

        r_cols = [sum(grid[y][x] for y in range(by0, by1)) / rh for x in range(bx1 - 1, max(bx0 - 1, bx1 - 1 - max_frame - 2), -1)]
        k = 0
        while k < max_frame and r_cols[k] >= 0.85:
            k += 1
        if 0 < k < len(r_cols) and r_cols[k] < 0.45:
            bx1 -= k
        return bx0, by0, bx1, by1

    rx0, ry0, rx1, ry1 = _strip_thin_frame(0, 0, aw, ah)
    min_panel_area_a = min_panel_frac * aw * ah
    max_div_thick_y = max(3, int(0.025 * ah))
    max_div_thick_x = max(3, int(0.025 * aw))

    def _find_divider_splits(occ_list: list[float], max_thick: int, min_seg: int) -> list[tuple[int, int]] | None:
        length = len(occ_list)
        if length < min_seg * 2 + 1:
            return None
        high_runs: list[tuple[int, int]] = []
        i = 0
        while i < length:
            if occ_list[i] >= 0.88:
                j = i + 1
                while j < length and occ_list[j] >= 0.88:
                    j += 1
                if (
                    1 <= (j - i) <= max_thick
                    and i >= min_seg
                    and (length - j) >= min_seg
                ):
                    left_win = occ_list[max(0, i - 6) : i]
                    right_win = occ_list[j : min(length, j + 6)]
                    peak = max(occ_list[i:j])
                    if (
                        left_win
                        and right_win
                        and min(left_win) < 0.55
                        and min(right_win) < 0.55
                        and peak - min(left_win) >= 0.30
                        and peak - min(right_win) >= 0.30
                    ):
                        high_runs.append((i, j))
                i = j
            else:
                i += 1
        if not high_runs:
            return None
        segs: list[tuple[int, int]] = []
        cur = 0
        for s, e in high_runs:
            pad_s = max(cur, s - 1)
            pad_e = min(length, e + 1)
            if pad_s - cur >= min_seg:
                segs.append((cur, pad_s))
            cur = pad_e
        if length - cur >= min_seg:
            segs.append((cur, length))
        return segs if len(segs) >= 2 else None

    def _find_gutter_splits(
        occ_list: list[float],
        min_gutter: int,
        min_seg: int,
        cross_occ_fn,
    ) -> tuple[list[tuple[int, int]], int] | None:
        length = len(occ_list)
        if length < min_seg * 2 + min_gutter:
            return None
        runs: list[tuple[int, int]] = []
        i = 0
        while i < length:
            if occ_list[i] <= 0.015:
                j = i + 1
                while j < length and occ_list[j] <= 0.015:
                    j += 1
                if (j - i) >= min_gutter and i > 0 and j < length:
                    runs.append((i, j))
                i = j
            else:
                i += 1
        if not runs:
            return None

        valid_gutters = [(s, e) for s, e in runs if s >= min_seg and (length - e) >= min_seg]
        if not valid_gutters:
            return None

        def _seg_area(a: int, b: int) -> float:
            c_occ = cross_occ_fn(a, b)
            active = [idx for idx, v in enumerate(c_occ) if v > 0]
            if not active:
                return 0.0
            span_other = active[-1] - active[0] + 1
            return (b - a) * span_other

        chosen: list[tuple[int, int]] = []
        prev_end = 0
        for s, e in valid_gutters:
            if (s - prev_end) >= min_seg and _seg_area(prev_end, s) >= min_panel_area_a * 0.5:
                if (length - e) >= min_seg and _seg_area(e, length) >= min_panel_area_a * 0.5:
                    chosen.append((s, e))
                    prev_end = e
        if not chosen:
            return None

        # Cut at gutter midpoints so returned cell bounds preserve background margin around each panel.
        segs: list[tuple[int, int]] = []
        cur = 0
        for s, e in chosen:
            mid = (s + e) // 2
            segs.append((cur, mid))
            cur = mid
        segs.append((cur, length))
        widest = max(e - s for s, e in chosen)
        return segs, widest

    def _recurse(bx0: int, by0: int, bx1: int, by1: int, depth: int) -> list[tuple[int, int, int, int]]:
        _check_deadline(deadline)
        tx0, ty0, tx1, ty1 = bx0, by0, bx1, by1
        if uniform:
            while ty0 < ty1 and sum(grid[ty0][tx0:tx1]) == 0:
                ty0 += 1
            while ty1 > ty0 and sum(grid[ty1 - 1][tx0:tx1]) == 0:
                ty1 -= 1
            while tx0 < tx1 and sum(grid[y][tx0] for y in range(ty0, ty1)) == 0:
                tx0 += 1
            while tx1 > tx0 and sum(grid[y][tx1 - 1] for y in range(ty0, ty1)) == 0:
                tx1 -= 1
            tx0, ty0, tx1, ty1 = _strip_thin_frame(tx0, ty0, tx1, ty1)
        tw, th = tx1 - tx0, ty1 - ty0
        if depth >= 6 or tw < 8 or th < 8:
            return [(bx0, by0, bx1, by1)]

        row_occ = [sum(grid[y][tx0:tx1]) / tw for y in range(ty0, ty1)]
        col_occ = [sum(grid[y][x] for y in range(ty0, ty1)) / th for x in range(tx0, tx1)]

        # Pass 1: explicit spanning divider lines
        h_div = _find_divider_splits(row_occ, max_div_thick_y, max(8, int(0.10 * ah)))
        v_div = _find_divider_splits(col_occ, max_div_thick_x, max(8, int(0.10 * aw)))
        if h_div or v_div:
            out: list[tuple[int, int, int, int]] = []
            if h_div and (not v_div or len(h_div) >= len(v_div)):
                for sy0, sy1 in h_div:
                    out.extend(_recurse(tx0, ty0 + sy0, tx1, ty0 + sy1, depth + 1))
                return out
            assert v_div is not None
            for sx0, sx1 in v_div:
                out.extend(_recurse(tx0 + sx0, ty0, tx0 + sx1, ty1, depth + 1))
            return out

        # Pass 2: clean background gutters (preserve cell margins by mapping split offset back into [bx0..bx1])
        if uniform and tw >= 16 and th >= 16:
            v_gut = _find_gutter_splits(
                col_occ,
                max(3, int(0.012 * aw)),
                max(8, int(0.08 * aw)),
                lambda a, b: [sum(grid[y][tx0 + a : tx0 + b]) for y in range(ty0, ty1)],
            )
            h_gut = _find_gutter_splits(
                row_occ,
                max(3, int(0.012 * ah)),
                max(8, int(0.08 * ah)),
                lambda a, b: [sum(grid[y][x] for y in range(ty0 + a, ty0 + b)) for x in range(tx0, tx1)],
            )
            if v_gut or h_gut:
                out = []
                choose_v = bool(
                    v_gut and (not h_gut or (v_gut[1] / max(1, aw)) >= (h_gut[1] / max(1, ah)))
                )
                if choose_v:
                    assert v_gut is not None
                    segs = v_gut[0]
                    for idx, (sx0, sx1) in enumerate(segs):
                        cbx0 = bx0 if idx == 0 else tx0 + sx0
                        cbx1 = bx1 if idx == len(segs) - 1 else tx0 + sx1
                        out.extend(_recurse(cbx0, by0, cbx1, by1, depth + 1))
                    return out
                assert h_gut is not None
                segs = h_gut[0]
                for idx, (sy0, sy1) in enumerate(segs):
                    cby0 = by0 if idx == 0 else ty0 + sy0
                    cby1 = by1 if idx == len(segs) - 1 else ty0 + sy1
                    out.extend(_recurse(bx0, cby0, bx1, cby1, depth + 1))
                return out

        return [(bx0, by0, bx1, by1)]

    raw_cells = _recurse(rx0, ry0, rx1, ry1, 0)
    sx = img.width / aw
    sy = img.height / ah
    total_src_area = img.width * img.height

    candidates: list[tuple[tuple[int, int, int, int], tuple[int, int, int, int]]] = []
    for cx0, cy0, cx1, cy1 in raw_cells:
        area_a = max(1, (cx1 - cx0) * (cy1 - cy0))
        fg_cnt = sum(sum(grid[y][cx0:cx1]) for y in range(cy0, cy1))
        if fg_cnt / area_a < 0.002:
            continue
        # Compute tight foreground bounds inside this cell
        fg_ys = [y for y in range(cy0, cy1) if any(grid[y][cx0:cx1])]
        if not fg_ys:
            continue
        fy0, fy1 = fg_ys[0], fg_ys[-1] + 1
        fx0, fx1 = cx1, cx0
        for y in range(fy0, fy1):
            grow = grid[y]
            for x in range(cx0, cx1):
                if grow[x]:
                    if x < fx0:
                        fx0 = x
                    if x + 1 > fx1:
                        fx1 = x + 1
        cell_px = (
            max(0, int(math.floor(cx0 * sx))),
            max(0, int(math.floor(cy0 * sy))),
            min(img.width, int(math.ceil(cx1 * sx))),
            min(img.height, int(math.ceil(cy1 * sy))),
        )
        fg_px = (
            max(0, int(math.floor(fx0 * sx))),
            max(0, int(math.floor(fy0 * sy))),
            min(img.width, int(math.ceil(fx1 * sx))),
            min(img.height, int(math.ceil(fy1 * sy))),
        )
        if (fg_px[2] - fg_px[0]) * (fg_px[3] - fg_px[1]) < min_panel_frac * total_src_area:
            continue
        candidates.append((fg_px, cell_px))

    if not candidates:
        full = (0, 0, img.width, img.height)
        candidates = [(full, full)]

    # Deterministic reading order: cluster rows whose vertical overlap >= 40% of shorter height.
    by_top = sorted(candidates, key=lambda pair: (pair[0][1], pair[0][0]))
    row_groups: list[list[tuple[tuple[int, int, int, int], tuple[int, int, int, int]]]] = []
    for pair in by_top:
        b = pair[0]
        placed = False
        for grp in row_groups:
            ref = grp[0][0]
            overlap = min(b[3], ref[3]) - max(b[1], ref[1])
            min_h = min(b[3] - b[1], ref[3] - ref[1])
            if overlap >= 0.40 * max(1, min_h):
                grp.append(pair)
                placed = True
                break
        if not placed:
            row_groups.append([pair])

    ordered: list[tuple[tuple[int, int, int, int], tuple[int, int, int, int]]] = []
    for grp in row_groups:
        grp.sort(key=lambda pair: (pair[0][0], pair[0][1]))
        ordered.extend(grp)

    truncated = len(ordered) > max_panels
    ordered = ordered[:max_panels]

    panels: list[dict] = []
    for idx, ((x0, y0, x1, y1), cell_px) in enumerate(ordered, start=1):
        panels.append(
            {
                "id": f"P{idx}",
                "box_px": [x0, y0, x1, y1],
                "cell_box_px": list(cell_px),
                "box_norm": [
                    round(x0 / img.width, 6),
                    round(y0 / img.height, 6),
                    round(x1 / img.width, 6),
                    round(y1 / img.height, 6),
                ],
                "size": [x1 - x0, y1 - y0],
            }
        )
    return panels, truncated


def _draw_rect(rows: list[bytearray], x0: int, y0: int, x1: int, y1: int, rgba: bytes) -> None:
    h = len(rows)
    w = len(rows[0]) // 4 if h else 0
    x0c, x1c = max(0, x0), min(w, x1)
    y0c, y1c = max(0, y0), min(h, y1)
    if x0c >= x1c or y0c >= y1c:
        return
    span = rgba * (x1c - x0c)
    s = x0c * 4
    e = x1c * 4
    for y in range(y0c, y1c):
        rows[y][s:e] = span


def _draw_text(rows: list[bytearray], x0: int, y0: int, text: str, rgba: bytes, scale: int = 1) -> None:
    h = len(rows)
    w = len(rows[0]) // 4 if h else 0
    for idx, ch in enumerate(text.upper()):
        glyph = _FONT_3X5.get(ch)
        if glyph is None:
            continue
        cx = x0 + idx * 4 * scale
        for gy, bits in enumerate(glyph):
            for gx, bit in enumerate(bits):
                if bit == "1":
                    px = cx + gx * scale
                    py = y0 + gy * scale
                    if 0 <= px and px + scale <= w and 0 <= py and py + scale <= h:
                        _draw_rect(rows, px, py, px + scale, py + scale, rgba)


def _render_overview(
    img: _Image,
    *,
    max_dim: int,
    grid: int,
    coord_labels: str,
    panels: list[dict],
    deadline: float | None = None,
) -> tuple[_Image, dict]:
    ow, oh = _target_dims_for_max_dim(img.width, img.height, max_dim)
    scaled = _resize_image(img, ow, oh, deadline=deadline)

    top_margin = 14 if coord_labels != "none" else 0
    left_margin = 28 if coord_labels != "none" else 0
    cw = left_margin + ow
    ch = top_margin + oh

    bg_bar = bytes((24, 26, 32, 255))
    canvas = [bytearray(bg_bar * cw) for _ in range(ch)]
    for y in range(oh):
        canvas[top_margin + y][left_margin * 4 :] = scaled.rows[y]

    # Subtle blended coordinate grid
    if grid > 1:
        for i in range(1, grid):
            gx = left_margin + round(i * ow / grid)
            if left_margin <= gx < cw:
                o = gx * 4
                for y in range(top_margin, ch):
                    r = canvas[y]
                    r[o] = (r[o] * 3 + 70) // 4
                    r[o + 1] = (r[o + 1] * 3 + 120) // 4
                    r[o + 2] = (r[o + 2] * 3 + 180) // 4
                if coord_labels != "none":
                    lbl = f".{int(round(i * 10 / grid))}" if (coord_labels == "norm" and grid == 10) else (
                        f"{i / grid:.2f}".lstrip("0") if coord_labels == "norm" else str(round(i * img.width / grid))
                    )
                    _draw_text(canvas, max(left_margin, gx - len(lbl) * 2), 4, lbl, b"\xff\xff\xff\xff")

            gy = top_margin + round(i * oh / grid)
            if top_margin <= gy < ch:
                row = canvas[gy]
                for x in range(left_margin, cw):
                    o = x * 4
                    row[o] = (row[o] * 3 + 70) // 4
                    row[o + 1] = (row[o + 1] * 3 + 120) // 4
                    row[o + 2] = (row[o + 2] * 3 + 180) // 4
                if coord_labels != "none":
                    lbl = f".{int(round(i * 10 / grid))}" if (coord_labels == "norm" and grid == 10) else (
                        f"{i / grid:.2f}".lstrip("0") if coord_labels == "norm" else str(round(i * img.height / grid))
                    )
                    _draw_text(canvas, 2, max(top_margin, gy - 2), lbl, b"\xff\xff\xff\xff")

    if coord_labels != "none":
        axis_tag = "0..1" if coord_labels == "norm" else "PX"
        _draw_text(canvas, 2, 4, axis_tag, b"\xb0\xd4\xff\xff")

    sx = ow / img.width
    sy = oh / img.height
    for idx, panel in enumerate(panels):
        bx0, by0, bx1, by1 = panel["box_px"]
        px0 = left_margin + int(round(bx0 * sx))
        py0 = top_margin + int(round(by0 * sy))
        px1 = left_margin + max(int(round(bx0 * sx)) + 2, int(round(bx1 * sx)))
        py1 = top_margin + max(int(round(by0 * sy)) + 2, int(round(by1 * sy)))
        col = _PANEL_COLORS[idx % len(_PANEL_COLORS)]
        col_bytes = bytes((col[0], col[1], col[2], 255))
        _draw_rect(canvas, px0, py0, px1, py0 + 2, col_bytes)
        _draw_rect(canvas, px0, py1 - 2, px1, py1, col_bytes)
        _draw_rect(canvas, px0, py0, px0 + 2, py1, col_bytes)
        _draw_rect(canvas, px1 - 2, py0, px1, py1, col_bytes)
        tag = panel["id"]
        pill_w = len(tag) * 4 + 4
        _draw_rect(canvas, px0 + 2, py0 + 2, px0 + 2 + pill_w, py0 + 11, col_bytes)
        _draw_text(canvas, px0 + 4, py0 + 4, tag, b"\xff\xff\xff\xff")

    out_img = _Image(cw, ch, [bytes(r) for r in canvas], "PNG", img.backend_used)
    meta = {
        "canvas_size": [cw, ch],
        "image_origin": [left_margin, top_margin],
        "image_size": [ow, oh],
    }
    return out_img, meta


def _parse_box(raw_box, src_w: int, src_h: int, coord_mode: str) -> tuple[int, int, int, int]:
    if type(raw_box) not in (list, tuple) or len(raw_box) != 4:
        raise ImageCropError("invalid_input", "Each box must be a 4-element [x0, y0, x1, y1] sequence")
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in raw_box):
        raise ImageCropError("invalid_input", "Box coordinates must be finite numbers")
    x0, y0, x1, y1 = (float(v) for v in raw_box)
    if coord_mode == "norm":
        if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
            raise ImageCropError("invalid_input", f"Normalized box out of [0, 1] or inverted: {raw_box!r}")
        ix0 = max(0, min(src_w - 1, int(round(x0 * src_w))))
        iy0 = max(0, min(src_h - 1, int(round(y0 * src_h))))
        ix1 = max(ix0 + 1, min(src_w, int(round(x1 * src_w))))
        iy1 = max(iy0 + 1, min(src_h, int(round(y1 * src_h))))
        return (ix0, iy0, ix1, iy1)

    if any(type(v) is not int for v in raw_box):
        raise ImageCropError("invalid_input", "Pixel box coordinates must be integers")
    ix0, iy0, ix1, iy1 = (int(v) for v in raw_box)
    if not (0 <= ix0 < ix1 <= src_w and 0 <= iy0 < iy1 <= src_h):
        raise ImageCropError(
            "invalid_input",
            f"Pixel box {raw_box!r} out of bounds for {src_w}x{src_h} image",
        )
    return (ix0, iy0, ix1, iy1)


def _normalize_boxes_arg(box, boxes, prefix: str) -> list[tuple[str, object]]:
    if (box is None) == (boxes is None):
        raise ImageCropError("invalid_input", "Provide exactly one of box or boxes")
    _sanitize_stem(prefix, label="prefix")
    items: list[tuple[str, object]] = []
    if box is not None:
        items.append((prefix, box))
        return items

    if isinstance(boxes, dict):
        if not 1 <= len(boxes) <= MAX_CROPS:
            raise ImageCropError("invalid_input", f"boxes count must be 1..{MAX_CROPS}")
        for k, v in boxes.items():
            items.append((_sanitize_stem(k, label="crop name"), v))
        return items

    if type(boxes) in (list, tuple):
        if not 1 <= len(boxes) <= MAX_CROPS:
            raise ImageCropError("invalid_input", f"boxes count must be 1..{MAX_CROPS}")
        seen_names: set[str] = set()
        for idx, entry in enumerate(boxes, start=1):
            if isinstance(entry, dict):
                if set(entry.keys()) != {"name", "box"}:
                    raise ImageCropError("invalid_input", "box dict items must have exact keys {'name', 'box'}")
                name = _sanitize_stem(entry["name"], label="crop name")
                raw = entry["box"]
            else:
                name = f"{prefix}_{idx:02d}"
                raw = entry
            if name in seen_names:
                raise ImageCropError("invalid_input", f"Duplicate crop name: {name!r}")
            seen_names.add(name)
            items.append((name, raw))
        return items

    raise ImageCropError("invalid_input", "boxes must be a dict or list/tuple")


def _validate_split_fractions(splits, *, label: str) -> list[float]:
    if type(splits) not in (list, tuple) or not splits:
        raise ImageCropError("invalid_input", f"{label} must be a nonempty list of fractions in (0, 1)")
    out: list[float] = []
    prev = 0.0
    for val in splits:
        if type(val) not in (int, float) or not math.isfinite(val) or not (prev < float(val) < 1.0):
            raise ImageCropError("invalid_input", f"{label} values must be strictly increasing in (0, 1)")
        prev = float(val)
        out.append(prev)
    return out


def _token_summary(src_tokens: dict, items: list[dict]) -> dict:
    if not items:
        return {
            "source_patch28": src_tokens["patch28"],
            "avg_crop_patch28": 0,
            "total_crops_patch28": 0,
            "per_view_patch28_reduction_pct": 0.0,
            "source_tile512_high": src_tokens["tile512_high"],
            "avg_crop_tile512_high": 0,
        }
    p28_list = [c["vision_tokens"]["patch28"] for c in items]
    t512_list = [c["vision_tokens"]["tile512_high"] for c in items]
    avg_p28 = round(sum(p28_list) / len(p28_list))
    avg_t512 = round(sum(t512_list) / len(t512_list))
    red = round(100.0 * (1.0 - (avg_p28 / max(1, src_tokens["patch28"]))), 1)
    return {
        "source_patch28": src_tokens["patch28"],
        "avg_crop_patch28": avg_p28,
        "total_crops_patch28": sum(p28_list),
        "per_view_patch28_reduction_pct": red,
        "source_tile512_high": src_tokens["tile512_high"],
        "avg_crop_tile512_high": avg_t512,
    }


def _emit_cropped_regions(
    img: _Image,
    src_path: Path,
    src_file_bytes: int,
    out_root: Path,
    regions: list[tuple[str, tuple[int, int, int, int]]],
    *,
    trim: bool,
    trim_pad: int,
    trim_tolerance: int,
    max_dim: int | None,
    overwrite: bool,
    deadline: float | None,
) -> tuple[dict, list[dict], dict]:
    planned: list[tuple[str, Path, tuple[int, int, int, int]]] = []
    seen_paths: set[Path] = set()
    for name, req_box in regions:
        _sanitize_stem(name, label="crop name")
        out_path = _prepare_output_path(out_root, f"{name}.png", src_path, overwrite=overwrite)
        if out_path in seen_paths:
            raise ImageCropError("invalid_input", f"Duplicate output filename {out_path.name!r}")
        seen_paths.add(out_path)
        planned.append((name, out_path, req_box))

    bg_model = _estimate_bg_model(img, bg_tolerance=trim_tolerance) if trim else None
    crops_out: list[dict] = []
    for name, out_path, req_box in planned:
        _check_deadline(deadline)
        final_box = req_box
        trimmed = False
        if trim:
            final_box, trimmed = _trim_box(
                img, req_box, bg_model=bg_model, pad=trim_pad, tolerance=trim_tolerance, deadline=deadline
            )
        cropped = _crop_pixels(img, final_box)
        ow, oh = _target_dims_for_max_dim(cropped.width, cropped.height, max_dim)
        scaled = _resize_image(cropped, ow, oh, deadline=deadline) if (ow, oh) != (cropped.width, cropped.height) else cropped
        png_bytes = _encode_png_rgba(scaled.width, scaled.height, scaled.rows)
        _write_png_file(out_path, src_path, png_bytes, overwrite=overwrite)

        bx0, by0, bx1, by1 = final_box
        crops_out.append(
            {
                "name": name,
                "path": str(out_path),
                "requested_box_px": list(req_box),
                "box_px": list(final_box),
                "box_norm": [
                    round(bx0 / img.width, 6),
                    round(by0 / img.height, 6),
                    round(bx1 / img.width, 6),
                    round(by1 / img.height, 6),
                ],
                "trimmed": trimmed,
                "crop_size": [cropped.width, cropped.height],
                "output_size": [scaled.width, scaled.height],
                "scale": [round(scaled.width / cropped.width, 6), round(scaled.height / cropped.height, 6)],
                "file_bytes": len(png_bytes),
                "vision_tokens": estimate_vision_tokens(scaled.width, scaled.height),
            }
        )

    src_tokens = estimate_vision_tokens(img.width, img.height)
    source_meta = {
        "path": str(src_path),
        "format": img.format_name,
        "backend": img.backend_used,
        "size": [img.width, img.height],
        "file_bytes": src_file_bytes,
        "vision_tokens": src_tokens,
    }
    return source_meta, crops_out, _token_summary(src_tokens, crops_out)


def inspect_image(image_path: str | Path, *, backend: str = "auto") -> dict:
    """Inspect image dimensions, format, backend availability, and vision-token estimate."""
    _validate_backend(backend)
    src_path, file_bytes = _validate_source_path(image_path)
    fmt, w, h = _inspect_header(src_path)
    tokens = estimate_vision_tokens(w, h)

    has_imbuf = "imbuf" in sys.modules
    if not has_imbuf:
        try:
            import imbuf as _  # noqa: F401
            has_imbuf = True
        except ImportError:
            has_imbuf = False

    has_pillow = False
    try:
        import PIL.Image as _  # noqa: F401
        has_pillow = True
    except ImportError:
        has_pillow = False

    if backend == "stdlib":
        decode_backend = "stdlib" if fmt in ("PNG", "BMP") else None
    elif backend == "imbuf":
        decode_backend = "imbuf" if has_imbuf else None
    elif backend == "pillow":
        decode_backend = "pillow" if has_pillow else None
    else:
        decode_backend = (
            "imbuf"
            if has_imbuf
            else ("pillow" if has_pillow else ("stdlib" if fmt in ("PNG", "BMP") else None))
        )

    if tokens["patch28"] > 1200 or max(w, h) > 1280:
        workflow = "high_res_or_sheet: run image_overview(max_dim=768) or split_sheet(), then crop_image() at full detail"
    else:
        workflow = "compact_image: inspect directly or crop_image() to trim margins"

    return {
        "ok": True,
        "schema": SCHEMA,
        "version": SCHEMA_VERSION,
        "tool": "inspect_image",
        "path": str(src_path),
        "format": fmt,
        "size": [w, h],
        "file_bytes": file_bytes,
        "decode_backend": decode_backend,
        "vision_tokens": tokens,
        "recommended_workflow": workflow,
    }


def detect_panels(
    image_path: str | Path,
    *,
    min_panel_frac: float = 0.04,
    max_panels: int = 16,
    bg_tolerance: int = DEFAULT_BG_TOLERANCE,
    backend: str = "auto",
    budget_s: float = 10.0,
) -> dict:
    """Detect panel bounding boxes on a turnaround or multi-view sheet without writing files."""
    deadline = _validate_budget(budget_s)
    if type(min_panel_frac) not in (int, float) or not math.isfinite(min_panel_frac) or not 0.005 <= float(min_panel_frac) <= 0.5:
        raise ImageCropError("invalid_input", "min_panel_frac must be in [0.005, 0.5]")
    if type(max_panels) is not int or not 1 <= max_panels <= MAX_PANELS:
        raise ImageCropError("invalid_input", f"max_panels must be 1..{MAX_PANELS}")
    if type(bg_tolerance) is not int or not 0 <= bg_tolerance <= 128:
        raise ImageCropError("invalid_input", "bg_tolerance must be an integer in 0..128")
    src_path, file_bytes = _validate_source_path(image_path)
    img = _load_image(src_path, backend=backend, deadline=deadline)
    panels, truncated = _detect_panel_boxes(
        img,
        min_panel_frac=float(min_panel_frac),
        max_panels=max_panels,
        bg_tolerance=bg_tolerance,
        deadline=deadline,
    )
    return {
        "ok": True,
        "schema": SCHEMA,
        "version": SCHEMA_VERSION,
        "tool": "detect_panels",
        "source": {
            "path": str(src_path),
            "format": img.format_name,
            "backend": img.backend_used,
            "size": [img.width, img.height],
            "file_bytes": file_bytes,
            "vision_tokens": estimate_vision_tokens(img.width, img.height),
        },
        "panel_count": len(panels),
        "truncated": truncated,
        "panels": panels,
    }


def image_overview(
    image_path: str | Path,
    *,
    out_dir: str | Path,
    max_dim: int = DEFAULT_OVERVIEW_MAX_DIM,
    grid: int = 10,
    coord_labels: str = "norm",
    detect: bool = True,
    min_panel_frac: float = 0.04,
    max_panels: int = 16,
    bg_tolerance: int = DEFAULT_BG_TOLERANCE,
    filename: str = "overview.png",
    overwrite: bool = False,
    unique_run_suffix: bool = False,
    backend: str = "auto",
    budget_s: float = 10.0,
) -> dict:
    """Save one low-token overview PNG with coordinate grid and optional detected panel boxes."""
    deadline = _validate_budget(budget_s)
    if type(max_dim) is not int or not 64 <= max_dim <= 2048:
        raise ImageCropError("invalid_input", "max_dim must be an integer in 64..2048")
    if type(grid) is not int or not 0 <= grid <= 20:
        raise ImageCropError("invalid_input", "grid must be an integer in 0..20")
    if type(coord_labels) is not str or coord_labels not in VALID_COORD_LABELS:
        raise ImageCropError("invalid_input", f"coord_labels must be one of {VALID_COORD_LABELS}")
    if type(detect) is not bool or type(overwrite) is not bool or type(unique_run_suffix) is not bool:
        raise ImageCropError("invalid_input", "detect, overwrite and unique_run_suffix must be booleans")
    if type(min_panel_frac) not in (int, float) or not math.isfinite(min_panel_frac) or not 0.005 <= float(min_panel_frac) <= 0.5:
        raise ImageCropError("invalid_input", "min_panel_frac must be in [0.005, 0.5]")
    if type(max_panels) is not int or not 1 <= max_panels <= MAX_PANELS:
        raise ImageCropError("invalid_input", f"max_panels must be 1..{MAX_PANELS}")
    if type(bg_tolerance) is not int or not 0 <= bg_tolerance <= 128:
        raise ImageCropError("invalid_input", "bg_tolerance must be an integer in 0..128")

    src_path, file_bytes = _validate_source_path(image_path)
    out_root = _validate_out_dir(out_dir)
    clean_name = _sanitize_png_filename(filename)
    if unique_run_suffix:
        clean_name = f"{clean_name[:-4]}-{uuid4().hex}{clean_name[-4:]}"
    out_path = _prepare_output_path(out_root, clean_name, src_path, overwrite=overwrite)

    img = _load_image(src_path, backend=backend, deadline=deadline)
    panels: list[dict] = []
    truncated = False
    if detect:
        panels, truncated = _detect_panel_boxes(
            img,
            min_panel_frac=float(min_panel_frac),
            max_panels=max_panels,
            bg_tolerance=bg_tolerance,
            deadline=deadline,
        )

    overview_img, meta = _render_overview(
        img,
        max_dim=max_dim,
        grid=grid,
        coord_labels=coord_labels,
        panels=panels,
        deadline=deadline,
    )
    png_bytes = _encode_png_rgba(overview_img.width, overview_img.height, overview_img.rows)
    _write_png_file(out_path, src_path, png_bytes, overwrite=overwrite)

    src_tokens = estimate_vision_tokens(img.width, img.height)
    ov_tokens = estimate_vision_tokens(overview_img.width, overview_img.height)
    reduction = round(100.0 * (1.0 - ov_tokens["patch28"] / max(1, src_tokens["patch28"])), 1)
    return {
        "ok": True,
        "schema": SCHEMA,
        "version": SCHEMA_VERSION,
        "tool": "image_overview",
        "source": {
            "path": str(src_path),
            "format": img.format_name,
            "backend": img.backend_used,
            "size": [img.width, img.height],
            "file_bytes": file_bytes,
            "vision_tokens": src_tokens,
        },
        "overview": {
            "path": str(out_path),
            "canvas_size": meta["canvas_size"],
            "image_origin": meta["image_origin"],
            "image_size": meta["image_size"],
            "coord_labels": coord_labels,
            "grid": grid,
            "file_bytes": len(png_bytes),
            "vision_tokens": ov_tokens,
            "patch28_reduction_pct": reduction,
        },
        "truncated": truncated,
        "panels": panels,
    }


def crop_image(
    image_path: str | Path,
    *,
    out_dir: str | Path,
    box=None,
    boxes=None,
    coord_mode: str = "px",
    trim: bool = False,
    trim_pad: int = DEFAULT_TRIM_PAD,
    trim_tolerance: int = DEFAULT_BG_TOLERANCE,
    max_dim: int | None = None,
    prefix: str = "crop",
    overwrite: bool = False,
    backend: str = "auto",
    budget_s: float = 10.0,
) -> dict:
    """Crop one or more regions from an image into PNG file(s) outside the repository."""
    deadline = _validate_budget(budget_s)
    if type(coord_mode) is not str or coord_mode not in VALID_COORD_MODES:
        raise ImageCropError("invalid_input", f"coord_mode must be one of {VALID_COORD_MODES}")
    if type(trim) is not bool or type(overwrite) is not bool:
        raise ImageCropError("invalid_input", "trim and overwrite must be booleans")
    if type(trim_pad) is not int or not 0 <= trim_pad <= 256:
        raise ImageCropError("invalid_input", "trim_pad must be an integer in 0..256")
    if type(trim_tolerance) is not int or not 0 <= trim_tolerance <= 128:
        raise ImageCropError("invalid_input", "trim_tolerance must be an integer in 0..128")
    if max_dim is not None and (type(max_dim) is not int or not 16 <= max_dim <= MAX_DIMENSION):
        raise ImageCropError("invalid_input", f"max_dim must be None or an integer in 16..{MAX_DIMENSION}")

    raw_items = _normalize_boxes_arg(box, boxes, prefix)
    src_path, file_bytes = _validate_source_path(image_path)
    out_root = _validate_out_dir(out_dir)
    img = _load_image(src_path, backend=backend, deadline=deadline)

    regions = [
        (name, _parse_box(raw_box, img.width, img.height, coord_mode))
        for name, raw_box in raw_items
    ]
    source_meta, crops_out, summary = _emit_cropped_regions(
        img,
        src_path,
        file_bytes,
        out_root,
        regions,
        trim=trim,
        trim_pad=trim_pad,
        trim_tolerance=trim_tolerance,
        max_dim=max_dim,
        overwrite=overwrite,
        deadline=deadline,
    )
    return {
        "ok": True,
        "schema": SCHEMA,
        "version": SCHEMA_VERSION,
        "tool": "crop_image",
        "source": source_meta,
        "crops": crops_out,
        "token_summary": summary,
    }


def split_sheet(
    image_path: str | Path,
    *,
    out_dir: str | Path,
    mode: str = "auto",
    cols: int | None = None,
    rows: int | None = None,
    col_splits=None,
    row_splits=None,
    names=None,
    trim: bool = True,
    trim_pad: int = DEFAULT_TRIM_PAD,
    trim_tolerance: int = DEFAULT_BG_TOLERANCE,
    max_dim: int | None = None,
    min_panel_frac: float = 0.04,
    max_panels: int = 16,
    bg_tolerance: int = DEFAULT_BG_TOLERANCE,
    prefix: str = "panel",
    overwrite: bool = False,
    backend: str = "auto",
    budget_s: float = 10.0,
) -> dict:
    """Split a turnaround or multi-view sheet into separate PNG panels outside the repo."""
    deadline = _validate_budget(budget_s)
    if type(mode) is not str or mode not in VALID_SPLIT_MODES:
        raise ImageCropError("invalid_input", f"mode must be one of {VALID_SPLIT_MODES}")
    if type(trim) is not bool or type(overwrite) is not bool:
        raise ImageCropError("invalid_input", "trim and overwrite must be booleans")
    if type(trim_pad) is not int or not 0 <= trim_pad <= 256:
        raise ImageCropError("invalid_input", "trim_pad must be an integer in 0..256")
    if type(trim_tolerance) is not int or not 0 <= trim_tolerance <= 128:
        raise ImageCropError("invalid_input", "trim_tolerance must be an integer in 0..128")
    if max_dim is not None and (type(max_dim) is not int or not 16 <= max_dim <= MAX_DIMENSION):
        raise ImageCropError("invalid_input", f"max_dim must be None or an integer in 16..{MAX_DIMENSION}")
    if type(min_panel_frac) not in (int, float) or not math.isfinite(min_panel_frac) or not 0.005 <= float(min_panel_frac) <= 0.5:
        raise ImageCropError("invalid_input", "min_panel_frac must be in [0.005, 0.5]")
    if type(max_panels) is not int or not 1 <= max_panels <= MAX_PANELS:
        raise ImageCropError("invalid_input", f"max_panels must be 1..{MAX_PANELS}")
    if type(bg_tolerance) is not int or not 0 <= bg_tolerance <= 128:
        raise ImageCropError("invalid_input", "bg_tolerance must be an integer in 0..128")
    _sanitize_stem(prefix, label="prefix")

    validated_names: list[str] | None = None
    if names is not None:
        if type(names) not in (list, tuple) or not names:
            raise ImageCropError("invalid_input", "names must be a nonempty list/tuple")
        validated_names = [_sanitize_stem(n, label="panel name") for n in names]
        if len(set(validated_names)) != len(validated_names):
            raise ImageCropError("invalid_input", "names must be distinct")

    src_path, file_bytes = _validate_source_path(image_path)
    out_root = _validate_out_dir(out_dir)

    if mode == "grid":
        if cols is not None and col_splits is not None:
            raise ImageCropError("invalid_input", "Specify cols OR col_splits, not both")
        if rows is not None and row_splits is not None:
            raise ImageCropError("invalid_input", "Specify rows OR row_splits, not both")
        if cols is None and col_splits is None and rows is None and row_splits is None:
            raise ImageCropError("invalid_input", "grid mode requires cols/rows or col_splits/row_splits")

        if col_splits is not None:
            x_fracs = [0.0] + _validate_split_fractions(col_splits, label="col_splits") + [1.0]
        elif cols is not None:
            if type(cols) is not int or not 1 <= cols <= MAX_PANELS:
                raise ImageCropError("invalid_input", f"cols must be 1..{MAX_PANELS}")
            x_fracs = [i / cols for i in range(cols + 1)]
        else:
            x_fracs = [0.0, 1.0]

        if row_splits is not None:
            y_fracs = [0.0] + _validate_split_fractions(row_splits, label="row_splits") + [1.0]
        elif rows is not None:
            if type(rows) is not int or not 1 <= rows <= MAX_PANELS:
                raise ImageCropError("invalid_input", f"rows must be 1..{MAX_PANELS}")
            y_fracs = [i / rows for i in range(rows + 1)]
        else:
            y_fracs = [0.0, 1.0]

        cell_count = (len(x_fracs) - 1) * (len(y_fracs) - 1)
        if cell_count > MAX_PANELS:
            raise ImageCropError("invalid_input", f"Grid cell count {cell_count} exceeds max {MAX_PANELS}")
        if validated_names is not None and len(validated_names) != cell_count:
            raise ImageCropError(
                "invalid_input",
                f"names length ({len(validated_names)}) must match grid cells ({cell_count})",
            )

        img = _load_image(src_path, backend=backend, deadline=deadline)
        x_edges = [int(round(f * img.width)) for f in x_fracs]
        y_edges = [int(round(f * img.height)) for f in y_fracs]
        x_edges[0], x_edges[-1] = 0, img.width
        y_edges[0], y_edges[-1] = 0, img.height
        raw_boxes: list[tuple[int, int, int, int]] = []
        for r_idx in range(len(y_edges) - 1):
            for c_idx in range(len(x_edges) - 1):
                bx0, bx1 = x_edges[c_idx], x_edges[c_idx + 1]
                by0, by1 = y_edges[r_idx], y_edges[r_idx + 1]
                if bx1 <= bx0 or by1 <= by0:
                    raise ImageCropError("invalid_input", "Grid split produces empty panel")
                raw_boxes.append((bx0, by0, bx1, by1))
        truncated = False
    else:
        img = _load_image(src_path, backend=backend, deadline=deadline)
        detected, truncated = _detect_panel_boxes(
            img,
            min_panel_frac=float(min_panel_frac),
            max_panels=max_panels,
            bg_tolerance=bg_tolerance,
            deadline=deadline,
        )
        raw_boxes = [tuple(p.get("cell_box_px", p["box_px"])) for p in detected]
        if validated_names is not None and len(validated_names) < len(raw_boxes):
            raise ImageCropError(
                "invalid_input",
                f"names length ({len(validated_names)}) is smaller than detected panels ({len(raw_boxes)})",
            )

    regions: list[tuple[str, tuple[int, int, int, int]]] = []
    for idx, rbox in enumerate(raw_boxes, start=1):
        pname = validated_names[idx - 1] if validated_names is not None else f"{prefix}_{idx:02d}"
        regions.append((pname, rbox))

    source_meta, crops_out, summary = _emit_cropped_regions(
        img,
        src_path,
        file_bytes,
        out_root,
        regions,
        trim=trim,
        trim_pad=trim_pad,
        trim_tolerance=trim_tolerance,
        max_dim=max_dim,
        overwrite=overwrite,
        deadline=deadline,
    )
    return {
        "ok": True,
        "schema": SCHEMA,
        "version": SCHEMA_VERSION,
        "tool": "split_sheet",
        "mode": mode,
        "truncated": truncated,
        "source": source_meta,
        "panels": crops_out,
        "token_summary": summary,
    }


def _parse_num_list(text: str) -> list[float]:
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if not parts:
        raise ValueError("expected comma-separated numbers")
    out: list[float] = []
    for p in parts:
        if "." not in p and "e" not in p.lower():
            out.append(int(p))
        else:
            out.append(float(p))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Token-saving image crop and turnaround-sheet splitter.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect dimensions and estimated vision tokens")
    p_ins.add_argument("image_path")
    p_ins.add_argument("--backend", default="auto", choices=VALID_BACKENDS)

    p_det = sub.add_parser("detect", help="Detect panels on a sheet without writing files")
    p_det.add_argument("image_path")
    p_det.add_argument("--min-panel-frac", type=float, default=0.04)
    p_det.add_argument("--max-panels", type=int, default=16)
    p_det.add_argument("--bg-tolerance", type=int, default=DEFAULT_BG_TOLERANCE)
    p_det.add_argument("--backend", default="auto", choices=VALID_BACKENDS)

    p_ov = sub.add_parser("overview", help="Render low-token overview with coordinate ruler")
    p_ov.add_argument("image_path")
    p_ov.add_argument("--out-dir", required=True)
    p_ov.add_argument("--max-dim", type=int, default=DEFAULT_OVERVIEW_MAX_DIM)
    p_ov.add_argument("--grid", type=int, default=10)
    p_ov.add_argument("--coord-labels", default="norm", choices=VALID_COORD_LABELS)
    p_ov.add_argument("--no-detect", action="store_true")
    p_ov.add_argument("--filename", default="overview.png")
    p_ov.add_argument("--overwrite", action="store_true")
    p_ov.add_argument("--unique-run-suffix", action="store_true", help="Append a fresh run ID to the filename")
    p_ov.add_argument("--backend", default="auto", choices=VALID_BACKENDS)

    p_crop = sub.add_parser("crop", help="Crop one or more regions into PNGs")
    p_crop.add_argument("image_path")
    p_crop.add_argument("--out-dir", required=True)
    p_crop.add_argument("--box", help="x0,y0,x1,y1")
    p_crop.add_argument("--boxes-json", help="JSON dict or list of crop boxes")
    p_crop.add_argument("--coord-mode", default="px", choices=VALID_COORD_MODES)
    p_crop.add_argument("--trim", action="store_true")
    p_crop.add_argument("--trim-pad", type=int, default=DEFAULT_TRIM_PAD)
    p_crop.add_argument("--max-dim", type=int, default=None)
    p_crop.add_argument("--prefix", default="crop")
    p_crop.add_argument("--overwrite", action="store_true")
    p_crop.add_argument("--backend", default="auto", choices=VALID_BACKENDS)

    p_split = sub.add_parser("split", help="Split turnaround/multi-view sheet into panel PNGs")
    p_split.add_argument("image_path")
    p_split.add_argument("--out-dir", required=True)
    p_split.add_argument("--mode", default="auto", choices=VALID_SPLIT_MODES)
    p_split.add_argument("--cols", type=int, default=None)
    p_split.add_argument("--rows", type=int, default=None)
    p_split.add_argument("--col-splits", help="Comma-separated normalized X splits in (0,1)")
    p_split.add_argument("--row-splits", help="Comma-separated normalized Y splits in (0,1)")
    p_split.add_argument("--names", help="Comma-separated output names")
    p_split.add_argument("--no-trim", action="store_true")
    p_split.add_argument("--trim-pad", type=int, default=DEFAULT_TRIM_PAD)
    p_split.add_argument("--max-dim", type=int, default=None)
    p_split.add_argument("--min-panel-frac", type=float, default=0.04)
    p_split.add_argument("--max-panels", type=int, default=16)
    p_split.add_argument("--prefix", default="panel")
    p_split.add_argument("--overwrite", action="store_true")
    p_split.add_argument("--backend", default="auto", choices=VALID_BACKENDS)

    args = parser.parse_args(argv)
    try:
        if args.cmd == "inspect":
            res = inspect_image(args.image_path, backend=args.backend)
        elif args.cmd == "detect":
            res = detect_panels(
                args.image_path,
                min_panel_frac=args.min_panel_frac,
                max_panels=args.max_panels,
                bg_tolerance=args.bg_tolerance,
                backend=args.backend,
            )
        elif args.cmd == "overview":
            res = image_overview(
                args.image_path,
                out_dir=args.out_dir,
                max_dim=args.max_dim,
                grid=args.grid,
                coord_labels=args.coord_labels,
                detect=not args.no_detect,
                filename=args.filename,
                overwrite=args.overwrite,
                unique_run_suffix=args.unique_run_suffix,
                backend=args.backend,
            )
        elif args.cmd == "crop":
            box_val = None
            boxes_val = None
            if args.box is not None and args.boxes_json is not None:
                raise ImageCropError("invalid_input", "Pass either --box or --boxes-json, not both")
            if args.box is not None:
                try:
                    box_val = _parse_num_list(args.box)
                except ValueError:
                    raise ImageCropError("invalid_input", "Invalid --box values") from None
            elif args.boxes_json is not None:
                try:
                    boxes_val = json.loads(args.boxes_json)
                except ValueError as exc:
                    raise ImageCropError("invalid_input", f"Invalid --boxes-json: {exc}") from None
            res = crop_image(
                args.image_path,
                out_dir=args.out_dir,
                box=box_val,
                boxes=boxes_val,
                coord_mode=args.coord_mode,
                trim=args.trim,
                trim_pad=args.trim_pad,
                max_dim=args.max_dim,
                prefix=args.prefix,
                overwrite=args.overwrite,
                backend=args.backend,
            )
        else:
            col_splits = None
            row_splits = None
            names = None
            try:
                if args.col_splits:
                    col_splits = _parse_num_list(args.col_splits)
                if args.row_splits:
                    row_splits = _parse_num_list(args.row_splits)
            except ValueError:
                raise ImageCropError("invalid_input", "Invalid split fractions") from None
            if args.names:
                names = [p.strip() for p in args.names.split(",")]
            res = split_sheet(
                args.image_path,
                out_dir=args.out_dir,
                mode=args.mode,
                cols=args.cols,
                rows=args.rows,
                col_splits=col_splits,
                row_splits=row_splits,
                names=names,
                trim=not args.no_trim,
                trim_pad=args.trim_pad,
                max_dim=args.max_dim,
                min_panel_frac=args.min_panel_frac,
                max_panels=args.max_panels,
                prefix=args.prefix,
                overwrite=args.overwrite,
                backend=args.backend,
            )
        sys.stdout.write(json.dumps(res, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
        return 0
    except ImageCropError as exc:
        sys.stderr.write(json.dumps(exc.report(), sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
