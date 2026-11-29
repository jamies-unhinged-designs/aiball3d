# SPDX-License-Identifier: GPL-3.0-or-later
"""Disposable Blender 5.2 LTS / 5.3 tests for aiball3d.image_crop (imbuf backend)."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bpy

from aiball3d._compat import is_supported_runtime
from aiball3d import image_crop as ic


def _encode_quadrant_png(width: int = 80, height: int = 60) -> bytes:
    """Top-left red, top-right green, bottom-left blue, bottom-right yellow."""
    hw, hh = width // 2, height // 2
    rows: list[bytes] = []
    for y in range(height):
        row = bytearray()
        for x in range(width):
            if y < hh:
                px = b"\xef\x18\x18\xff" if x < hw else b"\x18\xef\x18\xff"
            else:
                px = b"\x18\x18\xef\xff" if x < hw else b"\xef\xef\x18\xff"
            row.extend(px)
        rows.append(bytes(row))
    return ic._encode_png_rgba(width, height, rows)


def _encode_divider_sheet_png(width: int = 240, height: int = 160) -> bytes:
    """White 2x2 sheet with dark dividers and distinct colored blocks."""
    rows = [bytearray(b"\xff\xff\xff\xff" * width) for _ in range(height)]

    def fill(x0: int, y0: int, x1: int, y1: int, rgba: bytes) -> None:
        span = rgba * (x1 - x0)
        s, e = x0 * 4, x1 * 4
        for y in range(y0, y1):
            rows[y][s:e] = span

    fill(0, 79, width, 81, b"\x14\x14\x14\xff")
    fill(149, 0, 151, height, b"\x14\x14\x14\xff")
    fill(20, 15, 130, 65, b"\xd2\x28\x28\xff")
    fill(170, 15, 220, 65, b"\x28\xd2\x28\xff")
    fill(20, 95, 130, 145, b"\x28\x28\xd2\xff")
    fill(170, 95, 220, 145, b"\xd2\xd2\x28\xff")
    return ic._encode_png_rgba(width, height, [bytes(r) for r in rows])


def _pixel_at(img: ic._Image, x: int, y: int) -> tuple[int, int, int, int]:
    o = x * 4
    r = img.rows[y]
    return (r[o], r[o + 1], r[o + 2], r[o + 3])


class BlenderImageCropTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(bpy.app.background, "disposable background process required")
        self.assertTrue(
            is_supported_runtime(bpy.app.version, sys.version_info),
            (bpy.app.version, sys.version_info[:2]),
        )
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tmp_path = Path(self.tmp.name)

    def _convert_with_blender(self, src_png: Path, dst_path: Path, file_format: str) -> Path:
        scene = bpy.context.scene
        scene.view_settings.view_transform = "Standard"
        scene.render.image_settings.file_format = file_format
        scene.render.image_settings.color_mode = "RGB"
        scene.render.image_settings.quality = 98
        img = bpy.data.images.load(str(src_png), check_existing=False)
        try:
            img.save_render(filepath=str(dst_path), scene=scene)
        finally:
            bpy.data.images.remove(img)
        return dst_path

    def test_imbuf_orientation_and_formats_png_jpeg_webp(self):
        png_src = self.tmp_path / "quad.png"
        png_src.write_bytes(_encode_quadrant_png(80, 60))
        jpg_src = self._convert_with_blender(png_src, self.tmp_path / "quad.jpg", "JPEG")
        webp_src = self._convert_with_blender(png_src, self.tmp_path / "quad.webp", "WEBP")

        before_images = set(bpy.data.images.keys())
        out_dir = self.tmp_path / "crops"
        out_dir.mkdir()

        for fmt_label, path in (("PNG", png_src), ("JPEG", jpg_src), ("WEBP", webp_src)):
            with self.subTest(fmt=fmt_label):
                info = ic.inspect_image(path)
                self.assertEqual(info["format"], fmt_label)
                self.assertEqual(info["size"], [80, 60])
                self.assertEqual(info["decode_backend"], "imbuf")

                res = ic.crop_image(
                    path,
                    out_dir=out_dir,
                    boxes={
                        f"{fmt_label}_tl": [5, 5, 35, 25],
                        f"{fmt_label}_tr": [45, 5, 75, 25],
                        f"{fmt_label}_bl": [5, 35, 35, 55],
                        f"{fmt_label}_br": [45, 35, 75, 55],
                    },
                    backend="imbuf",
                )
                self.assertEqual(res["source"]["backend"], "imbuf")
                self.assertEqual(res["source"]["format"], fmt_label)

                tl = ic._decode_png_bytes(Path(res["crops"][0]["path"]).read_bytes())
                tr = ic._decode_png_bytes(Path(res["crops"][1]["path"]).read_bytes())
                bl = ic._decode_png_bytes(Path(res["crops"][2]["path"]).read_bytes())
                br = ic._decode_png_bytes(Path(res["crops"][3]["path"]).read_bytes())

                r_tl, g_tl, b_tl, _ = _pixel_at(tl, 15, 10)
                r_tr, g_tr, b_tr, _ = _pixel_at(tr, 15, 10)
                r_bl, g_bl, b_bl, _ = _pixel_at(bl, 15, 10)
                r_br, g_br, b_br, _ = _pixel_at(br, 15, 10)

                # Top-left red, top-right green, bottom-left blue, bottom-right yellow (no vertical flip)
                self.assertGreater(r_tl, 190)
                self.assertLess(g_tl, 60)
                self.assertLess(b_tl, 60)

                self.assertLess(r_tr, 60)
                self.assertGreater(g_tr, 190)
                self.assertLess(b_tr, 60)

                self.assertLess(r_bl, 60)
                self.assertLess(g_bl, 60)
                self.assertGreater(b_bl, 190)

                self.assertGreater(r_br, 190)
                self.assertGreater(g_br, 190)
                self.assertLess(b_br, 60)

        self.assertEqual(set(bpy.data.images.keys()), before_images)

    def test_imbuf_auto_split_and_overview_on_jpeg(self):
        sheet_png = self.tmp_path / "sheet.png"
        sheet_png.write_bytes(_encode_divider_sheet_png(240, 160))
        sheet_jpg = self._convert_with_blender(sheet_png, self.tmp_path / "sheet.jpg", "JPEG")

        out_dir = self.tmp_path / "sheet_out"
        out_dir.mkdir()
        ov = ic.image_overview(sheet_jpg, out_dir=out_dir, max_dim=160, backend="auto")
        self.assertEqual(ov["source"]["backend"], "imbuf")
        self.assertEqual(len(ov["panels"]), 4)
        self.assertTrue(Path(ov["overview"]["path"]).is_file())

        split_res = ic.split_sheet(
            sheet_jpg,
            out_dir=out_dir,
            mode="auto",
            names=["p1", "p2", "p3", "p4"],
            trim=True,
            backend="auto",
        )
        self.assertEqual(split_res["source"]["backend"], "imbuf")
        self.assertEqual(len(split_res["panels"]), 4)


if __name__ == "__main__":
    result = unittest.main(verbosity=2, exit=False)
    raise SystemExit(0 if result.result.wasSuccessful() else 1)
