# BiVox v0.2.23 — capture window: real scroll, wrapped text, corners intact

Field report on the fallback window, three symptoms — one root cause: the
text field sized itself to its content. `desired_width(INFINITY)` disabled
word wrapping (long dictation ran off the right edge), and the growing field
pushed the button row — and the panel's bottom edge with its rounded corners
— past the viewport (the "clipped bottom corners" impression). The status
label in the button row could wrap to a second line and make it worse.

## Fixes
- **Field wraps and scrolls**: a real `ScrollArea::vertical()` with
  `stick_to_bottom(true)` — the live stream keeps its tail on screen while
  you dictate; scroll up to re-read earlier text and the view stays put
  (egui releases stick-on-user-scroll). Overflow can no longer move the
  window layout at all.
- **Status moved to the header row** (right-aligned): the button row is now
  a fixed single line — bottom padding and both bottom corners always
  render inside the viewport.
- **Window ~20% larger**: 40/38% of the monitor (was 33/31), fallback
  720×420.
- Verified by a new **offscreen geometry test**: `update()` was split into
  `draw(ctx)`, so the layout is driven through `ctx.run` + painted-shape
  analysis with NO compositor — asserts max painted y ≤ viewport bottom at
  0/100/1200/6000 chars, and that the live tail's last word is among the
  painted glyphs (stick_to_bottom works). This is the regression net the
  locked-screen box could never give us.

## Verified
capture geometry unit 1/1 · capture unit 3/3 · capture integration 11/11 ·
E2E 8/8 · no-dev-paths guard PASS (five binaries).

## Install

```bash
sudo apt install ./bivox_0.2.23_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```

Code-only release per D-022 (models unchanged, v0.2.8 — URL embedded in deb).

<!-- bivox-install-matrix -->
## Install

| Component | Package |
| --- | --- |
| Engine (code) | `bivox_0.2.23_amd64.deb` (this release) |
| Models (unchanged, v0.2.8) | [https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb](https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb) — already installed if you have any BiVox ≥ 0.2.6 |

```bash
sudo apt install ./bivox_0.2.23_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```
