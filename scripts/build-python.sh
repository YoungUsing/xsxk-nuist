#!/usr/bin/env bash
# Build standalone xsxk-nuist for the current platform.
# Usage:
#   bash scripts/build-python.sh
#   bash scripts/build-python.sh linux x64
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

OS_NAME="${1:-}"
ARCH_NAME="${2:-}"
if [[ -z "$OS_NAME" ]]; then
  OS_NAME="$(uname -s | tr '[:upper:]' '[:lower:]')"
fi
if [[ -z "$ARCH_NAME" ]]; then
  ARCH_NAME="$(uname -m)"
fi

case "$OS_NAME" in
  windows*|mingw*|msys*|cygwin*) EXT=".exe"; OS_TAG="windows" ;;
  darwin*|macos*) EXT=""; OS_TAG="macos" ;;
  *) EXT=""; OS_TAG="linux" ;;
esac
case "$ARCH_NAME" in
  x86_64|amd64) ARCH_TAG="x64" ;;
  aarch64|arm64) ARCH_TAG="arm64" ;;
  *) ARCH_TAG="$ARCH_NAME" ;;
esac

echo "==> repo: $ROOT"
echo "==> uv sync --frozen"
uv sync --frozen
echo "==> install pyinstaller"
uv pip install pyinstaller
VERSION="$(uv version --short)"
if [[ ! "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+([._-][0-9A-Za-z.-]+)?$ ]]; then
  echo "Invalid project version: $VERSION" >&2
  exit 1
fi
echo "==> pyinstaller packaging/pyinstaller/xsxk-nuist.spec"
uv run pyinstaller --noconfirm --clean packaging/pyinstaller/xsxk-nuist.spec

mkdir -p dist/release
SRC="dist/xsxk-nuist${EXT}"
if [[ ! -f "$SRC" && -f dist/xsxk-nuist ]]; then
  SRC="dist/xsxk-nuist"
fi
if [[ ! -f "$SRC" ]]; then
  echo "Build output not found under dist/" >&2
  exit 1
fi

OUT="dist/release/xsxk-nuist-v${VERSION}-${OS_TAG}-${ARCH_TAG}${EXT}"
cp "$SRC" "$OUT"
if [[ -z "$EXT" ]]; then
  chmod +x "$OUT" || true
fi

echo
echo "Built:"
ls -lh dist/release
echo "Primary: $OUT"
echo "Run: ./$OUT"
