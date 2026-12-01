# BiVox v0.2.3 — doctor truthfulness, log locality, editor guidance

Decoded from your `bivox-ctl doctor` output on the second machine:

## Good news first — the pipeline WORKS there
`"committed":"Раз, два, три, четыре, пять."` — recognition, VAD, endpoint and
commit all functioned end-to-end. Two apparent failures were actually bugs
**in my doctor**:

1. **`worker: NO WORKER RUNNING` was a false alarm.** Linux `comm` truncates
   process names to 15 chars → the rust worker is `bivox-asr-worke`;
   `pgrep -x bivox-asr-worker` can never match. `bus_alive: true` was the
   proof it lived. Doctor now matches the truncated name via `-f`.
2. **`log …: absent` — logs scattered.** core keyed its runs dir off the
   `repo` default (`/home/denis/projects/ai/bivox`); when that path exists
   on the box, logs landed in its `runs/` — invisible to doctor. Now runs
   dir keys off the **config path** (packaged unit passes
   `/usr/share/bivox/config.toml` → `$XDG_RUNTIME_DIR/bivox`), core status
   exposes the authoritative `"runs"` field, and doctor tails THERE.

## Why no text appeared in editors
Your a11y app list — `code`, Google Chrome, `telegram-desktop`,
`org.gnome.Terminal`, Remmina — is almost entirely **Electron/Qt apps plus a
terminal**. That is the known limitation, not a bug:

* **GTK apps work fully**: GNOME Text Editor, gedit, TextWrangler-class.
  Test there first: `sudo apt install gnome-text-editor`.
* **Electron apps** (VS Code, Chrome, Telegram Desktop) expose unreliable or
  absent a11y text trees — injection is best-effort there (VS Code needs
  `--force-renderer-accessibility`; Chromium needs the a11y bus active at
  ITS launch).
* **GNOME Terminal refuses synthetic input by design** (security against
  phishing-by-accessibility) — dictation into a terminal will never work via
  AT-SPI; the uinput fallback (roadmap) is the eventual answer for such apps.
* Editors launched BEFORE the a11y flip stay invisible — restart them once
  after installing v0.2.2+ (or just log out/in).

## Also
* `pipewire-bin` added to Depends (provides `pw-record`; was pulled in only
  as a recommends-chain — fragile on minimal installs).
* postinst now prints the editor guidance + `bivox-ctl doctor` pointer.

## Assets
| Asset | Size |
| --- | ---: |
| `bivox_0.2.3_amd64.deb` | 7.9 MB |
| `bivox-models-ru-en_0.2.3_all.deb` | 499 MB |

Suites at tag: M1 21/21 · M2 9/9 · E2E 8/8 · doctor verified live on dev.
