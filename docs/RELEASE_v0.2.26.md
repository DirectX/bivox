# BiVox v0.2.26 — the DSH plugin's silent failures, root-caused (five bugs)

Your nuc report — "button works on ryzen, nothing happens on nuc; hotkey goes
to the capture window; while DSH runs, no window appears in other apps" —
uncovered five real defects, each now proven by a test:

1. **The focus watcher could hang (the whale).** v0.2.20's injectability
   cache ran `scan_apps` on a background thread while the GLib loop was
   dispatching AT-SPI events — pyatspi is not thread-safe. Under real focus
   traffic (nuc) the watcher froze; on ryzen it survived only because the
   locked screen produced no events. Dead watcher → stale `focus.json` →
   non-decisive hint → patcher exits 3, and capture only opened on exit 5:
   **the window never appeared.** Fix: the scan runs via `GLib.idle_add` on
   the main loop.
2. **Exit 3/4 didn't open capture.** "Cannot resolve the injection target"
   (watcher dead, ambiguous focus, no EditableText) is just as fatal as the
   decisive refusal — the fallback pad must appear. Core now opens capture on
   exits **3, 4 and 5** (test: fake patcher exit 3 → window spawns).
3. **A claimed session could leak and block the desktop.** If the browser
   started a session and never spoke (tab closed mid-POST, click-and-walk-
   away), the claim stuck: Right-Alt just cancelled it — the first dictation
   after DSH was silently swallowed ("while DSH runs, no window in other
   programs"). Fix: **claim watchdog** (`BIVOX_CLAIM_TIMEOUT_S`, default 20 s
   of no speech → cancel) and **desktop takeover**: Right-Alt during a
   claimed session cancels it and starts a fresh UNCLAIMED session on the
   same press — the press dictates, nothing is lost.
4. **`focus.json` corruption.** Two writers (two watcher instances, dev +
   packaged) truncated the same `.tmp` file concurrently → concatenated JSON
   → `watch_state` failed to parse → silent fallback everywhere. Fix:
   per-pid tmp names + stray cleanup at start.
5. **ctl ack race.** The reply snapshot was taken 10 ms after queueing the
   op, but the main loop polled every 50 ms — `start claim=true` sometimes
   answered `claimed:false` before processing. Ops poll 15 ms, ack wait 25 ms.

## Plugin 0.2.0 — visible failure
- **`GET /bivox/ping`** (curl it from the DSH host): JSON with socket paths,
  reachability, host uid, `XDG_RUNTIME_DIR` — distinguishes "plugin host not
  loaded" (HTML answer), "DSH runs as another user than bivox-core"
  (ENOENT on core.sock with a uid line), "worker down" (bus ENOENT).
- **Button errors persist** (⚠ + message until next click) instead of a
  2.6 s unreadable flash; the message now names the failing socket.
- README gained a Troubleshooting section with the exact curl + decision table.

## Install & test order on nuc
```bash
sudo apt install ./bivox_0.2.26_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
# then update the DSH bundle (Plugins → Update, or reinstall the git spec)
# then: curl -s localhost:<DSH_PORT>/bivox/ping | python3 -m json.tool
```
The ping answer tells you which side (if any) is still broken — no more
"nothing happens".

## Verified
capture_test **16/16** (new: exit-3 opens capture; watchdog releases idle
claim; hotkey takeover spawns the patcher) · dsh host **13/13** (new: ping
healthy + ping names the dead socket) · M2 9/9 (new tick cadence) ·
M1 21/21 · M3 13/13 · E2E 8/8 · refusal 7/7 · quirk 4/4 · G2 3/3 ·
stress 2/2 · guard PASS.

Code-only release per D-022 (models unchanged, v0.2.8 — URL embedded in deb).

<!-- bivox-install-matrix -->
## Install

| Component | Package |
| --- | --- |
| Engine (code) | `bivox_0.2.26_amd64.deb` (this release) |
| Models (unchanged, v0.2.8) | [https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb](https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb) — already installed if you have any BiVox ≥ 0.2.6 |

```bash
sudo apt install ./bivox_0.2.26_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```
