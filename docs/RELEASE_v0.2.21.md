# BiVox v0.2.21 — DSH composer plugin: voice straight into the harness draft

The first **capability backend** (D-030 roadmap, item 2) is real: `dsh-plugin/`
in this repository is a DeepSeek Harness bundle that puts a 🎤 button in the
chat composer. Click it, speak, and the final transcript is inserted **into
the draft at your cursor** through the host's own input API — no AT-SPI
injection, no clipboard, no focus games. While the plugin owns a session,
BiVox core suppresses the desktop injector and the capture window entirely.

## Architecture (D-031)

```
browser (DSH page) ──SSE/POST──> DSH host ──unix sockets──> bivox-core ──> asr-worker
  🎤 + live preview                @bivox/dsh-composer        claim=true     GigaAM-v4
  inputActions.insertText(final)
```

- **Host half** (`dsh-plugin/index.js`): reads `$XDG_RUNTIME_DIR/bivox/bus.sock`
  — the same NDJSON fan-out protocol `bivox-capture` speaks — and serves it as
  SSE at `/bivox/stream`; `POST /bivox/session` relays
  `{op:"start"|"stop"|"cancel", claim:true}` to `core.sock`. The SSE 200 is
  written only after the bus connect is real (dead bus → 503 JSON, so the
  browser can never mistake a dead stream for a live session). A browser that
  vanishes mid-dictation (partials seen, final unwitnessed) triggers a
  **cancel** — the claim never sticks.
- **Browser half** (`dsh-plugin/client.js`): registers the composer activity
  slot (the same seam as the official experimental voice-input), previews
  partials next to the button, inserts the final via
  `inputActions.insertText(text, captureInsertion())`. Draft changed under
  us? The host refuses, you get a notice, the next dictation inserts at the
  current cursor — nothing is ever overwritten (data-safety rule intact).
- **Core** gained a session-scoped `claim` (CtrlReq field + `start_claimed`):
  claimed sessions spawn neither the patcher nor capture; the flag clears on
  final/cancel; `bivox-ctl status` shows `claimed`. Right-Alt still works
  everywhere else. Session-scoped by design — a global "plugin connected"
  latch would silently disable desktop injection whenever the tab sleeps.

## Install

Plugins → Add plugin, paste (works for the agent's `install_bundle` too):

```
git+https://github.com/Directx/bivox.git#v0.2.21&path:dsh-plugin
```

Pin the **full 40-char commit sha** instead of the tag if you want the
Plugins page **Update** button to work (pnpm's git model — branch/tag specs
install but cannot be version-compared). Development: `link:/path/bivox/dsh-plugin`.
Requirements: BiVox ≥ 0.2.21 **on the machine running the DSH host** (local
sockets). Routes are unauthenticated (loopback-origin trust) — documented in
`dsh-plugin/README.md`, read it before exposing DSH on a LAN.

## Verified

- `tools/dsh_plugin_test.mjs` **11/11** (node, real unix sockets + real HTTP):
  claim=true reaches core, SSE relates partial/final with UTF-8 intact,
  bad-op 400 / wrong-method 405, dead bus 503-before-headers, mid-session
  vanish → cancel, witnessed final → NO spurious cancel.
- `capture_test.py` **11/11** — new claim cases: claimed session reports
  `claimed:true`, suppresses the patcher AND the capture pre-open even when
  the focus hint screams "not injectable".
- Full battery at tag: M1 21/21 · M2 9/9 · M3 13/13 · E2E 8/8 · m4 9/9 ·
  refusal 7/7 · writer-quirk 4/4 · G2 3/3 · stress 2/2 (rust) ·
  no-dev-paths guard PASS.

## Assets
Code-only release per D-022 (models unchanged, v0.2.8 — URL embedded in deb).
The plugin ships in the git repo (`dsh-plugin/`), not in the deb.

```bash
sudo apt install ./bivox_0.2.21_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```

<!-- bivox-install-matrix -->
## Install

| Component | Package |
| --- | --- |
| Engine (code) | `bivox_0.2.21_amd64.deb` (this release) |
| Models (unchanged, v0.2.8) | [https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb](https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb) — already installed if you have any BiVox ≥ 0.2.6 |

```bash
sudo apt install ./bivox_0.2.21_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```
