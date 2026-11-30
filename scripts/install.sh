#!/usr/bin/env bash
# BiVox installer (idempotent). Safe to re-run. sudo only for system rules.
set -euo pipefail
cd "$(dirname "$0")/.."
REPO=$PWD
echo "== BiVox install @ $REPO =="

# 1) release build
export PATH=$HOME/.cargo/bin:$PATH
( cd core && cargo build --release )

# 2) system: uinput + udev + input group (D-006; skipped if present)
if [ ! -e /etc/modules-load.d/bivox.conf ] || ! grep -q uinput /etc/modules-load.d/bivox.conf 2>/dev/null; then
  echo 'uinput' | sudo tee /etc/modules-load.d/bivox.conf >/dev/null
fi
sudo modprobe uinput 2>/dev/null || true
if [ ! -e /etc/udev/rules.d/99-bivox.rules ]; then
  sudo tee /etc/udev/rules.d/99-bivox.rules >/dev/null <<'X'
# BiVox: virtual keyboard access for the 'input' group
KERNEL=="uinput", GROUP="input", MODE="0660", TAG+="uaccess"
# BiVox: let the desktop user read raw key events (Right-Alt hotkey detection)
SUBSYSTEM=="input", KERNEL=="event*", TAG+="uaccess"
X
  sudo udevadm control --reload-rules && sudo udevadm trigger
fi
id -nG "$USER" | grep -qw input || sudo usermod -aG input "$USER"
command -v wl-copy >/dev/null || sudo apt-get install -y -q wl-clipboard

# 3) python deps (conda worker env + system pyatspi)
source "$HOME/miniconda3/etc/profile.d/conda.sh" 2>/dev/null || true
if conda env list 2>/dev/null | grep -qw bivox; then
  conda activate bivox
  python -c "import gigaam, sounddevice" || {
    pip install -q sounddevice && pip install -e vendor/GigaAM[torch]; }
fi
python3 -c "import pyatspi" 2>/dev/null || sudo apt-get install -y -q python3-gi python3-pyatspi
python3 -c "import evdev" 2>/dev/null || sudo apt-get install -y -q python3-evdev

# 4) systemd user services (autostart)
mkdir -p "$HOME/.config/systemd/user"
for unit in bivox-core bivox-hotkey; do
  sed "s|@REPO@|$REPO|g" "systemd/$unit.service" > "$HOME/.config/systemd/user/$unit.service"
done
systemctl --user daemon-reload
systemctl --user enable --now bivox-core bivox-hotkey || true
echo
echo "✓ installed. Services: systemctl --user {status|restart} bivox-core bivox-hotkey"
echo "  re-login once for group 'input' to apply natively (sg input works meanwhile)"
echo "  config: $REPO/config.toml"
