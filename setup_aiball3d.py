# SPDX-License-Identifier: GPL-3.0-or-later
"""Standard-library installer for the AIBALL 3D Python package.

Installs ``aiball3d`` into the active Python environment's site-packages
(``purelib``) or a chosen target directory without pip or network access.
"""

import argparse
from pathlib import Path
import shutil
import sys
import sysconfig

PACKAGE_NAME = "aiball3d"
PTH_NAME = "aiball3d.pth"


def _source_root() -> Path:
    return Path(__file__).resolve().parent


def _ignore_pyc(_directory: str, names: list[str]) -> list[str]:
    return [
        name for name in names
        if name == "__pycache__" or name.endswith((".pyc", ".pyo"))
    ]


def _validate_source(root: Path) -> Path:
    pkg = root / PACKAGE_NAME
    if not (pkg / "__init__.py").is_file() or not (pkg / "_compat.py").is_file():
        raise FileNotFoundError(
            f"Could not find {PACKAGE_NAME}/ package directory next to {__file__}"
        )
    return pkg


def default_target() -> Path:
    return Path(sysconfig.get_path("purelib"))


def install_package(
    *,
    source_root: Path | None = None,
    target_dir: Path | None = None,
    pth: bool = False,
) -> Path:
    root = (source_root or _source_root()).resolve()
    src_pkg = _validate_source(root)
    dest_dir = (target_dir or default_target()).expanduser().resolve()
    if dest_dir == root:
        raise ValueError("Target directory cannot be the source root itself.")
    dest_dir.mkdir(parents=True, exist_ok=True)

    dest_pkg = dest_dir / PACKAGE_NAME
    dest_pth = dest_dir / PTH_NAME

    if pth:
        if dest_pkg.is_symlink():
            dest_pkg.unlink()
        elif dest_pkg.is_dir():
            shutil.rmtree(dest_pkg)
        dest_pth.write_text(f"{root}\n", encoding="utf-8", newline="\n")
        return dest_pth

    if dest_pth.exists() or dest_pth.is_symlink():
        dest_pth.unlink()
    if dest_pkg.is_symlink():
        dest_pkg.unlink()
    elif dest_pkg.is_dir():
        shutil.rmtree(dest_pkg)
    shutil.copytree(src_pkg, dest_pkg, ignore=_ignore_pyc)
    return dest_pkg


def uninstall_package(*, target_dir: Path | None = None) -> list[Path]:
    dest_dir = (target_dir or default_target()).expanduser().resolve()
    removed: list[Path] = []
    dest_pkg = dest_dir / PACKAGE_NAME
    dest_pth = dest_dir / PTH_NAME
    if dest_pkg.is_symlink():
        dest_pkg.unlink()
        removed.append(dest_pkg)
    elif dest_pkg.is_dir():
        shutil.rmtree(dest_pkg)
        removed.append(dest_pkg)
    if dest_pth.exists() or dest_pth.is_symlink():
        dest_pth.unlink()
        removed.append(dest_pth)
    return removed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target",
        type=Path,
        help="Destination site-packages or scripts/modules directory (default: active purelib)",
    )
    parser.add_argument(
        "--pth",
        action="store_true",
        help="Install a .pth pointer to this folder instead of copying files",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate source layout and print target directory without modifying files",
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="Remove installed aiball3d package and .pth file from target directory",
    )
    args = parser.parse_args(argv)

    root = _source_root().resolve()
    _validate_source(root)
    dest_dir = (args.target or default_target()).expanduser().resolve()

    if args.check:
        print(f"Source package: {root / PACKAGE_NAME}")
        print(f"Target dir:     {dest_dir}")
        print(f"Python runtime: {sys.version.split()[0]}")
        if sys.version_info[:2] != (3, 13):
            print("Note: AIBALL 3D targets Blender 5.2 LTS / 5.3 (Python 3.13).")
        return 0

    if args.uninstall:
        removed = uninstall_package(target_dir=dest_dir)
        if removed:
            for item in removed:
                print(f"Removed: {item}")
        else:
            print(f"Nothing installed in {dest_dir}")
        return 0

    installed = install_package(source_root=root, target_dir=dest_dir, pth=args.pth)
    print(f"Installed AIBALL 3D to: {installed}")
    if sys.version_info[:2] != (3, 13):
        print("Note: AIBALL 3D targets Blender 5.2 LTS / 5.3 (Python 3.13).")
    print('Verify with: python -c "import aiball3d; print(aiball3d.__version__, aiball3d.__file__)"')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
