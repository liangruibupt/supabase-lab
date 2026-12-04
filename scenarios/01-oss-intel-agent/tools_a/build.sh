#!/usr/bin/env bash
# Build the oss-intel-tools Lambda zip for python3.12 / arm64. No deploy.
# Output: dist/oss-intel-tools.zip (gitignored).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
BUILD="$HERE/build"
DIST="$HERE/dist"
PY="${PYTHON:-python3.12}"

rm -rf "$BUILD"
mkdir -p "$BUILD/pkg" "$DIST"

# Linux arm64 wheels only, whatever the build host is. AL2023 (python3.12
# runtime) has glibc 2.34, so manylinux_2_28 and 2014 wheels both load.
"$PY" -m pip install --quiet --no-compile \
  --platform manylinux_2_28_aarch64 --platform manylinux2014_aarch64 \
  --implementation cp --python-version 3.12 --only-binary=:all: \
  --target "$BUILD/pkg" -r "$HERE/requirements.txt"

cp "$HERE/handler.py" "$BUILD/pkg/"

# Python's zipfile module: the box has no `zip` binary.
rm -f "$DIST/oss-intel-tools.zip"
# Top-level entries by glob so archive paths have no "./" prefix.
(cd "$BUILD/pkg" && "$PY" -m zipfile -c "$DIST/oss-intel-tools.zip" ./*)

echo "built $DIST/oss-intel-tools.zip ($(du -h "$DIST/oss-intel-tools.zip" | cut -f1))"
echo "handler: handler.lambda_handler  runtime: python3.12  architecture: arm64"
