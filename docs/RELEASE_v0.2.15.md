# BiVox v0.2.15 — universal capture fallback: dictation is never lost

The decisive-refusal design (v0.2.8) protected your text — but in GNOME
Terminal, VS Code, or Electron apps without a11y, "refuse" meant "nothing
happens". Now refusal opens a **capture window** instead: a semi-transparent
panel (~25% of the screen) that streams your dictation live, with two buttons:

- **Copy to clipboard** — `wl-copy` the final text, close the window; GNOME
  restores focus to your previous window, ready for **Ctrl+V**.
- **Close** — dismiss.

**Esc** closes, **Ctrl+C** copies. The text field stays editable, so you can
fix one word before pasting. The window survives across sessions (one at a
time) and closes itself when injection succeeds again — you moved back to an
editor, the fallback is no longer the story.

## How it came together
The eframe/egui spike from M2 could not be made modal or always-on-top on
GNOME/Wayland (mutter owns placement and stacking — measured, documented in
OSD_DESIGN_NOTES). For a *fallback* that is fine: the promise was never
"float above everything", it is "never lose text". Modality-free, the old
spike finally earned its keep (D-026).

## Wiring
- injector exit codes: 0 = injected · **5 = decisive refusal** (new) · 3/4 =
  app/editable missing. Core's tick maps 5 → spawn `bivox-capture` (sibling
  of the core binary — D-023-safe), 0 → close it.
- `scan_apps` skips `bivox-capture` — the window's own TextEdit must never
  become an injection target (recursion guard).
- `bivox-ctl status` → `capture: "open"|"closed"`; tray tooltip unchanged.
- `bivox-capture --selftest` verifies the bus NDJSON reader headlessly.

## Verified
- `tools/capture_test.py` **6/6**: refusal→spawn→status:open→survives across
  sessions→graceful without bus→recursion guard (fake worker/patcher/capture,
  isolated BIVOX_RUNTIME, systemd units stopped/restored).
- Live capture selftest against a fake bus: partials stream, final parses
  exact (`привет мир это тест capture окна BiVox`).
- Full battery at tag: M1 21/21 · M2 9/9 · M3 13/13 · E2E 8/8 · m4 9/9 ·
  refusal 5/5 · writer-quirk 4/4 · G2 3/3 · stress 2/2 (rust) ·
  no-dev-paths guard PASS.

## Known limits (Wayland reality, not bugs)
- mutter places the window (usually center) and may stack other focused
  windows over it — click the tray or Alt+Tab back; the text keeps streaming.
- On a locked screen the window cannot map (winit: NoCompositor) — core
  reaps the dead child and the next refusal retries.

## Assets
Code-only release per D-022 (models unchanged, v0.2.8 — URL embedded in deb).

```bash
sudo apt install ./bivox_0.2.15_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```

<!-- bivox-install-matrix -->
## Install

| Component | Package |
| --- | --- |
| Engine (code) | `bivox_0.2.15_amd64.deb` (this release) |
| Models (unchanged, v0.2.8) | [https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb](https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb) — already installed if you have any BiVox ≥ 0.2.6 |

```bash
sudo apt install ./bivox_0.2.15_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```
