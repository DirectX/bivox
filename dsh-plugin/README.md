# BiVox ⇄ DeepSeek Harness — composer dictation plugin

Dictate into the DSH chat composer with BiVox: a 🎤 button beside the input,
live partial preview while you speak, and the final text inserted **into the
draft at your cursor** through the host's own input API — no AT-SPI, no
clipboard, no focus games.

This is the D-031 "capability backend" seam: when the plugin owns a session,
BiVox core suppresses the desktop injector and the capture window entirely
(`claim=true`, session-scoped). Right-Alt keeps working everywhere else.

## How it works

```
browser (DSH page) ──SSE/POST──> DSH host ──bus.sock/core.sock──> bivox-core ──> asr-worker
   🎤 button · preview              @bivox/dsh-composer            claimed session   GigaAM-v4
   inputActions.insertText(final)
```

* The **host half** (`index.js`) reads `$XDG_RUNTIME_DIR/bivox/bus.sock`
  (the same NDJSON fan-out `bivox-capture` speaks) and serves it as SSE at
  `/bivox/stream`; `/bivox/session` relays start/stop/cancel to `core.sock`
  with `claim=true`.
* The **browser half** (`client.js`) registers in the same composer activity
  slot as the experimental voice-input, streams partials into a small live
  preview, and inserts the final via `inputActions.insertText` — exact
  cursor placement. If the draft changed underneath, you get a notice and
  the next dictation inserts at the current cursor (nothing is overwritten).
* Close the tab mid-dictation? The plugin **cancels** the orphaned claimed
  session, so the claim never sticks.

## Requirements

* BiVox **≥ 0.2.21** installed and running (`bivox-ctl status` →
  `claimed` field present) **on the machine that runs the DSH host** — the
  plugin talks to the local BiVox sockets, not to your laptop's.
* **Which microphone?** The one on the **DSH host machine**. The browser
  never records audio: the button only commands the local BiVox daemon.
  Typical trap: DSH on a server, laptop as terminal (`ssh -L` port forward) —
  the button works, the session starts, and **nothing is ever recognized**
  because the server's microphone (or lack of it) is what gets listened to.
  Run DSH on the machine you actually speak into — or forward the BiVox
  sockets the other way (see Troubleshooting).
* A browser that allows `EventSource` from the DSH origin (any modern one).

## Install (direct git link)

Open **Plugins** in the DSH sidebar → **Add plugin**, paste the spec, done.
Or ask the agent: *"install the bundle from this git spec"*.

```
git+https://github.com/DirectX/bivox.git#<full-commit-sha>&path:dsh-plugin
```

The latest published tag works too (reinstall manually to update):

```
git+https://github.com/DirectX/bivox.git#v0.2.21&path:dsh-plugin
```

Copy-paste ready, pinned to the v0.2.26 commit (enables the **Update** button):

```
git+https://github.com/DirectX/bivox.git#c211ccd323cd24b3af7cb7c3e9fbe765bdd25099&path:dsh-plugin
```

**Prerequisites on the DSH host machine:** `git` and `pnpm` on PATH — DSH
installs bundles through pnpm, and for git specs it first runs
`git ls-remote https://github.com/DirectX/bivox`. A missing tool or a
GitHub-blocked network fails with the generic "installation failed" notice
(see Troubleshooting). **pnpm is required for EVERY bundle install, `link:`
paths included** — no pnpm, no install. Fastest bring-up:

```bash
npm i -g pnpm          # node already present if DSH runs on this machine
# or, without global rights:
corepack enable && corepack prepare pnpm@latest --activate
```

