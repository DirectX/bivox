# BiVox v0.2.25 — v0.2.24 regression fixed, and the test that missed it is now honest

v0.2.24 made things worse, and your report was exactly on point. Two real
bugs from my frame-container rewrite, plus a third — a blind test:

1. **Buttons pushed off-window**: a filling `ScrollArea` (`auto_shrink(false)`)
   swallows ALL remaining vertical space — the field ran to the window's
   bottom edge and the button row landed below the viewport. Fix: the field
   region is now explicitly **allocated** (`allocate_ui(avail.x, field_h)`),
   the frame fills that allocation, buttons keep their reserved 44 px.
2. **Text wrapped at half width**: `TextEdit`'s default `desired_width` is
   180 px — when I removed the old explicit width along with `.frame(true)`,
   the galley silently laid out at ~260 px inside a 684 px container. Fix:
   `.desired_width(ui.available_width())` — the text fills the container.
3. **The geom test lied**: it measured `clip_rect` (the scroll viewport —
   always fits by definition) instead of shape bounds, and its container
   assertion passed on the wrong rect. Measured with an honest dump this
   time: `visual_bounding_rect()` of every painted shape.

## Proof (offscreen layout dump, viewport 720×420)

| item | len=60 | len=6000 |
| --- | --- | --- |
| field frame | x=[18..702] y=[45..358] | **identical** x=[18..702] y=[45..358] |
| text galley | x=[33..671] (full width) | x=[33..676], tail visible at y≤345 |
| button row | y=[371..405] (inside) | y=[371..405] (inside) |

Unit assertions now check: content max-y inside viewport (shape rects, not
clip), border rect identical at 60 vs 6000 chars, and galley width > 500 px
(the half-width regression is caught by construction).

## Verified
capture units 6/6 · integration 11/11 · E2E 8/8 · no-dev-paths guard PASS.

## Install

```bash
sudo apt install ./bivox_0.2.25_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```

Code-only release per D-022 (models unchanged, v0.2.8 — URL embedded in deb).

<!-- bivox-install-matrix -->
## Install

| Component | Package |
| --- | --- |
| Engine (code) | `bivox_0.2.25_amd64.deb` (this release) |
| Models (unchanged, v0.2.8) | [https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb](https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb) — already installed if you have any BiVox ≥ 0.2.6 |

```bash
sudo apt install ./bivox_0.2.25_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```
