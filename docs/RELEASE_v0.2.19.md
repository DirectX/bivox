# BiVox v0.2.19 — capture polish + README screenshot

Small field-feedback round on the capture window:

- **~10% larger**: 30/28% → 33/31% of the monitor (fallback 616×352) —
  more of the sentence visible before scrolling;
- **Status note spacing**: the green "copied — paste with Ctrl+V" label now
  sits 16 px away from the Close button instead of hugging it;
- **README**: your `images/screenshot.png` (the capture window mid-stream)
  is embedded in both language versions right after the capture-fallback
  bullet.

Behavior unchanged: Esc / Enter-unfocused / button matrix per D-028.

## Install

```bash
sudo apt install ./bivox_0.2.19_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```

Code-only release per D-022 (models unchanged, v0.2.8 — URL embedded in deb).

Verified: capture integration 6/6 · no-dev-paths guard PASS · binary rebuilt
from scratch (28.8 s, size constants confirmed in the shipped binary).

<!-- bivox-install-matrix -->
## Install

| Component | Package |
| --- | --- |
| Engine (code) | `bivox_0.2.19_amd64.deb` (this release) |
| Models (unchanged, v0.2.8) | [https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb](https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb) — already installed if you have any BiVox ≥ 0.2.6 |

```bash
sudo apt install ./bivox_0.2.19_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```
