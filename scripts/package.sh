#!/usr/bin/env bash
# Builds build/lambda.zip for the three functions (Python 3.13, arm64) from uv.lock.
# The same inputs give the same bytes, so Terraform only redeploys when something changed.
set -euo pipefail
cd "$(dirname "$0")/.."

rm -rf build/package build/lambda.zip
mkdir -p build/package
uv export --quiet --frozen --no-dev --no-emit-project --output-file build/requirements.txt
uv pip install --quiet --requirements build/requirements.txt --target build/package \
  --python-platform aarch64-manylinux_2_28 --python-version 3.13 --only-binary :all: \
  --no-compile-bytecode
cp -R busontime build/package/
find build/package -name __pycache__ -prune -exec rm -rf {} +
# Not used at run time.
rm -rf build/package/{bin,adbc_driver_duckdb,_duckdb-stubs}

python3 - <<'PY'
import os, zipfile
from pathlib import Path

root = Path("build/package")
with zipfile.ZipFile("build/lambda.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        info = zipfile.ZipInfo(path.relative_to(root).as_posix(), (1980, 1, 1, 0, 0, 0))
        info.external_attr = 0o644 << 16
        info.compress_type = zipfile.ZIP_DEFLATED
        z.writestr(info, path.read_bytes())
size = os.path.getsize("build/lambda.zip") / 1e6
unzipped = sum(p.stat().st_size for p in root.rglob("*") if p.is_file()) / 1e6
print(f"build/lambda.zip: {size:.1f} MB, {unzipped:.1f} MB unzipped (Lambda allows 250)")
PY
