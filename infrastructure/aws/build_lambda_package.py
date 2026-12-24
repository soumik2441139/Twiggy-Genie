"""Build a clean, non-duplicated AWS Lambda Python 3.12 ARM64 deployment ZIP locally.

Does NOT upload or modify AWS resources.
"""

import shutil
import subprocess
import zipfile
from pathlib import Path

EXCLUDED_APP_MODULES = frozenset(
    {
        "export_contracts.py",
        "ingest.py",
        "maintenance.py",
        "query_plans.py",
    }
)
FORBIDDEN_PREFIXES = (
    "app/app/",
    "alembic/",
    "alembic-",
    "mako/",
    "mako-",
    "tests/",
    "data/",
    ".internal/",
    ".env",
)
EXCLUDED_RUNTIME_PREFIXES = (
    "alembic/",
    "alembic-",
    "mako/",
    "mako-",
    "bin/",
)


def build_package(repo_root: Path) -> dict[str, int]:
    backend_dir = repo_root / "backend"
    dist_dir = repo_root / "dist"
    pkg_dir = dist_dir / "lambda_pkg"
    req_file = dist_dir / "requirements.txt"
    zip_path = dist_dir / "twiggy-lambda.zip"

    dist_dir.mkdir(parents=True, exist_ok=True)
    if pkg_dir.exists():
        shutil.rmtree(pkg_dir)
    pkg_dir.mkdir(parents=True)

    subprocess.run(
        [
            "uv",
            "export",
            "--locked",
            "--no-dev",
            "--no-hashes",
            "--no-emit-project",
            "--output-file",
            str(req_file),
        ],
        cwd=backend_dir,
        check=True,
    )
    subprocess.run(
        [
            "uv",
            "pip",
            "install",
            "--offline",
            "--no-compile",
            "--python-platform",
            "aarch64-manylinux_2_28",
            "--python-version",
            "3.12",
            "--only-binary",
            ":all:",
            "--target",
            str(pkg_dir),
            "-r",
            str(req_file),
        ],
        cwd=backend_dir,
        check=True,
    )

    target_app = pkg_dir / "app"
    target_app.mkdir(parents=True, exist_ok=True)
    for src in sorted((backend_dir / "app").glob("*.py")):
        if src.name in EXCLUDED_APP_MODULES:
            continue
        shutil.copy2(src, target_app / src.name)

    if zip_path.exists():
        zip_path.unlink()

    file_count = 0
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in sorted(pkg_dir.rglob("*")):
            if not item.is_file():
                continue
            rel = item.relative_to(pkg_dir).as_posix()
            if (
                "__pycache__" in rel
                or rel.endswith((".pyc", ".pyo"))
                or rel == ".lock"
                or any(rel.startswith(p) for p in EXCLUDED_RUNTIME_PREFIXES)
            ):
                continue
            if any(rel.startswith(p) for p in FORBIDDEN_PREFIXES):
                raise RuntimeError(f"Forbidden path detected in Lambda package: {rel}")
            zf.write(item, rel)
            file_count += 1

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        if "app/lambda_handler.py" not in names:
            raise RuntimeError("Missing app/lambda_handler.py in Lambda package")
        if any(n.startswith("app/app/") for n in names):
            raise RuntimeError("Duplicate app/app/ nesting detected in Lambda package")
        if any(n.startswith(("alembic/", "mako/")) for n in names):
            raise RuntimeError("Migration-only dependencies found in Lambda package")

    return {"files": file_count, "zip_bytes": zip_path.stat().st_size}


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    stats = build_package(root)
    print(
        f"Built clean Lambda artifact: {stats['files']} files, {stats['zip_bytes']} bytes"
    )


if __name__ == "__main__":
    main()
