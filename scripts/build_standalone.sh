#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
uv sync --frozen
uv pip install pyinstaller
uv run pyinstaller --noconfirm --clean xsxk-nuist.spec
mkdir -p dist/release
OS_NAME="${1:-$(uname -s | tr '[:upper:]' '[:lower:]')}"
ARCH_NAME="${2:-$(uname -m)}"
case "$OS_NAME" in
  windows*|mingw*|msys*|cygwin*) EXT=".exe" ; OS_TAG="windows" ;;
  darwin*|macos*) EXT="" ; OS_TAG="macos" ;;
  *) EXT="" ; OS_TAG="linux" ;;
esac
case "$ARCH_NAME" in
  x86_64|amd64) ARCH_TAG="x64" ;;
  aarch64|arm64) ARCH_TAG="arm64" ;;
  *) ARCH_TAG="$ARCH_NAME" ;;
esac
SRC="dist/xsxk-nuist${EXT}"
if [[ ! -f "$SRC" ]]; then
  # onefile may still be named without suffix on unix
  if [[ -f dist/xsxk-nuist ]]; then SRC="dist/xsxk-nuist"; fi
fi
OUT="dist/release/xsxk-nuist-${OS_TAG}-${ARCH_TAG}${EXT}"
cp "$SRC" "$OUT"
# keep a plain name for local convenience
cp "$SRC" "dist/release/xsxk-nuist${EXT}" 2>/dev/null || true
ls -lh dist/release
echo "Built $OUT"
