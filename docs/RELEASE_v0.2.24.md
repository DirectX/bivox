# BiVox v0.2.24 — capture field: the border is the container now

Your description was exactly right: `TextEdit::frame(true)` paints its border
around the **galley** (the laid-out text), so with the v0.2.23 ScrollArea the
border scrolled with the content — top edge visible at the start of a long
dictation, bottom edge visible at the end, never both. And the field grew from
half the window before the first overflow.

Fix: the border is now a fixed **container** — a stroked rounded frame that
fills the whole region between the header and the buttons from the very first
frame, wrapping the ScrollArea (text AND its scrollbar live inside it). The
TextEdit inside is frameless. Visual result: one stable surface, constant
size, corners always aligned with the window.

## Verified
New offscreen geometry test (`field_border_is_a_fixed_container`): drives the
layout at 60 and 6000 chars and asserts the border Rect is **identical** at
both lengths and fills the region (>200 px tall). This test fails on the old
galley-frame behavior by construction. Suite: capture units 5/5 · integration
11/11 · E2E 8/8 · no-dev-paths guard PASS.

## Install

```bash
sudo apt install ./bivox_0.2.24_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```

Code-only release per D-022 (models unchanged, v0.2.8 — URL embedded in deb).

<!-- bivox-install-matrix -->
## Install

| Component | Package |
| --- | --- |
| Engine (code) | `bivox_0.2.24_amd64.deb` (this release) |
| Models (unchanged, v0.2.8) | [https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb](https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb) — already installed if you have any BiVox ≥ 0.2.6 |

```bash
sudo apt install ./bivox_0.2.24_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```
