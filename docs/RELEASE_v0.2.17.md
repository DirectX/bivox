# BiVox v0.2.17 — capture window: Esc no longer freezes, copy toasts, text appends

Three field-reported fixes in the fallback window (v0.2.15/0.2.16):

## 1. Esc froze the window — a real deadlock, root-caused
The button worked, Esc hung the window. The difference was one line:
`send_viewport_cmd(Close)` was called **inside** `ctx.input(|i| …)`. egui
holds a read-lock for the whole input closure; the viewport-command path
takes the same lock for writing → nested read→write → the event loop stops
forever (process alive, window mapped, nothing repaints). Fixed by hoisting
the flag out of the closure and acting after it. Documented as a hard rule
(D-027) — this is exactly the class of egui footgun the M2 spike never hit
because it never wired keyboard shortcuts.

## 2. Copy UX: toast, then self-close
Ctrl+C and the button now behave identically: on success a
**✓ Copied to clipboard** toast appears centered for ~1 s, then the window
closes itself — GNOME restores focus to your previous window, ready for
Ctrl+V. (Before: Ctrl+C sometimes appeared to do nothing, and close was
instant — no confirmation the clipboard actually holds the text.)

## 3. Dictation APPENDS across sessions
Starting a new dictation in an open window no longer erases the previous
text: the new sentence is appended after a space, and only the live
session's region updates during partials. The field stays editable, so
you can fix words between sessions. Replace-mode returns later as a config
option; append is the fallback-pad default people expect (D-027).
Safety detail: the field is user-editable, so the session offset is clamped
to a UTF-8 char boundary before every update — a stale offset can no longer
panic the window (unit-tested with a mid-`о` offset).

## Verified
- New unit tests in `bivox-capture`: append-across-sessions, boundary guard
  (no panic on mid-character offset), space dedup — 3/3.
- capture integration test 6/6 · no-dev-paths guard PASS (five binaries) ·
  full battery at tag.

## Install

```bash
sudo apt install ./bivox_0.2.17_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```

Code-only release per D-022 (models unchanged, v0.2.8 — URL embedded in deb).

<!-- bivox-install-matrix -->
## Install

| Component | Package |
| --- | --- |
| Engine (code) | `bivox_0.2.17_amd64.deb` (this release) |
| Models (unchanged, v0.2.8) | [https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb](https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb) — already installed if you have any BiVox ≥ 0.2.6 |

```bash
sudo apt install ./bivox_0.2.17_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```
