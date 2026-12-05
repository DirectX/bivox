#!/usr/bin/env bash
# M6.2: build bivox_*.deb (code) + bivox-models_*.deb (data) — split pkgs,
# amd64, CPU-only ORT (D-015..D-018). Re-runnable.
set -euo pipefail
cd "$(dirname "$0")/.."
REPO=$PWD
VER=${BIVOX_VERSION:-0.2.7}
export BIVOX_VERSION="$VER"
# models package version — bumps ONLY when the model payload hash changes
STATE_DIR=$REPO/packaging
mkdir -p $STATE_DIR
[ -f $STATE_DIR/models.ver ] || [ ! -f dist/models.ver ] || mv dist/models.ver dist/models.sha256 $STATE_DIR/ 2>/dev/null || true
MODELS_VER=${BIVOX_MODELS_VERSION:-$(cat $STATE_DIR/models.ver 2>/dev/null || echo 0.2.6)}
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
install -m755 core/target/release/bivox-capture    $C/usr/bin/
install -m755 asr-rs/target/release/asr-worker     $C/usr/bin/bivox-asr-worker
install -m644 LICENSE $C/usr/share/doc/bivox/copyright 2>/dev/null || echo "MIT" > $C/usr/share/doc/bivox/copyright
install -m644 tools/atspi_inject.py $C/usr/share/bivox/atspi_inject.py
[ -f packaging/models.url ] && install -m644 packaging/models.url $C/usr/share/bivox/models.url || true

cat > $C/usr/share/bivox/config.toml <<'X'
# BiVox system config (edit and restart: systemctl --user restart bivox-core bivox-hotkey)
[core]
ptt_mode = "auto"            # "auto" | "hold"
ptt_hotkey = "right-alt"
release_delay_ms = 1500
endpoint_ms = 600
autostart_patcher = "auto"   # "" off | "auto" focused app | "<app name>"
patcher_python = "/usr/bin/python3"
patcher_script = "/usr/share/bivox/atspi_inject.py"
worker_backend = "rust"      # "rust" (ort CPU) | "python" (dev)
worker_binary = "/usr/bin/bivox-asr-worker"

[worker]
models_dir = ""        # empty = pick from /usr/share/bivox/models.d manifests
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
mkdir -p $C/etc/xdg/autostart
cat > $C/etc/xdg/autostart/bivox-setup.desktop <<'X'
[Desktop Entry]
Type=Application
Name=BiVox service setup
Comment=Enable BiVox user services once
Exec=sh -c "systemctl --user enable --now bivox-core bivox-hotkey 2>/dev/null; exit 0"
X-TerminalArg=false
NoDisplay=true
X

cat > $C/DEBIAN/control <<X
Package: bivox
Version: $VER
Architecture: amd64
Maintainer: denis <denis@ryzen>
Depends: libpipewire-0.3-0t64, pipewire-bin, wl-clipboard, python3, python3-gi, python3-pyatspi, libasound2t64
Recommends: bivox-models-ru-en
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
if [ -e /proc/sys/kernel/modprobe ] && ! lsmod | grep -q '^uinput'; then
  modprobe uinput || true
fi
udevadm control --reload-rules 2>/dev/null || true
udevadm trigger 2>/dev/null || true

# dependency health check (dpkg -i does NOT resolve Depends — warn loudly)
MISS=""
for dep in wl-clipboard python3-pyatspi python3-gi; do
  case "$dep" in
    wl-clipboard) command -v wl-copy >/dev/null || MISS="$MISS $dep";;
    python3-pyatspi) /usr/bin/python3 -c "import pyatspi" 2>/dev/null || MISS="$MISS $dep";;
    python3-gi) /usr/bin/python3 -c "import gi" 2>/dev/null || MISS="$MISS $dep";;
  esac
done
if [ -n "$MISS" ]; then
  echo "BiVox: installing missing runtime deps:$MISS ..."
  if apt-get install -y --no-install-recommends $MISS 2>/dev/null; then
    echo "BiVox: deps installed ✓"
  else
    echo "BiVox: AUTO-INSTALL FAILED — run manually:  sudo apt install$MISS"
  fi
