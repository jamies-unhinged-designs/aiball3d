# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the reproducible unified AIBALL 3D Blender add-on release archive."""

import argparse
import hashlib
import io
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import aiball3d

VERSION = aiball3d.__version__
ADDON_PACKAGE = "astra_blender_bridge"
FIXED_ZIP_TIME = (2026, 11, 17, 0, 0, 0)
FILE_ATTR = 0o100644 << 16

FORBIDDEN_ARCHIVE_MARKERS = (
    "AI/",
    "AGENTS.md",
    "BlenderAIToolkit_",
    "__pycache__",
    ".pyc",
    ".pyo",
    ".blend",
    "addon/aiball3d",
    "tools/reference_",
    "BLENDER_STEP1B",
    "/tests/",
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parent


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_deterministic_entry(archive: ZipFile, arcname: str, data: bytes) -> None:
    info = ZipInfo(filename=arcname, date_time=FIXED_ZIP_TIME)
    info.compress_type = ZIP_DEFLATED
    info.external_attr = FILE_ATTR
    archive.writestr(info, data, compress_type=ZIP_DEFLATED)


def _collect_unified_addon_entries(root: Path) -> list[tuple[str, bytes]]:
    entries: list[tuple[str, bytes]] = []
    seen: set[str] = set()

    def add_bytes(arc_rel: str, payload: bytes, src_label: str) -> None:
        arcname = f"{ADDON_PACKAGE}/{arc_rel}"
        for marker in FORBIDDEN_ARCHIVE_MARKERS:
            if marker in arcname or marker in src_label:
                raise ValueError(f"Refusing to package forbidden path: {src_label}")
        if arcname in seen:
            raise ValueError(f"Duplicate archive entry: {arcname}")
        seen.add(arcname)
        entries.append((arcname, payload))

    def add_file(src_rel: str, arc_rel: str | None = None) -> None:
        target_rel = arc_rel or src_rel
        src_path = root / src_rel
        add_bytes(target_rel, src_path.read_bytes(), src_rel)

    astra_root = "bridge/astra_blender_bridge"
    for name in ("__init__.py", "api.py", "transport.py"):
        add_file(f"{astra_root}/addon/astra_blender_bridge/{name}", name)

    for name in ("mcp_server.py", "recovery.py", "setup_codex.py", "setup_windows.bat"):
        add_file(f"{astra_root}/{name}", name)

    for rel in ("CHANGELOG.md", "LICENSE", "README.md", "setup_aiball3d.py"):
        add_file(rel)

    for rel in ("docs/TOOLS_REFERENCE.md", "docs/HANDS_FREE_SETUP.md"):
        add_file(rel)

    for path in sorted((root / "aiball3d").rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        add_file(path.relative_to(root).as_posix())

    for path in sorted((root / "examples").glob("*.py")):
        add_file(path.relative_to(root).as_posix())

    for path in sorted((root / "skills").glob("*/SKILL.md")):
        add_file(path.relative_to(root).as_posix())

    for path in sorted((root / "prompts").rglob("*.md")):
        add_file(path.relative_to(root).as_posix())

    entries.sort(key=lambda item: item[0])
    return entries


def build_release(output_dir: Path | None = None, *, root: Path | None = None) -> dict[str, Path]:
    """Create the reproducible unified AIBALL 3D add-on ZIP in ``output_dir``."""
    repo_root = (root or _repo_root()).resolve()
    out_dir = (output_dir or (repo_root / "dist")).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    addon_entries = _collect_unified_addon_entries(repo_root)
    addon_zip_path = out_dir / f"aiball3d-{VERSION}.zip"
    buf = io.BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as archive:
        for arcname, data in addon_entries:
            _write_deterministic_entry(archive, arcname, data)
    payload = buf.getvalue()
    with ZipFile(io.BytesIO(payload), "r") as check:
        corrupt = check.testzip()
        if corrupt is not None:
            raise RuntimeError(f"Corrupt entry in add-on ZIP: {corrupt}")
    addon_zip_path.write_bytes(payload)

    return {
        "addon_zip": addon_zip_path,
        "release_zip": addon_zip_path,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Directory where the add-on ZIP archive is written (default: ./dist)",
    )
    args = parser.parse_args(argv)
    artifacts = build_release(args.output_dir)
    path = artifacts["addon_zip"]
    digest = _sha256(path.read_bytes())
    print(f"{path}  sha256={digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
