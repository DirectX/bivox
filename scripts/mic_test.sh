#!/usr/bin/env bash
# Live mic test for BiVox (M2 state): tray + overlay + worker on default mic.
# Usage:  scripts/mic_test.sh            — core with default input device
#         scripts/mic_test.sh --list     — show capture devices, then exit
#         MIC=3 scripts/mic_test.sh      — use PortAudio input index 3
set -euo pipefail
cd "$(dirname "$0")/.."
BIN=core/target/debug
[ -x "$BIN/bivox-core" ] || (cd core && cargo build)

if [ "${1:-}" = "--list" ]; then
  exec /home/denis/miniconda3/envs/bivox/bin/python -c \
    "import sounddevice as sd; \
     [print(i, d['name'], d['max_input_channels'],'ch') \
      for i,d in enumerate(sd.query_devices()) if d['max_input_channels']>0]"
fi

pkill -x bivox-core 2>/dev/null || true
pkill -f '[b]ivox_asr.worker' 2>/dev/null || true
sleep 0.3
EXTRA=()
[ -n "${MIC:-}" ] && EXTRA=(--input "$MIC")
echo "starting bivox-core (mic=${MIC:-default}) — tray icon should appear; sessions via tray menu or:"
echo "  $BIN/bivox-ctl toggle auto   # start/stop (D-009 auto mode)"
echo "  $BIN/bivox-ctl status"
echo "raw bus tap:    cd asr && PYTHONPATH=. /home/denis/miniconda3/envs/bivox/bin/python -m bivox_asr.ctl watch"
# Right-Alt watcher (needs group input; sg works pre-relog)
(sg input -c "$BIN/bivox-hotkey" >>runs/hotkey.log 2>&1 &) || true

if [ ${#EXTRA[@]} -gt 0 ]; then
  exec "$BIN/bivox-core" --worker-extra "${EXTRA[@]}"
else
  exec "$BIN/bivox-core"
fi
