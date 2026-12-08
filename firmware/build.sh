#!/usr/bin/env bash
# Build check-out's Aurora firmware in the QMK container (nothing installed on
# the host). QMK is pinned so a rebuild gives the same firmware.
# Output: firmware/build/momokai_aurora_checkout.hex
set -euo pipefail

QMK_REF="261e936c14c7b732a2fd6c9bd2a5ac4f405a987f"
IMAGE="ghcr.io/qmk/qmk_cli"
HERE="$(cd "$(dirname "$0")" && pwd)"
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/check-out/qmk_firmware"
OUT="$HERE/build"

if [ ! -d "$CACHE/.git" ]; then
  mkdir -p "$CACHE"
  git -C "$CACHE" init -q
  git -C "$CACHE" remote add origin https://github.com/qmk/qmk_firmware
fi
if [ "$(git -C "$CACHE" rev-parse -q --verify HEAD || true)" != "$QMK_REF" ]; then
  git -C "$CACHE" fetch -q --depth 1 origin "$QMK_REF"
  git -C "$CACHE" checkout -q --force "$QMK_REF"
  git -C "$CACHE" submodule update -q --init --depth 1 lib/lufa lib/printf
fi

DEST="$CACHE/keyboards/momokai/aurora/keymaps/checkout"
rm -rf "$DEST"
cp -r "$HERE/aurora/keymaps/checkout" "$DEST"

docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$CACHE:/qmk_firmware" -w /qmk_firmware "$IMAGE" \
  bash -c 'git config --global --add safe.directory /qmk_firmware && qmk compile -kb momokai/aurora -km checkout'

mkdir -p "$OUT"
cp "$CACHE/momokai_aurora_checkout.hex" "$OUT/"
echo "==> $OUT/momokai_aurora_checkout.hex"