> Pin a **full 40-character commit** if you want the **Update** button in the
> Plugins page to work for this bundle — branch/tag specs install fine but
> DSH cannot version-compare them (that is pnpm's git model, not ours).
> Find the sha on the [releases page](https://github.com/DirectX/bivox/releases)
> (the tag target commit).

### Quick path — verified end-to-end (Ubuntu, DSH + BiVox on one machine)

Four steps, in this order; each one is a real trap someone already fell
into, so do not skip them:

```bash
# 1. pnpm — DSH installs EVERY bundle through it (git specs AND link:);
#    without it the install fails with a generic "installation failed"
npm i -g pnpm    # or: corepack enable && corepack prepare pnpm@latest --activate

# 2. install the bundle: Plugins → Add plugin → paste the pinned spec
#    (copy-paste ready above)

# 3. RESTART DSH — the host half of a bundle loads into the server process
#    once; a page reload is NOT enough (symptom of skipping this: the button
#    appears, /bivox/ping answers 404, nothing happens on click)
#    e.g. pkill -f 'dsh web' ; dsh web ...   (however you start it)

# 4. verify the bridge from the SAME machine (user!) that runs both sides:
curl -s localhost:<DSH_PORT>/bivox/ping | python3 -m json.tool
#    → {"ok": true, "bus": {"reachable": true}, "core": {"reachable": true},
#       "host_user": <your uid>, ...}
```

Then open the page, click 🎤 **in the composer of THIS DSH instance**, speak
into this machine's microphone — text lands in the draft. Two failure modes
worth recognizing by sight:

* **`ok:false`, `core: ENOENT`** → DSH runs as another user (or under a
  systemd service with a different `XDG_RUNTIME_DIR`) than bivox-core: the
  sockets are per-user. Run DSH from your desktop session.
* **`ok:true` but silence while typing** → you are dictating to the wrong
  microphone: the button listens on the DSH **host** machine (see
  "Which microphone?" above). Through `ssh -L` this looks exactly like a
  broken plugin — it is not, the audio just is not there.

### From a local checkout (development)

```
link:/absolute/path/to/bivox/dsh-plugin
```

Edits to `index.js` need a DSH restart (host code loads once); client
changes apply on page reload while the dev link is active.

## Config (optional)

The bundle row accepts a `config` mapping (edit in your profile patch or via
the agent):

| key | default | meaning |
| --- | --- | --- |
| `route_prefix` | `/bivox` | HTTP prefix for `/stream` + `/session` |
| `runtime_dir` | `$XDG_RUNTIME_DIR` | where `bivox/bus.sock` lives |
| `bus_sock` / `core_sock` | derived | explicit socket paths (odd layouts, containers) |

## Security note (read this if DSH binds a non-loopback address)

The two routes are **unauthenticated**: whoever can reach the DSH HTTP
listener can read dictation partials and start/stop a claimed session.
The default webServer binds loopback — fine. If you configured a LAN
address, treat `/bivox/*` as open on that network, or don't run the plugin.
It never exposes the raw sockets, only the current session's transcript
events, and cannot touch files or the shell.

## Usage

1. Start BiVox (tray blue), open the DSH page.
2. Click 🎤 BiVox in the composer row → ○ connecting → ● live, speak.
3. The partial tail shows next to the button; the **final lands in the draft**
   at your cursor. Edit freely, send when ready.
4. Click again while live to stop early (flush + insert). Right-Alt also
   works while the browser window is focused — it starts the same claimed
   session, and the final still lands in the draft.

## Troubleshooting

The button **keeps** its error (⚠) until you click again — read it, it names
the exact failure. Quick checks from a terminal on the DSH host:

```bash
curl -s localhost:<DSH_PORT>/bivox/ping | python3 -m json.tool
```

- **HTML instead of JSON** → the plugin's host half is not loaded: the bundle
  is not installed/enabled, or DSH runs an older bundle copy — reinstall/update
  (Plugins → the bundle → Update, or re-run install with a newer pinned spec).
- `"ok": false, "core": {"err": "ENOENT"}` → `bivox-core` is not running as
  this user, or DSH runs under a different `XDG_RUNTIME_DIR`/uid than BiVox
  (ping prints both — a DSH started from SSH/systemd as another user is the
  classic case). Run DSH from your desktop session.
- `"bus": {"err": "ENOENT"}` → the ASR worker is down (`bivox-ctl doctor`).
- **Connection refused** → wrong port/URL: the page you are on is not the
  DSH server you think it is.
- **404 on /bivox/ping but /bivox/session works** → an older bundle's host
  half is loaded in the running process: after updating the bundle, **restart
  DSH** (host plugin code loads once; the page reload alone is not enough).
- **Install fails with a git/pnpm error** → on the DSH host check:
  `command -v git pnpm` (pnpm ships with `npm i -g pnpm`), and
  `git ls-remote https://github.com/DirectX/bivox HEAD` for network access.
  Behind a proxy, pnpm needs it configured (`pnpm config set https-proxy …`).
- **No GitHub access (install offline):** copy or clone the repo onto the DSH
  host, then install by local link — **Plugins → Add plugin**:

  ```
  link:/absolute/path/to/bivox/dsh-plugin
  ```

  (or the agent: `install_bundle` with that directory as target).
- **Button turns to "BiVox", no error, no text ever** → you are speaking to
  the wrong machine's microphone (see "Which microphone?" above). If DSH must
  run elsewhere, forward the BiVox sockets to it instead of the web port:
  from the machine with the mic, `ssh -R /run/user/1000/bivox/bus.sock:/run/user/1000/bivox/bus.sock -R /run/user/1000/bivox/core.sock:/run/user/1000/bivox/core.sock <dsh-host>`
  (same username on both sides), then the plugin on the DSH host records
  your local microphone through the tunnel.

## Limitations (honest list)

* One browser tab per session claim: two tabs both clicking 🎤 share one
  session; the final goes to whichever tab receives it first.
* The plugin inserts on **final** only (partials are preview-only) — the
  same contract the official voice-input uses, because live-replacing draft
  text would fight your typing.
* DSH on a different machine than BiVox: not supported (local sockets).
  A TCP relay is a possible future transport; nothing in the design blocks it.
* If the draft is non-empty and the caret moved between preview and final,
  insertion still happens at the current cursor — but if the host refuses
  (locked/submitting), you get a notice and can re-dictate.

## Tests

```bash
node tools/dsh_plugin_test.mjs   # host half: SSE relay, claim=true, cancel-on-vanish, 503 path
```

---

## По-русски

Плагиn ставится из Plugins → Add plugin по прямой git-ссылке
(`git+https://github.com/DirectX/bivox.git#<tag или 40-символьный sha>&path:dsh-plugin`)
или линкуется локально (`link:/путь/bivox/dsh-plugin`). Кнопка 🎤 рядом с
полем ввода: partial'ы видны в превью, финальная строка вставляется в
черновик точно в позицию курсора — без AT-SPI и без буфера обмена. Пока
сессия «заявлена» плагином (`claim=true`), десктопный инжектор и capture-окно
не запускаются. Требование: bivox-core ≥ 0.2.21 **на той же машине, где
запущен хост DSH**. Маршруты `/bivox/*` не требуют авторизации — при связке
DSH на сетевой адрес считайте их открытыми в этой сети.
