#!/usr/bin/env bash
# M2 visual demo: bivox-core spawns a worker that replays the mixed ru→en
# fixture over and over; the overlay should light up with live text, commit
# lines land in runs/commits.jsonl. Ctrl-C exits both.
set -euo pipefail
cd "$(dirname "$0")/.."
BIN=core/target/debug
pkill -f 'bivox_asr.worker' 2>/dev/null || true
pkill -f 'bivox-core' 2>/dev/null || true
sleep 0.3
exec "$BIN/bivox-core" --worker-extra \
  --wav samples/mixed_tail_silence.wav --speed 1 --auto-ctl --exit-after 0.5
