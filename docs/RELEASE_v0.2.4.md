# BiVox v0.2.4 — boot-models bug, postinst dedup & $SUDO_USER

Your doctor output decoded the last blocker exactly:

## 1. Worker died at boot, recovered on respawn — fixed (the real bug)
`log worker.out` showed: `models loaded in 2.9s` **after**
`NoSuchFile: /home/denis/projects/ai/bivox/models/onnx/...stream_frontend.onnx`.
Cause: core's **initial** spawn passed no `--models`, while the **restart**
path did — so the first worker fell back to the hardcoded dev path, died, and
the supervisor respawned it correctly (~2.9 s of dead ASR at every boot).
Fix: single `worker_extra_args()` helper — **always** explicit `--models` from
the manifest-resolved path; boot spawn logs its resolved models dir for
visibility. Python worker accepts `--models` as a no-op (torch loads from HF
cache), so both backends stay compatible.

## 2. Postinst message fixes
* **Duplicate** GTK-editor guidance block — removed (was pasted twice).
* `sudo usermod -aG input root` — `$USER` is `root` under sudo; now
  `${SUDO_USER:-$USER}` → prints your real login.
* `bivox-ctl doctor` promoted to its own bullet; added the reminder that
  apps opened **before** install are invisible to AT-SPI until restarted.

## 3. Doctor hint trimmed
`(injectable: GTK editors/apps; Electron — best-effort; GNOME Terminal
refuses synthetic input by design.)` — replaced the stale line that
contradicted itself by listing `Terminal*` as injectable.

## Status of your second machine (from your paste)
* rust worker: **running** (the earlier "NO WORKER" was doctor's 15-char
  `comm` truncation bug, fixed in v0.2.3)
* a11y bridge: healthy, 14 apps on the bus, model pack discovered
* **gedit/GNOME Text Editor absent from the app list** → it was launched
  before the a11y flip; restart it once (or log out/in) and dictation lands.
  VS Code/Chrome/Telegram in the list are Electron — best-effort only.

## Assets
| Asset | Size |
| --- | ---: |
| `bivox_0.2.4_amd64.deb` | 7.9 MB |
| `bivox-models-ru-en_0.2.4_all.deb` | 499 MB |

Suites at tag: M1 21/21 (python) · M1 21/21 (rust, G4) · M2 9/9 · E2E 8/8.