fi
if [ ! -d /usr/share/bivox/models-ru-en/onnx/streaming ] \
   && ! ls /usr/share/bivox/models.d/*.toml >/dev/null 2>&1; then
  echo "BiVox: models NOT installed — tray icon will be RED until you run:"
  echo "  sudo apt install ./bivox-models-ru-en_*_all.deb"
fi
# activate services in the CURRENT user session (postinst runs as root via
# sudo; SUDO_USER carries the desktop login). Best-effort — autostart enabler
# covers the case where this fails (no active session, ssh install, etc).
# desktop user: SUDO_USER when via sudo; otherwise the owner of the single
# active /run/user/<uid> (covers "apt install" from a ROOT shell)
TARGET="${SUDO_USER:-}"
if [ -z "$TARGET" ]; then
  UID_N=$(ls -1 /run/user 2>/dev/null | grep -E '^[0-9]+$' | sort -n | head -1)
  [ -n "$UID_N" ] && TARGET=$(getent passwd "$UID_N" | cut -d: -f1)
fi
if [ -n "$TARGET" ]; then
  UDIR=$(loginctl user-status "$TARGET" 2>/dev/null | awk '/Manager:/{print $2}' | head -1)
  UDIR=${UDIR:-/run/user/$(id -u "$TARGET")}
  if sudo -u "$TARGET" XDG_RUNTIME_DIR=$UDIR \
       systemctl --user enable --now bivox-core bivox-hotkey 2>/dev/null; then
    echo "BiVox: services enabled+started in $TARGET session ✓"
  else
    echo "BiVox: could NOT auto-start services in $TARGET session — run in your desktop terminal:"
    echo "    systemctl --user enable --now bivox-core bivox-hotkey"
  fi
fi
cat <<MSG

BiVox $VER installed.
  • Hotkey group (once):  sudo usermod -aG input ${SUDO_USER:-$USER}   # (your desktop user)   then RE-LOGIN.
  • (Re)start / re-activate at any time:
        systemctl --user restart --now bivox-core bivox-hotkey
    — safe to run after every install/upgrade; prints nothing on success.
  • Tray icon: right-click → 🧠 Model / 🎤 Input device menus.
  • Test dictation in a GTK editor (GNOME Text Editor / gedit):
        sudo apt install gnome-text-editor
    Electron apps (VS Code, Chrome, Telegram) expose unreliable a11y text
    trees — injection there is best-effort; GNOME Terminal refuses
    synthetic input by design. Apps opened BEFORE this install are
    invisible to AT-SPI — restart them once.
  • Diagnose anything:  bivox-ctl doctor
MSG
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

echo "== models package hash gate =="
# D-022 lesson: hash the WHOLE package (payload + control + manifest), not
# just ONNX — a metadata-only change (e.g. Depends: = -> >=) still produces a
# different .deb and MUST force a rebuild, else a broken package is pinned
# "UNCHANGED" forever.
MHASH=$(cat models/onnx/streaming/v4_rnnt_dynamic_stream_step.onnx \
         models/onnx/streaming/v4_rnnt_dynamic_stream_frontend.onnx \
         models/onnx/streaming/v4_rnnt_dynamic_e2e_decoder.onnx \
         models/onnx/streaming/v4_rnnt_dynamic_e2e_joint.onnx \
         models/onnx/streaming/v4_rnnt_dynamic_raw_decoder.onnx \
         models/onnx/streaming/v4_rnnt_dynamic_raw_joint.onnx \
         models/onnx/streaming/v4_rnnt_dynamic_e2e_tokenizer.model \
         models/onnx/streaming/v4_rnnt_dynamic_raw_tokenizer.model \
         models/onnx/streaming/v4_rnnt_dynamic.streaming.json \
         models/onnx/streaming/streaming.json \
         models/onnx/streaming/v4_rnnt_dynamic.yaml \
         models/onnx/vad/vad.onnx models/onnx/vad/vad.yaml \
         models/onnx/golden/mel_filters.f32 models/onnx/golden/window_hann320.f32 \
         models/onnx/golden/tokenizer_e2e.json models/onnx/golden/tokenizer_raw.json \
         packaging/models.control.in packaging/models.manifest.toml \
         | sha256sum | cut -d" " -f1)
# v0.2.13 lesson: content-only hashing missed a FILE-MODE regression
# (manifest shipped 600 = unreadable by core user). Hash modes too.
MMODES=$(stat -c '%a %n' \
         models/onnx/streaming/v4_rnnt_dynamic_stream_step.onnx \
         models/onnx/vad/vad.onnx models/onnx/golden/mel_filters.f32 \
         packaging/models.control.in packaging/models.manifest.toml \
         | sha256sum | cut -d" " -f1)
MHASH="${MHASH}-${MMODES}"
PREV=$(cat $STATE_DIR/models.sha256 2>/dev/null || echo "")
if [ "${BIVOX_MODELS_SHIP:-0}" = 1 ]; then
  # content unchanged but this version was never attached to a GitHub release
  # (models.shipped.ver mismatch) — rebuild AS-IS, no version bump
  echo "models v$MODELS_VER not yet shipped — rebuilding without bump"
  SKIP_MODELS=0
elif [ "$MHASH" = "$PREV" ] && [ "${BIVOX_FORCE_MODELS:-0}" != 1 ]; then
  echo "models UNCHANGED ($MHASH) — skipping build (v$MODELS_VER current)"
  SKIP_MODELS=1
else
  # bump the last numeric component so apt sees a strictly newer package
  NEW_VER=$(awk -F. -v OFS=. '{$NF=$NF+1; print}' <<< "$MODELS_VER")
  echo "models CHANGED (${PREV:-none} -> $MHASH) — v$MODELS_VER -> v$NEW_VER, rebuilding"
  MODELS_VER="$NEW_VER"
  SKIP_MODELS=0
  echo "$MHASH" > $STATE_DIR/models.sha256
  echo "$MODELS_VER" > $STATE_DIR/models.ver
fi

if [ "$SKIP_MODELS" = 0 ]; then
echo "== models package =="
M=$BUILD/models-ru-en
mkdir -p $M/DEBIAN
mkdir -p $M/usr/share/bivox/models-ru-en/onnx/{streaming,vad,golden}
mkdir -p $M/usr/share/bivox/models.d
SD=$M/usr/share/bivox/models-ru-en/onnx/streaming
# Rust worker needs ONLY these (full-context 'whole'/'advance' graphs excluded)
for f in v4_rnnt_dynamic_stream_step.onnx v4_rnnt_dynamic_stream_frontend.onnx \
         v4_rnnt_dynamic_e2e_decoder.onnx v4_rnnt_dynamic_e2e_joint.onnx \
         v4_rnnt_dynamic_raw_decoder.onnx v4_rnnt_dynamic_raw_joint.onnx \
         v4_rnnt_dynamic_e2e_tokenizer.model v4_rnnt_dynamic_raw_tokenizer.model \
         v4_rnnt_dynamic.streaming.json streaming.json v4_rnnt_dynamic.yaml; do
  cp models/onnx/streaming/$f $SD/
done
cp models/onnx/vad/vad.onnx models/onnx/vad/vad.yaml $M/usr/share/bivox/models-ru-en/onnx/vad/
for f in mel_filters.f32 window_hann320.f32 tokenizer_e2e.json tokenizer_raw.json; do
  cp models/onnx/golden/$f $M/usr/share/bivox/models-ru-en/onnx/golden/
done
install -m644 packaging/models.manifest.toml $M/usr/share/bivox/models.d/ru-en.toml
# control from tracked template; inject dynamic Version after Package line
sed "s/^Package: bivox-models-ru-en$/&\nVersion: $MODELS_VER/" \
    packaging/models.control.in > $M/DEBIAN/control

fi
echo "$SKIP_MODELS" > $OUT/models.built   # transient build flag (dist/ is gitignored)

echo "== build debs =="
dpkg-deb --build --root-owner-group $C $OUT/bivox_${VER}_amd64.deb
if [ "$SKIP_MODELS" = 0 ]; then
  dpkg-deb --build --root-owner-group $M $OUT/bivox-models-ru-en_${MODELS_VER}_all.deb
fi
(cd $OUT && rm -f SHA256SUMS && sha256sum bivox_*.deb bivox-models-*_*.deb > SHA256SUMS)
ls -la $OUT
echo "== contents =="
dpkg-deb -c $OUT/bivox_${VER}_amd64.deb | awk '{print $6}' | head -20
if [ "$SKIP_MODELS" = 0 ]; then
  dpkg-deb -c $OUT/bivox-models-ru-en_${MODELS_VER}_all.deb | awk '{print $6, $1}' | head -16
fi
