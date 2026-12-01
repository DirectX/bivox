#!/usr/bin/env bash
# M6.2: build bivox_*.deb (code) + bivox-models_*.deb (data) — split pkgs,
# amd64, CPU-only ORT (D-015..D-018). Re-runnable.
set -euo pipefail
cd "$(dirname "$0")/.."
REPO=$PWD
VER=${BIVOX_VERSION:-0.2.0}
OUT=$REPO/dist
BUILD=$OUT/build
export PATH=$HOME/.cargo/bin:$PATH

echo "== build release binaries =="
(cd core && cargo build --release)
(cd asr-rs && cargo build --release)

rm -rf "$BUILD"
mkdir -p "$BUILD"/{code,models}

echo "== code package =="
C=$BUILD/code
mkdir -p $C/DEBIAN
mkdir -p $C/usr/bin $C/usr/share/bivox $C/usr/share/doc/bivox $C/lib/udev/rules.d $C/usr/lib/modules-load.d
install -m755 core/target/release/bivox-core       $C/usr/bin/
install -m755 core/target/release/bivox-ctl        $C/usr/bin/
install -m755 core/target/release/bivox-hotkey     $C/usr/bin/
install -m755 asr-rs/target/release/asr-worker     $C/usr/bin/bivox-asr-worker
install -m644 LICENSE $C/usr/share/doc/bivox/copyright 2>/dev/null || echo "MIT" > $C/usr/share/doc/bivox/copyright

cat > $C/usr/share/bivox/config.toml <<'X'
# BiVox system config (edit and restart: systemctl --user restart bivox-core)
[core]
ptt_mode = "auto"            # "auto" | "hold"
ptt_hotkey = "right-alt"
release_delay_ms = 1500
endpoint_ms = 600
autostart_patcher = "auto"   # "" off | "auto" focused app | "<app name>"
patcher_python = "/usr/bin/python3"
worker_backend = "rust"      # "rust" (ort CPU) | "python" (dev)
worker_binary = "/usr/bin/bivox-asr-worker"

[worker]
models_dir = "/usr/share/bivox/models"
ctx_ms = 320
vad_thresh = 0.5
vad_thresh_lo = 0.35
vad_win_s = 2.0
input = ""
X

# systemd user units (template @HOME@ is not expanded by systemd; use %h-free paths)
mkdir -p $C/usr/lib/systemd/user
sed "s|@REPO@|/usr|g" systemd/bivox-core.service.in \
  | sed "s|@REPO@/config.toml|/usr/share/bivox/config.toml|g" > $C/usr/lib/systemd/user/bivox-core.service
sed "s|@REPO@|/usr|g" systemd/bivox-hotkey.service.in > $C/usr/lib/systemd/user/bivox-hotkey.service

cat > $C/lib/udev/rules.d/99-bivox.rules <<'X'
# BiVox: virtual keyboard access for the 'input' group
KERNEL=="uinput", GROUP="input", MODE="0660", TAG+="uaccess"
# BiVox: let the desktop user read raw key events (Right-Alt hotkey detection)
SUBSYSTEM=="input", KERNEL=="event*", TAG+="uaccess"
X
echo uinput > $C/usr/lib/modules-load.d/bivox.conf

cat > $C/DEBIAN/control <<X
Package: bivox
Version: $VER
Architecture: amd64
Maintainer: denis <denis@ryzen>
Depends: libpipewire-0.3-0t64, wl-clipboard, python3, python3-gi, python3-pyatspi, libasound2t64
Recommends: bivox-models
Priority: optional
Section: utils
Description: BiVox — ru/en live voice dictation into the focused app
 All-local streaming speech-to-text (GigaAM-v4 via ONNX Runtime, CPU),
 Right-Alt push-to-talk with auto/hold session modes, tray color FSM,
 AT-SPI verified text injection. Includes core/ctl/hotkey/asr-worker
 binaries, systemd user units, udev rules and system config.
