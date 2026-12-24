"""Reproducible local ARM64 Lambda package builder for twiggy-genie-stream (Lambda Web Adapter).

Builds dist/twiggy-genie-stream.zip locally WITHOUT uploading to AWS or modifying cloud state.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
GENIE_DIR = REPO_ROOT / "genie"
BUILD_DIR = REPO_ROOT / "dist" / "genie_stream_build"
ZIP_PATH = REPO_ROOT / "dist" / "twiggy-genie-stream.zip"

EXCLUDED_RUNTIME_PREFIXES = (
    "alembic/",
    "alembic-",
    "mako/",
    "mako-",
    "pytest",
    "ruff",
    "mypy",
)
FORBIDDEN_PREFIXES = (
    "genie/genie/",
    "tests/",
    "data/",
    ".internal/",
    ".env",
    "alembic/",
    "mako/",
)

RUN_SH = """#!/bin/bash
set -euo pipefail
exec python -m uvicorn genie.api:app --host 0.0.0.0 --port "${PORT:-8080}"
"""


def build() -> Path:
    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR)
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    ZIP_PATH.parent.mkdir(parents=True, exist_ok=True)

    # Export locked runtime dependencies from genie/pyproject.toml -> pip target for manylinux ARM64 py312.
    req_file = BUILD_DIR / "requirements.txt"
    subprocess.run(
        [
            "uv",
            "export",
            "--project",
            str(GENIE_DIR),
            "--no-dev",
            "--no-hashes",
            "--format",
            "requirements-txt",
            "-o",
            str(req_file),
        ],
        check=True,
    )
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--platform",
            "manylinux2014_aarch64",
            "--implementation",
            "cp",
            "--python-version",
            "3.12",
            "--only-binary=:all:",
            "--target",
            str(BUILD_DIR),
            "-r",
            str(req_file),
            "--quiet",
        ],
        check=True,
    )
    req_file.unlink()

    # Copy genie/ source cleanly once (no nested genie/genie/).
    target_genie = BUILD_DIR / "genie"
    target_genie.mkdir(parents=True, exist_ok=True)
    for py_file in sorted(GENIE_DIR.glob("*.py")):
        shutil.copy2(py_file, target_genie / py_file.name)

    run_script = BUILD_DIR / "run.sh"
    run_script.write_text(RUN_SH, encoding="utf-8", newline="\n")

    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(BUILD_DIR.rglob("*")):
            if path.is_dir() or "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            rel = path.relative_to(BUILD_DIR).as_posix()
            if any(rel.startswith(p) for p in EXCLUDED_RUNTIME_PREFIXES):
                continue
            info = zipfile.ZipInfo(rel)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if rel == "run.sh" else 0o644) << 16
            zf.writestr(info, path.read_bytes())

    with zipfile.ZipFile(ZIP_PATH, "r") as zf:
        names = zf.namelist()
        for bad in FORBIDDEN_PREFIXES:
            hits = [n for n in names if n.startswith(bad)]
            if hits:
                raise RuntimeError(f"Forbidden artifact in Genie ZIP: {hits[:3]}")
        if "run.sh" not in names or "genie/api.py" not in names:
            raise RuntimeError("Missing required entrypoints in Genie ZIP.")

    print(
        f"Built {ZIP_PATH} ({len(names)} files, {ZIP_PATH.stat().st_size:,} bytes) — NOT uploaded."
    )
    return ZIP_PATH


if __name__ == "__main__":
    build()
