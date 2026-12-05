# BiVox v0.2.27 — small settings in the tray, no settings window

Three requested conveniences, implemented in the existing GTK/SNI tray menu.
No separate egui settings window: there are only two finite-choice controls;
a window would add another focus surface and keyboard-capture problem without
adding useful flexibility.

## About
- `ℹ About` → static, disabled `Version 0.2.27` + `Releases on GitHub ↗`
  (opens the release list). No update check or auto-update.
- Version is stamped into the production binary from `BIVOX_VERSION` at build
  time; dev builds use `git describe`.

## Silence timeout
`⏱ Silence timeout` → 400 / 600 / 800 / 1200 / 2000 ms, with labels from
fast to long pause. Default 600 ms. Selection is saved at
`$XDG_STATE_HOME/bivox/endpoint_ms` (normally `~/.local/state/bivox/`) and
sent over the bus as `ctl.config.endpoint_ms`; the Rust worker applies it
immediately, without restarting. `bivox-ctl config endpoint_ms=1200` is also
supported.

## Injection target
`🎯 Injection target` → `Focused app (auto fallback)` (default) or
`Capture editor (always)`. The setting is saved at
`$XDG_STATE_HOME/bivox/inject_target`.

Capture-only mode opens the existing editable capture window as soon as a
local dictation session starts and suppresses the AT-SPI patcher. It keeps the
window open across sessions and appends each new transcript to the existing
text, so the user can review/correct the accumulated draft and paste it where
wanted. The DSH plugin's claimed sessions remain plugin-owned and are not
redirected into the capture editor.

## Verified
- capture integration 20/20 (includes capture-only + live endpoint forwarding)
- E2E editor 8/8; Writer quirks 4/4; refusal 7/7; no-dev-paths guard PASS
- M1 21/21; M2 9/9 (initial attempt was terminated by a 700s harness timeout;
  rerun with 900s completed PASS); M3 13/13; DSH host 13/13

Code-only release per D-022: models unchanged (v0.2.8).

## Install
```bash
sudo apt install ./bivox_0.2.27_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```

<!-- bivox-install-matrix -->
## Install

| Component | Package |
| --- | --- |
| Engine (code) | `bivox_0.2.27_amd64.deb` (this release) |
| Models (unchanged, v0.2.8) | [https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb](https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb) — already installed if you have any BiVox ≥ 0.2.6 |

```bash
sudo apt install ./bivox_0.2.27_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```
