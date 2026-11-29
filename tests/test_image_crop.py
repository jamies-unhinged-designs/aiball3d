# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure-Python regression tests for aiball3d.image_crop."""

import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from aiball3d import image_crop as ic


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + kind
        + payload
        + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    )


def _make_rgba_rows(width: int, height: int, fill=(255, 255, 255, 255)) -> list[bytearray]:
    px = bytes(fill)
    return [bytearray(px * width) for _ in range(height)]


def _paint_rect(
    rows: list[bytearray],
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    rgba: tuple[int, int, int, int],
) -> None:
    span = bytes(rgba) * (x1 - x0)
    s, e = x0 * 4, x1 * 4
    for y in range(y0, y1):
        rows[y][s:e] = span


def _write_png_rgba(path: Path, rows: list[bytearray] | list[bytes]) -> Path:
    h = len(rows)
    w = len(rows[0]) // 4
    data = ic._encode_png_rgba(w, h, [bytes(r) for r in rows])
    path.write_bytes(data)
    return path


def _make_custom_png(
    *,
    width: int,
    height: int,
    bit_depth: int,
    color_type: int,
    raw_scanlines: bytes,
    interlace: int = 0,
    plte: bytes | None = None,
    trns: bytes | None = None,
) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, bit_depth, color_type, 0, 0, interlace)
    parts = [b"\x89PNG\r\n\x1a\n", _png_chunk(b"IHDR", ihdr)]
    if plte is not None:
        parts.append(_png_chunk(b"PLTE", plte))
    if trns is not None:
        parts.append(_png_chunk(b"tRNS", trns))
    parts.append(_png_chunk(b"IDAT", zlib.compress(raw_scanlines)))
    parts.append(_png_chunk(b"IEND", b""))
    return b"".join(parts)


