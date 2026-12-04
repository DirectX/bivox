#!/usr/bin/env bash
# Live mic test for BiVox (M6+): dev checkout, no deb install required.
# The rust ONNX worker is the runtime; models come from (in order):
#   BIVOX_MODELS_DIR env > /usr/share/bivox/models.d manifests > <repo>/models
# Usage:
#   scripts/mic_test.sh              # run core+hotkey from the dev tree
#   scripts/mic_test.sh --list       # list PipeWire capture sources
#   MIC=alsa_input.usb-... scripts/mic_test.sh   # pin a source
set -euo pipefail
cd "$(dirname "$0")/.."
BIN=core/target/release
[ -x "$BIN/bivox-core" ] || (cd core && cargo build --release)
[ -x asr-rs/target/release/asr-worker ] || (cd asr-rs && cargo build --release)

if [ "${1:-}" = "--list" ]; then
  pactl list short sources
  exit 0
fi

# models: dev tree fallback when no packs are installed
MODELS=()
if [ -d models/onnx/streaming ]; then
  MODELS=(--models "$PWD/models")
fi
[ -n "${BIVOX_MODELS_DIR:-}" ] && MODELS=(--models "$BIVOX_MODELS_DIR")

pkill -x bivox-core 2>/dev/null || true
pkill -f '[a]sr-worke' 2>/dev/null || true
sleep 0.3

EXTRA=()
[ -n "${MIC:-}" ] && EXTRA=(--input "$MIC")
mkdir -p runs

echo "starting dev bivox-core — tray icon should appear; sessions via tray or:"
echo "  $BIN/bivox-ctl toggle auto   # start/stop (D-009 auto mode)"
echo "  $BIN/bivox-ctl status | doctor"
echo "Right-Alt PTT: hotkey watcher via sg input (log runs/hotkey.log)"
(sg input -c "$BIN/bivox-hotkey" >>runs/hotkey.log 2>&1 &) || true

# core spawns the rust worker itself (config worker_backend=rust,
# worker_binary defaults to <repo>/asr-rs/target/release/asr-worker)
exec "$BIN/bivox-core" --config config.toml ${MODELS[@]+"${MODELS[@]}"} "${EXTRA[@]+"${EXTRA[@]}"}"
