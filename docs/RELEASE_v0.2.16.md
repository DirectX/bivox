# BiVox v0.2.16 — capture window: visual polish

Field feedback on the v0.2.15 fallback window (which works — text streams,
copy pastes). Four visual refinements, no behavior change:

- **Wider inner padding** 14 → 18 px — the text field breathes away from the
  window edges;
- **Button row flush to the bottom padding** — previously the field reserved
  84 px and the buttons floated with a large dead zone under them; now the
  field ends exactly one row + 10 px above the frame edge, and the
  field→buttons gap (10 px) is tighter than the surrounding padding (18 px),
  reading as one group;
- **Field background lifted** (`extreme_bg_color` → rgb(38,43,68)) — the edit
  surface now separates visibly from the panel fill;
- **Corner radius** 14 → 18 px.

Verified: capture integration test 6/6 · no-dev-paths guard PASS (all five
binaries) · rebuild clean.

## Install

```bash
sudo apt install ./bivox_0.2.16_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```

Code-only release per D-022 (models unchanged, v0.2.8 — URL embedded in deb).

<!-- bivox-install-matrix -->
## Install

| Component | Package |
| --- | --- |
| Engine (code) | `bivox_0.2.16_amd64.deb` (this release) |
| Models (unchanged, v0.2.8) | [https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb](https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb) — already installed if you have any BiVox ≥ 0.2.6 |

```bash
sudo apt install ./bivox_0.2.16_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```