X
cat > $C/DEBIAN/postinst <<'X'
#!/bin/bash
set -e
systemctl daemon-reload || true
# udev rules picked up on next trigger; uinput module loaded via modules-load.d
if [ -e /proc/sys/kernel/modprobe ] && ! lsmod | grep -q '^uinput'; then
  modprobe uinput || true
fi
udevadm control --reload-rules 2>/dev/null || true
udevadm trigger 2>/dev/null || true
echo "BiVox installed. Add yourself to the 'input' group if not yet:"
echo "  sudo usermod -aG input \$USER   (then re-login)"
echo "Enable per-user services after login:"
echo "  systemctl --user enable --now bivox-core bivox-hotkey"
echo "  (units: /usr/lib/systemd/user/*.service)"
exit 0
X
cat > $C/DEBIAN/prerm <<'X'
#!/bin/bash
systemctl --user disable bivox-core bivox-hotkey 2>/dev/null || true
pkill -x bivox-core 2>/dev/null || true
pkill -f '[b]ivox_asr[.]worker' 2>/dev/null || true
pkill -x bivox-asr-worker 2>/dev/null || true
pkill -x bivox-hotkey 2>/dev/null || true
exit 0
X
chmod 755 $C/DEBIAN/postinst $C/DEBIAN/prerm

echo "== models package =="
M=$BUILD/models
mkdir -p $M/DEBIAN
mkdir -p $M/usr/share/bivox/models/onnx/{streaming,vad,golden}
SD=$M/usr/share/bivox/models/onnx/streaming
# Rust worker needs ONLY these (full-context 'whole'/'advance' graphs excluded)
for f in v4_rnnt_dynamic_stream_step.onnx v4_rnnt_dynamic_stream_frontend.onnx \
         v4_rnnt_dynamic_e2e_decoder.onnx v4_rnnt_dynamic_e2e_joint.onnx \
         v4_rnnt_dynamic_raw_decoder.onnx v4_rnnt_dynamic_raw_joint.onnx \
         v4_rnnt_dynamic_e2e_tokenizer.model v4_rnnt_dynamic_raw_tokenizer.model \
         v4_rnnt_dynamic.streaming.json streaming.json v4_rnnt_dynamic.yaml; do
  cp models/onnx/streaming/$f $SD/
done
cp models/onnx/vad/vad.onnx models/onnx/vad/vad.yaml $M/usr/share/bivox/models/onnx/vad/
for f in mel_filters.f32 window_hann320.f32 tokenizer_e2e.json tokenizer_raw.json; do
  cp models/onnx/golden/$f $M/usr/share/bivox/models/onnx/golden/
done
cat > $M/DEBIAN/control <<X
Package: bivox-models
Version: $VER
Architecture: all
Maintainer: denis <denis@ryzen>
Depends: bivox (= $VER)
Priority: optional
Section: utils
Description: BiVox ONNX model data (GigaAM-v4 RNN-T streaming + VAD)
 Streaming ASR graphs, tokenizer tables, VAD graph and golden frontend
 tables required by /usr/bin/bivox-asr-worker. Weights redistributed
 under MIT license (GigaAM, salute-developers).
X

echo "== build debs =="
dpkg-deb --build --root-owner-group $C $OUT/bivox_${VER}_amd64.deb
dpkg-deb --build --root-owner-group $M $OUT/bivox-models_${VER}_all.deb
(cd $OUT && sha256sum bivox_*.deb bivox-models_*.deb > SHA256SUMS)
echo "== portable tarball =="
tar -C $BUILD -c --zstd -f $OUT/bivox-${VER}-portable.tar.zst code models
(cd $OUT && sha256sum bivox-*.tar.zst >> SHA256SUMS)
ls -la $OUT
echo "== contents =="
dpkg-deb -c $OUT/bivox_${VER}_amd64.deb | awk '{print $6}' | head -20
dpkg-deb -c $OUT/bivox-models_${VER}_all.deb | awk '{print $6, $1}' | head -16
