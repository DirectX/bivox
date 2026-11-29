#!/usr/bin/env bash
# M0 step 1: environment + vendor + weights for BiVox. Idempotent, re-runnable.
set -euo pipefail
cd "$(dirname "$0")/.."
echo "== BiVox M0 setup @ $(date -Is)"

echo "=== hf auth ==="
hf auth whoami 2>&1 | tail -2 || echo "WARN: whoami failed — will rely on anonymous downloads (MIT/un-gated)"

echo "=== disk/cpu ==="
df -h /home | tail -1; nproc; free -g | awk '/Mem:/{print "RAM total GB:",$2}'

source /home/denis/miniconda3/etc/profile.d/conda.sh

if ! conda env list | awk '{print $1}' | grep -qx bivox; then
  conda create -n bivox python=3.11 -y
fi
conda activate bivox
python -m pip install -q -U pip setuptools wheel

mkdir -p vendor
[ -d vendor/GigaAM ] || git clone --depth 1 https://github.com/salute-developers/GigaAM.git vendor/GigaAM

# --- source probes (for smoke script design; cheap) ---
echo "=== pyproject deps ==="
sed -n '1,60p' vendor/GigaAM/pyproject.toml
echo "=== load_model / streaming api ==="
grep -n "def load_model" -A 12 vendor/GigaAM/gigaam/__init__.py | head -40
grep -rn "hf_hub_download\|snapshot_download\|from_pretrained\|local_dir\|cache" vendor/GigaAM/gigaam/utils.py vendor/GigaAM/gigaam/__init__.py 2>/dev/null | head -15
echo "=== sample audio urls ==="
grep -n "download_short_audio\|download_long_audio\|http" vendor/GigaAM/gigaam/utils.py | grep -i "http" | head -10
echo "=== vad load ==="
grep -n "\"vad\"\|'vad'" vendor/GigaAM/gigaam/__init__.py | head -5

echo "=== pip install gigaam[torch] (long: torch cu12 wheels) ==="
python -m pip install -e vendor/GigaAM[torch] 2>&1 | tail -25

echo "=== download weights: GigaAM-v4 rnnt ==="
hf download ai-sage/GigaAM-v4 --revision rnnt --local-dir models/gigaam-v4-rnnt 2>&1 | tail -3
du -sh models/gigaam-v4-rnnt; ls models/gigaam-v4-rnnt | head

echo "=== torch/cuda sanity ==="
python - <<'EOF'
import torch, platform
print("python", platform.python_version())
print("torch", torch.__version__, "| cuda avail:", torch.cuda.is_available(), "| cuda ver:", torch.version.cuda)
if torch.cuda.is_available():
    print("device:", torch.cuda.get_device_name(0), "| smp:", torch.cuda.get_device_capability(0))
import gigaam
print("gigaam import OK")
EOF
echo "== M0 setup done =="