def _make_bmp_bytes(
    width: int,
    height: int,
    rows_top_down: list[bytes],
    *,
    bpp: int = 24,
    top_down: bool = False,
) -> bytes:
    row_stride = ((width * bpp + 31) // 32) * 4
    pad = b"\x00" * (row_stride - width * (bpp // 8))
    ordered = rows_top_down if top_down else list(reversed(rows_top_down))
    pixel_data = bytearray()
    for row in ordered:
        for x in range(width):
            r, g, b, a = row[x * 4 : x * 4 + 4]
            if bpp == 24:
                pixel_data.extend((b, g, r))
            else:
                pixel_data.extend((b, g, r, a))
        pixel_data.extend(pad)
    offset = 14 + 40
    file_size = offset + len(pixel_data)
    header = struct.pack("<2sIHHI", b"BM", file_size, 0, 0, offset)
    raw_h = -height if top_down else height
    dib = struct.pack("<IiiHHIIiiII", 40, width, raw_h, 1, bpp, 0, len(pixel_data), 2835, 2835, 0, 0)
    return header + dib + bytes(pixel_data)


def _make_minimal_jpeg(width: int, height: int) -> bytes:
    # Minimal valid SOI + APP0 + SOF0 + EOI sufficient for header dimension inspection.
    sof0_payload = struct.pack(">BHHB", 8, height, width, 3) + b"\x01\x11\x00\x02\x11\x00\x03\x11\x00"
    app0_payload = b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    return (
        b"\xff\xd8"
        + b"\xff\xe0"
        + struct.pack(">H", len(app0_payload) + 2)
        + app0_payload
        + b"\xff\xc0"
        + struct.pack(">H", len(sof0_payload) + 2)
        + sof0_payload
        + b"\xff\xd9"
    )


def _make_webp_headers(width: int, height: int) -> dict[str, bytes]:
    vp8x_payload = b"\x00" * 4 + (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
    vp8x = b"RIFF" + (4 + 8 + len(vp8x_payload)).to_bytes(4, "little") + b"WEBP" + b"VP8X" + len(vp8x_payload).to_bytes(4, "little") + vp8x_payload

    vp8_payload = b"\x00\x00\x00\x9d\x01\x2a" + struct.pack("<HH", width, height)
    vp8 = b"RIFF" + (4 + 8 + len(vp8_payload)).to_bytes(4, "little") + b"WEBP" + b"VP8 " + len(vp8_payload).to_bytes(4, "little") + vp8_payload

    bits = ((height - 1) << 14) | (width - 1)
    vp8l_payload = b"\x2f" + bits.to_bytes(4, "little")
    vp8l = b"RIFF" + (4 + 8 + len(vp8l_payload) + 1).to_bytes(4, "little") + b"WEBP" + b"VP8L" + len(vp8l_payload).to_bytes(4, "little") + vp8l_payload + b"\x00"
    return {"VP8X": vp8x, "VP8": vp8, "VP8L": vp8l}


def _pixel_at(img: ic._Image, x: int, y: int) -> tuple[int, int, int, int]:
    o = x * 4
    r = img.rows[y]
    return (r[o], r[o + 1], r[o + 2], r[o + 3])


class ImageCropPureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tmp_path = Path(self.tmp.name)

    def test_vision_token_estimation(self):
        small = ic.estimate_vision_tokens(56, 56)
        self.assertEqual(small["patch28"], 4)
        self.assertEqual(small["tile512_high"], 85 + 170)

        med = ic.estimate_vision_tokens(2048, 1536)
        self.assertEqual(med["patch28"], 74 * 55)
        # 2048x1536 scales short side to 768 -> 1024x768 -> 2x2 tiles = 4 tiles
        self.assertEqual(med["tile512_high"], 85 + 170 * 4)

        huge = ic.estimate_vision_tokens(4096, 2048)
        self.assertEqual(huge["patch28"], 147 * 74)
        # Fits 2048x1024, then short side -> 768 -> 1536x768 -> 3x2 = 6 tiles
        self.assertEqual(huge["tile512_high"], 85 + 170 * 6)

    def test_inspect_image_headers_png_jpeg_webp_bmp(self):
        png_path = _write_png_rgba(self.tmp_path / "hdr.png", _make_rgba_rows(320, 180))
        jpg_path = self.tmp_path / "hdr.jpg"
        jpg_path.write_bytes(_make_minimal_jpeg(1280, 720))
        bmp_rows = [bytes([10, 20, 30, 255]) * 12 for _ in range(8)]
        bmp24 = self.tmp_path / "hdr24.bmp"
        bmp24.write_bytes(_make_bmp_bytes(12, 8, bmp_rows, bpp=24, top_down=False))
        bmp32 = self.tmp_path / "hdr32.bmp"
        bmp32.write_bytes(_make_bmp_bytes(12, 8, bmp_rows, bpp=32, top_down=True))

        p_info = ic.inspect_image(png_path)
        self.assertEqual(p_info["format"], "PNG")
        self.assertEqual(p_info["size"], [320, 180])

        j_info = ic.inspect_image(jpg_path)
        self.assertEqual(j_info["format"], "JPEG")
        self.assertEqual(j_info["size"], [1280, 720])

        for label, payload in _make_webp_headers(1920, 1080).items():
            wp = self.tmp_path / f"hdr_{label}.webp"
            wp.write_bytes(payload)
            w_info = ic.inspect_image(wp)
            self.assertEqual(w_info["format"], "WEBP")
            self.assertEqual(w_info["size"], [1920, 1080])

        self.assertEqual(ic.inspect_image(bmp24)["size"], [12, 8])
        self.assertEqual(ic.inspect_image(bmp32)["size"], [12, 8])

    def test_png_variants_and_all_filters(self):
        # 1. RGBA8 with all 5 scanline filters (0..4) across 5 rows of 4 px
        expected = [
            b"\x10\x20\x30\xff\x40\x50\x60\xff\x70\x80\x90\xff\xa0\xb0\xc0\xff",
            b"\x15\x25\x35\xee\x45\x55\x65\xee\x75\x85\x95\xee\xa5\xb5\xc5\xee",
            b"\x20\x30\x40\xdd\x50\x60\x70\xdd\x80\x90\xa0\xdd\xb0\xc0\xd0\xdd",
            b"\x30\x40\x50\xcc\x60\x70\x80\xcc\x90\xa0\xb0\xcc\xc0\xd0\xe0\xcc",
            b"\x35\x45\x55\xbb\x65\x75\x85\xbb\x95\xa5\xb5\xbb\xc5\xd5\xe5\xbb",
        ]
        bpp = 4
        stride = 16
        filtered = bytearray()
        prev = bytearray(stride)
        for y, row in enumerate(expected):
            method = y % 5
            filtered.append(method)
            for x in range(stride):
                a = row[x - bpp] if x >= bpp else 0
                b = prev[x]
                c = prev[x - bpp] if x >= bpp else 0
                if method == 0:
                    pred = 0
                elif method == 1:
                    pred = a
                elif method == 2:
                    pred = b
                elif method == 3:
                    pred = (a + b) // 2
                else:
                    p = a + b - c
                    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                    pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                filtered.append((row[x] - pred) & 0xFF)
            prev = bytearray(row)
        decoded = ic._decode_png_bytes(
            _make_custom_png(width=4, height=5, bit_depth=8, color_type=6, raw_scanlines=bytes(filtered))
        )
        self.assertEqual(decoded.rows, expected)

        # 2. Indexed PLTE + tRNS (4-bit)
        plte = bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 0])
        trns = bytes([255, 128])
        idx_raw = b"\x00\x01\x23\x00\x32\x10"  # 4x2: row0=[0,1,2,3], row1=[3,2,1,0]
        idx_img = ic._decode_png_bytes(
            _make_custom_png(width=4, height=2, bit_depth=4, color_type=3, raw_scanlines=idx_raw, plte=plte, trns=trns)
        )
        self.assertEqual(_pixel_at(idx_img, 0, 0), (255, 0, 0, 255))
        self.assertEqual(_pixel_at(idx_img, 1, 0), (0, 255, 0, 128))
        self.assertEqual(_pixel_at(idx_img, 2, 0), (0, 0, 255, 255))
        self.assertEqual(_pixel_at(idx_img, 3, 0), (255, 255, 0, 255))
        self.assertEqual(_pixel_at(idx_img, 0, 1), (255, 255, 0, 255))

        # 3. Grayscale 1-bit + tRNS and 16-bit RGB
        g1_raw = b"\x00\xa0\x00\x50"  # 4x2 bits: [1,0,1,0], [0,1,0,1]
        g1_img = ic._decode_png_bytes(
            _make_custom_png(width=4, height=2, bit_depth=1, color_type=0, raw_scanlines=g1_raw, trns=b"\x00\x00")
        )
        self.assertEqual(_pixel_at(g1_img, 0, 0), (255, 255, 255, 255))
        self.assertEqual(_pixel_at(g1_img, 1, 0), (0, 0, 0, 0))

        rgb16_raw = b"\x00" + struct.pack(">HHHHHH", 0xAB01, 0xCD02, 0xEF03, 0x1200, 0x3400, 0x5600)
        rgb16_img = ic._decode_png_bytes(
            _make_custom_png(width=2, height=1, bit_depth=16, color_type=2, raw_scanlines=rgb16_raw)
        )
        self.assertEqual(_pixel_at(rgb16_img, 0, 0), (0xAB, 0xCD, 0xEF, 255))
        self.assertEqual(_pixel_at(rgb16_img, 1, 0), (0x12, 0x34, 0x56, 255))

        # 4. Adam7 interlaced 3x3 RGBA8
        a7_raw = b"".join(
            [
                b"\x00" + b"\xff\x00\x00\xff",  # pass 1 (0,0)
                # pass 2 skipped (w<=4)
                # pass 3 skipped (h<=4)
                b"\x00" + b"\x00\xff\x00\xff",  # pass 4 (2,0)
                b"\x00" + b"\x00\x00\xff\xff" + b"\x11\x22\x33\xff",  # pass 5 (0,2),(2,2)
                b"\x00" + b"\x44\x55\x66\xff" + b"\x00" + b"\x77\x88\x99\xff",  # pass 6 (1,0),(1,2)
                b"\x00" + b"\xaa\xbb\xcc\xff" * 3,  # pass 7 y=1
            ]
        )
        a7_img = ic._decode_png_bytes(
            _make_custom_png(width=3, height=3, bit_depth=8, color_type=6, raw_scanlines=a7_raw, interlace=1)
        )
        self.assertEqual(_pixel_at(a7_img, 0, 0), (255, 0, 0, 255))
        self.assertEqual(_pixel_at(a7_img, 2, 0), (0, 255, 0, 255))
        self.assertEqual(_pixel_at(a7_img, 0, 2), (0, 0, 255, 255))
        self.assertEqual(_pixel_at(a7_img, 1, 1), (0xAA, 0xBB, 0xCC, 255))

    def test_png_security_and_corruption_checks(self):
        bad = self.tmp_path / "bad.png"
        bad.write_bytes(b"NOT_A_PNG")
        with self.assertRaises(ic.ImageCropError) as ctx:
            ic.inspect_image(bad)
        self.assertEqual(ctx.exception.code, "unsupported_format")

        valid_bytes = bytearray(ic._encode_png_rgba(4, 4, [b"\xff\x00\x00\xff" * 4 for _ in range(4)]))
        # Corrupt last byte of IHDR CRC
        valid_bytes[29] ^= 0xFF
        with self.assertRaises(ic.ImageCropError) as ctx2:
            ic._decode_png_bytes(bytes(valid_bytes))
        self.assertEqual(ctx2.exception.code, "decode_failed")

        # Oversized zlib payload compared to 2x2 expected scanline buffer
        bomb_png = _make_custom_png(width=2, height=2, bit_depth=8, color_type=6, raw_scanlines=b"\x00" * 500)
        with self.assertRaises(ic.ImageCropError) as ctx3:
            ic._decode_png_bytes(bomb_png)
        self.assertEqual(ctx3.exception.code, "decode_failed")

    def test_bmp_decoding_and_crop(self):
        w, h = 16, 12
        rows = _make_rgba_rows(w, h, (255, 255, 255, 255))
        _paint_rect(rows, 2, 2, 6, 5, (200, 10, 20, 255))
        _paint_rect(rows, 10, 6, 14, 10, (10, 40, 220, 255))
        bmp_path = self.tmp_path / "src.bmp"
        bmp_path.write_bytes(_make_bmp_bytes(w, h, [bytes(r) for r in rows], bpp=24, top_down=False))

        out_dir = self.tmp_path / "out"
        out_dir.mkdir()
        res = ic.crop_image(
            bmp_path,
            out_dir=out_dir,
            boxes={"tl": [2, 2, 6, 5], "br": [10, 6, 14, 10]},
            backend="stdlib",
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["source"]["format"], "BMP")
        c0 = ic._decode_png_bytes(Path(res["crops"][0]["path"]).read_bytes())
        c1 = ic._decode_png_bytes(Path(res["crops"][1]["path"]).read_bytes())
        self.assertEqual(_pixel_at(c0, 0, 0), (200, 10, 20, 255))
        self.assertEqual(_pixel_at(c1, 0, 0), (10, 40, 220, 255))

    def test_crop_coordinates_trim_and_coordinate_recovery(self):
        w, h = 400, 300
        rows = _make_rgba_rows(w, h, (240, 240, 240, 255))
        # Draw crisp 2x2 marker at exact source pixel (120, 90) inside a padded block [100..260, 70..230]
        _paint_rect(rows, 120, 90, 220, 190, (30, 60, 180, 255))
        _paint_rect(rows, 120, 90, 122, 92, (250, 20, 20, 255))
        src = _write_png_rgba(self.tmp_path / "sheet.png", rows)
        out_dir = self.tmp_path / "out"
        out_dir.mkdir()

        res = ic.crop_image(
            src,
            out_dir=out_dir,
            box=[0.2, 0.2, 0.7, 0.85],  # [80, 60, 280, 255]
            coord_mode="norm",
            trim=True,
            trim_pad=4,
            max_dim=54,
            prefix="detail",
            backend="stdlib",
        )
        self.assertTrue(res["ok"])
        entry = res["crops"][0]
        self.assertTrue(entry["trimmed"])
        bx0, by0, bx1, by1 = entry["box_px"]
        self.assertLessEqual(bx0, 120)
        self.assertGreaterEqual(bx0, 114)
        self.assertLessEqual(by0, 90)
        self.assertGreaterEqual(by0, 84)
        self.assertGreaterEqual(bx1, 220)
        self.assertGreaterEqual(by1, 190)

        # Verify source recovery maps trimmed+scaled output coordinate back accurately
        sx, sy = entry["scale"]
        crop_img = ic._decode_png_bytes(Path(entry["path"]).read_bytes())
        # Red marker at source (121, 91) -> output px:
        ox = min(crop_img.width - 1, int(round((121 - bx0) * sx)))
        oy = min(crop_img.height - 1, int(round((91 - by0) * sy)))
        rec_x = bx0 + ox / sx
        rec_y = by0 + oy / sy
        self.assertAlmostEqual(rec_x, 121.0, delta=3.0)
        self.assertAlmostEqual(rec_y, 91.0, delta=3.0)

        # Full-bleed gradient/texture image must NOT be trimmed falsely
        fb_rows: list[bytearray] = []
        for y in range(64):
            r = bytearray(64 * 4)
            for x in range(64):
                o = x * 4
                r[o] = (x * 4) & 0xFF
                r[o + 1] = (y * 4) & 0xFF
                r[o + 2] = 128
                r[o + 3] = 255
            fb_rows.append(r)
        fb = _write_png_rgba(self.tmp_path / "fullbleed.png", fb_rows)
        res_fb = ic.crop_image(fb, out_dir=out_dir, box=[0, 0, 64, 64], trim=True, prefix="fb", backend="stdlib")
        self.assertFalse(res_fb["crops"][0]["trimmed"])
        self.assertEqual(res_fb["crops"][0]["box_px"], [0, 0, 64, 64])

    def test_split_sheet_borderless_turnaround_and_captions(self):
        # 4-view horizontal turnaround with subtle studio gradient and small floating captions
        w, h = 800, 320
        rows: list[bytearray] = []
        for y in range(h):
            bg = 235 - (y * 20) // h
            rows.append(bytearray(bytes((bg, bg, bg, 255)) * w))

        colors = [(180, 50, 50, 255), (50, 160, 60, 255), (50, 70, 190, 255), (190, 130, 30, 255)]
        for i, col in enumerate(colors):
            cx0 = 40 + i * 195
            # Small caption bar near top + main figure below
            _paint_rect(rows, cx0 + 25, 22, cx0 + 75, 32, (40, 40, 40, 255))
            _paint_rect(rows, cx0, 52, cx0 + 110, 290, col)

        sheet = _write_png_rgba(self.tmp_path / "turnaround.png", rows)
        out_dir = self.tmp_path / "split_turn"
        out_dir.mkdir()
        res = ic.split_sheet(
            sheet,
            out_dir=out_dir,
            mode="auto",
            names=["front", "right", "back", "left"],
            trim=True,
            backend="stdlib",
        )
        self.assertEqual(len(res["panels"]), 4)
        self.assertFalse(res["truncated"])
        for p, expected_col in zip(res["panels"], colors):
            img = ic._decode_png_bytes(Path(p["path"]).read_bytes())
            # Center of each trimmed panel matches its figure color
            self.assertEqual(_pixel_at(img, img.width // 2, img.height // 2), expected_col)
        self.assertGreater(res["token_summary"]["per_view_patch28_reduction_pct"], 60.0)

    def test_split_sheet_asymmetric_divider_and_six_panel_ga(self):
        # 2x2 asymmetric CAD sheet: vertical divider at x=65% (520), horizontal at y=50% (300)
        w, h = 800, 600
        rows = _make_rgba_rows(w, h, (255, 255, 255, 255))
        _paint_rect(rows, 0, 298, w, 302, (20, 20, 20, 255))
        _paint_rect(rows, 518, 0, 522, h, (20, 20, 20, 255))
        quads = [
            (40, 40, 460, 260, (120, 40, 40, 255)),
            (560, 40, 760, 260, (40, 120, 40, 255)),
            (40, 340, 460, 560, (40, 40, 120, 255)),
            (560, 340, 760, 560, (120, 120, 40, 255)),
        ]
        for x0, y0, x1, y1, col in quads:
            _paint_rect(rows, x0, y0, x1, y1, col)

        cad = _write_png_rgba(self.tmp_path / "cad_2x2.png", rows)
        out_dir = self.tmp_path / "out_cad"
        out_dir.mkdir()
        res = ic.split_sheet(cad, out_dir=out_dir, mode="auto", trim=True, backend="stdlib")
        self.assertEqual(len(res["panels"]), 4)
        # Reading order: TL, TR, BL, BR; divider lines stripped cleanly
        for panel, (x0, y0, x1, y1, col) in zip(res["panels"], quads):
            img = ic._decode_png_bytes(Path(panel["path"]).read_bytes())
            self.assertEqual(_pixel_at(img, img.width // 2, img.height // 2), col)
            bx0, by0, bx1, by1 = panel["box_px"]
            self.assertGreaterEqual(bx0, x0 - 14)
            self.assertLessEqual(bx1, x1 + 14)
            self.assertGreaterEqual(by0, y0 - 14)
            self.assertLessEqual(by1, y1 + 14)

        # Asymmetric manual grid split reproduces same 4 panels
        grid_dir = self.tmp_path / "out_grid"
        grid_dir.mkdir()
        gres = ic.split_sheet(
            cad,
            out_dir=grid_dir,
            mode="grid",
            col_splits=[0.65],
            row_splits=[0.50],
            names=["side", "front", "top", "back"],
            trim=True,
            backend="stdlib",
        )
        self.assertEqual([p["name"] for p in gres["panels"]], ["side", "front", "top", "back"])
        for panel, (_, _, _, _, col) in zip(gres["panels"], quads):
            img = ic._decode_png_bytes(Path(panel["path"]).read_bytes())
            self.assertEqual(_pixel_at(img, img.width // 2, img.height // 2), col)

        # 3x2 6-panel GA sheet
        w6, h6 = 720, 600
        rows6 = _make_rgba_rows(w6, h6, (255, 255, 255, 255))
        _paint_rect(rows6, 0, 198, w6, 201, (0, 0, 0, 255))
        _paint_rect(rows6, 0, 398, w6, 401, (0, 0, 0, 255))
        _paint_rect(rows6, 430, 0, 433, h6, (0, 0, 0, 255))
        for ry in (30, 230, 430):
            _paint_rect(rows6, 30, ry, 400, ry + 140, (60, 80, 100, 255))
            _paint_rect(rows6, 460, ry, 690, ry + 140, (100, 80, 60, 255))
        ga6 = _write_png_rgba(self.tmp_path / "ga_3x2.png", rows6)
        det6 = ic.detect_panels(ga6, backend="stdlib")
        self.assertEqual(det6["panel_count"], 6)

    def test_single_subject_stays_single_panel_and_overview(self):
        w, h = 1024, 768
        rows = _make_rgba_rows(w, h, (245, 245, 245, 255))
        _paint_rect(rows, 200, 150, 820, 620, (70, 90, 110, 255))
        src = _write_png_rgba(self.tmp_path / "single.png", rows)

        det = ic.detect_panels(src, backend="stdlib")
        self.assertEqual(det["panel_count"], 1)

        out_dir = self.tmp_path / "ov_out"
        out_dir.mkdir()
        ov = ic.image_overview(src, out_dir=out_dir, max_dim=512, backend="stdlib")
        self.assertTrue(ov["ok"])
        self.assertEqual(len(ov["panels"]), 1)
        ov_path = Path(ov["overview"]["path"])
        self.assertTrue(ov_path.is_file())
        ov_img = ic._decode_png_bytes(ov_path.read_bytes())
        self.assertEqual([ov_img.width, ov_img.height], ov["overview"]["canvas_size"])
        self.assertGreater(ov["overview"]["patch28_reduction_pct"], 50.0)

    def test_safety_guards_and_error_codes(self):
        rows = _make_rgba_rows(64, 64, (200, 200, 200, 255))
        src = _write_png_rgba(self.tmp_path / "safe.png", rows)
        src_bytes_before = src.read_bytes()
        out_dir = self.tmp_path / "safe_out"
        out_dir.mkdir()

        # Refuse out_dir inside repository
        with self.assertRaises(ic.ImageCropError) as ctx_repo:
            ic.crop_image(src, out_dir=REPO_ROOT / "aiball3d", box=[0, 0, 16, 16])
        self.assertEqual(ctx_repo.exception.code, "output_in_repo")

        # Refuse path traversal / unsafe crop names
        with self.assertRaises(ic.ImageCropError) as ctx_name:
            ic.crop_image(src, out_dir=out_dir, boxes={"../evil": [0, 0, 16, 16]})
        self.assertEqual(ctx_name.exception.code, "invalid_input")

        # Refuse overwriting existing file unless overwrite=True
        ic.crop_image(src, out_dir=out_dir, box=[0, 0, 16, 16], prefix="dup", backend="stdlib")
        with self.assertRaises(ic.ImageCropError) as ctx_dup:
            ic.crop_image(src, out_dir=out_dir, box=[0, 0, 16, 16], prefix="dup", backend="stdlib")
        self.assertEqual(ctx_dup.exception.code, "output_exists")
        ok_ov = ic.crop_image(src, out_dir=out_dir, box=[0, 0, 16, 16], prefix="dup", overwrite=True, backend="stdlib")
        self.assertTrue(ok_ov["ok"])

        # Refuse overwriting source image itself
        with self.assertRaises(ic.ImageCropError) as ctx_src:
            ic.crop_image(src, out_dir=src.parent, box=[0, 0, 16, 16], prefix="safe", overwrite=True, backend="stdlib")
        self.assertEqual(ctx_src.exception.code, "source_overwrite")
        self.assertEqual(src.read_bytes(), src_bytes_before)

    def test_overview_unique_run_suffix_preserves_previous_outputs(self):
        src = _write_png_rgba(self.tmp_path / "input.png", _make_rgba_rows(64, 64, (200, 200, 200, 255)))
        out_dir = self.tmp_path / "overview_outputs"
        out_dir.mkdir()
        options = {"out_dir": out_dir, "filename": "sheet.PNG", "backend": "stdlib"}
        first = Path(ic.image_overview(src, **options)["overview"]["path"])
        self.assertEqual(first.name, "sheet.PNG")
        original = first.read_bytes()
        with self.assertRaises(ic.ImageCropError) as duplicate:
            ic.image_overview(src, **options)
        self.assertEqual(duplicate.exception.code, "output_exists")

        second = Path(ic.image_overview(src, **options, unique_run_suffix=True)["overview"]["path"])
        process = subprocess.run(
            [sys.executable, "-S", "-B", "-m", "aiball3d.image_crop", "overview", str(src),
             "--out-dir", str(out_dir), "--filename", "sheet.PNG", "--unique-run-suffix"],
            cwd=REPO_ROOT, capture_output=True, text=True, check=True,
        )
        third = Path(json.loads(process.stdout)["overview"]["path"])
        self.assertNotEqual(second, third)
        for path in (second, third):
            self.assertEqual(path.parent, out_dir.resolve())
            self.assertRegex(path.name, r"^sheet-[0-9a-f]{32}\.PNG$")
            self.assertTrue(path.is_file())
        self.assertEqual(first.read_bytes(), original)

    def test_cli_subcommands(self):
        rows = _make_rgba_rows(120, 80, (255, 255, 255, 255))
        _paint_rect(rows, 10, 10, 50, 70, (200, 50, 50, 255))
        _paint_rect(rows, 70, 10, 110, 70, (50, 50, 200, 255))
        src = _write_png_rgba(self.tmp_path / "cli_sheet.png", rows)
        out_dir = self.tmp_path / "cli_out"
        out_dir.mkdir()

        def run_cli(*args: str):
            return subprocess.run(
                [sys.executable, "-S", "-B", "-m", "aiball3d.image_crop", *args],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
            )

        r_ins = run_cli("inspect", str(src))
        self.assertEqual(r_ins.returncode, 0, r_ins.stderr)
        self.assertEqual(json.loads(r_ins.stdout)["size"], [120, 80])

        r_det = run_cli("detect", str(src))
        self.assertEqual(r_det.returncode, 0, r_det.stderr)
        self.assertEqual(json.loads(r_det.stdout)["panel_count"], 2)

        r_ov = run_cli("overview", str(src), "--out-dir", str(out_dir))
        self.assertEqual(r_ov.returncode, 0, r_ov.stderr)
        self.assertTrue(Path(json.loads(r_ov.stdout)["overview"]["path"]).is_file())

        r_crop = run_cli("crop", str(src), "--out-dir", str(out_dir), "--box", "10,10,50,70", "--prefix", "c1")
        self.assertEqual(r_crop.returncode, 0, r_crop.stderr)
        self.assertEqual(json.loads(r_crop.stdout)["crops"][0]["crop_size"], [40, 60])

        r_split = run_cli("split", str(src), "--out-dir", str(out_dir), "--names", "left,right")
        self.assertEqual(r_split.returncode, 0, r_split.stderr)
        self.assertEqual(len(json.loads(r_split.stdout)["panels"]), 2)

        r_err = run_cli("crop", str(src), "--out-dir", str(REPO_ROOT), "--box", "0,0,10,10")
        self.assertEqual(r_err.returncode, 2)
        self.assertEqual(json.loads(r_err.stderr)["code"], "output_in_repo")

    @unittest.skipUnless(importlib.util.find_spec("PIL") is not None, "Pillow not importable under current interpreter flags")
    def test_optional_pillow_backend_jpeg_and_webp(self):
        from PIL import Image

        im = Image.new("RGB", (80, 40), (255, 255, 255))
        for y in range(40):
            for x in range(80):
                if x < 40 and y < 20:
                    im.putpixel((x, y), (220, 20, 20))
                elif x >= 40 and y >= 20:
                    im.putpixel((x, y), (20, 20, 220))
        jpg_path = self.tmp_path / "pil.jpg"
        webp_path = self.tmp_path / "pil.webp"
        im.save(jpg_path, format="JPEG", quality=98)
        im.save(webp_path, format="WEBP", lossless=True)

        out_dir = self.tmp_path / "pil_out"
        out_dir.mkdir()
        res = ic.crop_image(
            webp_path,
            out_dir=out_dir,
            boxes={"tl": [0, 0, 20, 10], "br": [60, 30, 80, 40]},
            backend="pillow",
        )
        self.assertEqual(res["source"]["backend"], "pillow")
        tl = ic._decode_png_bytes(Path(res["crops"][0]["path"]).read_bytes())
        br = ic._decode_png_bytes(Path(res["crops"][1]["path"]).read_bytes())
        self.assertEqual(_pixel_at(tl, 10, 5), (220, 20, 20, 255))
        self.assertEqual(_pixel_at(br, 10, 5), (20, 20, 220, 255))

        res_j = ic.crop_image(jpg_path, out_dir=out_dir, box=[0, 0, 20, 10], prefix="jtl", backend="pillow")
        self.assertEqual(res_j["source"]["format"], "JPEG")


if __name__ == "__main__":
    unittest.main()
