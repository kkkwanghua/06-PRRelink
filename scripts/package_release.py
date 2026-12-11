from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from prrelink.version import __version__

DIST = ROOT / "dist"
STAGING = DIST / f"PRRelink-v{__version__}"


def main() -> None:
    if STAGING.exists():
        shutil.rmtree(STAGING)
    STAGING.mkdir(parents=True, exist_ok=True)

    files_to_copy = [
        "main.py",
        "PRRelink.command",
        "README.md",
        "CHANGELOG.md",
        "prrelink",
        "docs",
        "tests",
    ]

    for relative in files_to_copy:
        source = ROOT / relative
        if not source.exists():
            continue
        destination = STAGING / relative
        if source.is_dir():
            shutil.copytree(
                source,
                destination,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)

    archive_base = DIST / f"PRRelink-v{__version__}"
    zip_path = shutil.make_archive(str(archive_base), "zip", root_dir=DIST, base_dir=STAGING.name)
    print(zip_path)


if __name__ == "__main__":
    main()
