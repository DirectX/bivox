# BiVox v0.2.18 — capture keyboard: Enter copies, Ctrl+C belongs to the text

v0.2.17 put copy on Ctrl+C — which broke the one thing a text field must
always do: **native copy of the selected fragment**. Select a phrase, press
Ctrl+C, get the WHOLE buffer on the clipboard. Silent betrayal of the
clipboard. Fixed by a clear keyboard contract (D-028):

| Key | Behavior |
| --- | --- |
| **Esc** | close the window (anywhere, any focus) |
| **Enter** | copy the whole buffer → toast → auto-close — **only while the field is not focused** |
| **Ctrl+C** | native: copy the selection inside the field (we no longer intercept it) |
| click into the field | normal editing: caret, newlines, selection — Enter inserts a newline there, as it must |

Focus detection is free: `TextEdit`'s `Response::has_focus()`. The header
hint now reads `Enter = copy & close · click field to edit`, and the
**Copy to clipboard** button keeps working exactly as before (toast + close).

Typical flow: dictate → (window unfocused by default) **Enter** → ✓ toast →
window closes → focus returns to your app → **Ctrl+V**. Want to fix one word
first? Click into the field, edit, then click **Copy** — or Tab out and press
Enter.

## Verified
Unit tests 3/3 · capture integration 6/6 · E2E 8/8 · no-dev-paths guard PASS ·
new hint string confirmed in the shipped binary.

## Install

```bash
sudo apt install ./bivox_0.2.18_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```

Code-only release per D-022 (models unchanged, v0.2.8 — URL embedded in deb).

<!-- bivox-install-matrix -->
## Install

| Component | Package |
| --- | --- |
| Engine (code) | `bivox_0.2.18_amd64.deb` (this release) |
| Models (unchanged, v0.2.8) | [https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb](https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb) — already installed if you have any BiVox ≥ 0.2.6 |

```bash
sudo apt install ./bivox_0.2.18_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```
