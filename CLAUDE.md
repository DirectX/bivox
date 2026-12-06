# BiVox

> Whisper-Flow-style dictation for Ubuntu GNOME (Wayland): hold a key → speak →
> text appears **in the focused app**, live, with automatic US-English ⇄ Russian
> switching. Near-zero-latency streaming ASR powered by **GigaAM-v4**.

Status: **v0.2.27 published — About submenu, configurable VAD silence endpoint, always-capture target; D-034. Capture-only remains a persistent editable draft; no IBus/uinput rewrite. Regressions: capture 20/20, E2E 8/8, Writer 4/4, refusal 7/7, M1 21/21, M2 9/9, M3 13/13, DSH 13/13, dev-path guard PASS.** **New phase (2026-12-06):** strategic fork fixed (D-035) — prose-first dictation, capture window as first-class draft surface, point injectors as the growth axis, IBus shelved; polish axes defined (D-036); CI/CD kickoff (D-037). The old dev context is archived — this file and the Decision Log are the durable memory. This CLAUDE.md
is the single source of truth for the plan; settled choices live in the
[Decision Log](#12-decision-log) (§12). End-user documentation lives in
[README.md](README.md) ([Русский](README.ru.md)) — keep the English one canonical
and mirror changes into README.ru.md.

---

## 1. Product definition

Mimics the core loop of *Whisper Flow* (macOS), adapted to GNOME/Wayland:

1. **Hotkey** starts a dictation session; tray icon + overlay change state.
   Two session modes (config `ptt_mode`, default **auto**, per D-009):
   - **auto** — press → talk; the key may be released as soon as speech has
     started (session decouples from the key). Ends on VAD silence ≥
     `endpoint_silence_ms` (default **450 ms**) → auto-commit, or on a second
     press = “commit now”. Release with no speech at all (misfire) → silent
     cancel.
   - **hold** — classic Whisper Flow: session == key-pressed interval;
     release flushes immediately (VAD may only shorten the tail, plus 150 ms
     grace).
2. Live status in the **tray icon color** (D-011: blue armed / red transcribing
   / yellow release-OK / green committed); live text goes to console
   (`bivox-ctl watch`) and/or straight into the target app. A Siri-like
   **text-free bubble** is an M5 shell-extension item (D-012,
   docs/OSD_DESIGN_NOTES.md) — client-side OSD windows cannot be topmost or
   positioned on GNOME/Wayland.
3. Text is written into the **focused application's text field** continuously
   (not only at the end), and finalized on release / endpoint.
4. Model natively handles **Russian + US English, including code-switching** —
   no manual language switching.
5. Everything runs **locally**, offline after model download.

Explicit non-goals: cloud STT, LLM text polishing, speaker diarization,
more than ru/en, Windows/macOS; terminal/code-editor dictation — permanent,
a semantic limit of the medium, not a v1 deferral (D-035).

---

## 2. Target platform — verified facts (2026-11-29, this machine)

| Item | Fact | Consequence |
| --- | --- | --- |
| OS | Host facts: **Ubuntu 26.04.1 LTS “Resolute”** (os-release, gnome-shell pkg 50.1, session `ubuntu:GNOME`); user-declared target: **26.10** (upgrade offer present via `release-upgrade-available`) | plan targets Ubuntu 26.x GNOME/Wayland; dev on 26.04.1 → re-verify on 26.10 (GNOME 50→51) after upgrade; no architectural impact |
| DE / session | **GNOME Shell 50.1, Wayland** (`wayland-0`) | no `wlr-layer-shell` for regular clients (verify on 50); no EWMW keep-above |
| Tray | `ubuntu-appindicators@ubuntu.com` enabled, `StatusNotifierWatcher` present | **SNI over D-Bus tray works** (GTK/libayatana or Rust SNI crate) |
| Accessibility | `org.a11y.Bus` running | **AT-SPI2 backend viable** for text inspection/replacement |
| GPU | RTX 3090 Ti, NVIDIA 615.71 (open kernel module) | CUDA path available; CPU/ONNX path kept for fallback |
| Audio | PipeWire 1.6.2 | capture via PipeWire/PortAudio/sounddevice; noise suppression optional via PipeWire modules |
| uinput | module **not loaded**, `/dev/uinput` absent | sudo once: `modprobe uinput` + udev rule (or systemd-modules-load) |
| `/dev/input` read | user **not** in `input` group | hold-to-talk via evdev needs udev uaccess rule (sudo) or GNOME extension |
| HF CLI | `hf` installed but **token invalid** | `hf auth login --force` needed (models are MIT/un-gated; anonymous download may also work) |
| Toolchain | conda 26.1.1, rustup/cargo present, ffmpeg 8.0.1, Python 3.14 system | conda env py3.11 for ASR; Rust workspace for core |

---

## 3. Recognition — investigation summary (GigaAM)

Repo: <https://github.com/salute-developers/GigaAM> · HF: `ai-sage/*`
(collection `ai-sage/gigaam`) · License **MIT** · Python ≥ 3.10, ffmpeg.

**Headline (news 2026-11):** *GigaAM-v4* — ru-en line, Zapformer architecture,
streaming ASR with **160/320/640 ms** future context, **dual-head decoding**
(`e2e` = punctuated/formatted text, `raw` = plain), shared encoder, native
**GigaAM VAD**.

Why **`ai-sage/GigaAM-v4`, revision `rnnt`** is the model of choice:

| | GigaAM-v4 RNN-T | Whisper-large-v3 |
| --- | ---: | ---: |
| Params | **238M** | 1.5B |
| Russian avg WER (9 sets) | **5.99** | 16.01 |
| English avg WER (OAB subset) | **7.28** | 7.70 |
| Streaming | native, 160/320/640 ms lookahead | no (chunk-hacks) |
| e2e head | punctuation + casing included | needs post-processing |

Additional verified facts from the code (`gigaam/streaming.py`,
`gigaam/language.py`, `gigaam/vad_utils.py`):

* `GigaAMStreaming.transcribe_partial(packet)` returns the **full-so-far
  transcript per head** → client computes deltas; perfect for diff-based text
  patching (see §5).
* `set_language()` conditioning supports **`auto`** (dedicated embedding slot)
  plus `ru`/`en` tags → automatic switching is a model feature; we can also
  pass a soft hint (e.g., from current keyboard layout) later.
* `future_context_ms` is switchable at runtime (`set_future_context_ms`) —
  trade latency (160 ms) vs accuracy (640 ms) live.
* **ONNX export exists for the streaming graph** (encoder/decoder/predictor) →
  CPU `onnxruntime` inference without torch as fallback/production path; also
  the door to a pure-Rust `ort`-based worker much later.
* **GigaAM VAD** (`gigaam.load_model("vad")`): small Conformer, frame-level
  speech probabilities (step ≈ 40 ms), ONNX-exportable → session endpointing +
  gating silence so the ASR loop idles between utterances.

Rejected alternatives: first-gen Multilingual (CTC, weaker English),
`multilingual_v2_rnnt` (21 langs, larger; keep as **bench control** in M0),
whisper.cpp/v3 (latency profile wrong for live dictation), faster-whisper
streaming (still a hacked VAD-loop), NVIDIA Parakeet-Ultra (great en, ru not a
target language).

**Decided stack:** `GigaAM-v4 rnnt`, streaming, `future_context_ms=320`
default (160 option for latency freaks), `e2e` head for output, `language=auto`,
`GigaAM VAD` for endpointing. Torch+CUDA primary (fp16 encoder), ONNX-CPU
fallback. **`GigaAM VAD` alone is not the ASR** — it is a companion, not a
transcriber; v3-era standalone `v2_rnnt` + external VAD is superseded by v4.

---

## 4. Architecture

Modular, bus-decoupled, language-split (Python ML / Rust UI+input), each module
replaceable and individually testable.

```
                 hold/toggle hotkey (gsettings / evdev / ext.)
                                   │
 ┌─────────────────────────────────▼─────────────────────────────┐
 │  bivox-core (Rust, resident)                             │
 │  ├─ tray: SNI icon + menu (pause, ctx, chunk ms, quit)        │
 │  ├─ overlay: egui/eframe semi-transparent live-text panel     │
 │  ├─ session: state machine idle→listening→typing→idle         │
 │  ├─ patcher: diff engine + INPUT BACKENDS (atspi|uinput|clip) │
 │  └─ bus client                                               │
 └───────▲──────────────────────────▲─────────────────┬──────────┘
         │ NDJSON over Unix socket  │ ctl.*           │ type/replace
 ┌───────┴────────────────┐         │                 ▼
 │ asr-worker (Python)    │         │        ┌────────────────────┐
 │ mic(PipeWire)→ring buf │         │        │ focused app        │
 │ → GigaAM-VAD endpoint  │         │        │ (AT-SPI2 tree /     │
 │ → v4_rnnt stream 320ms │─────────┘        │  uinput keystrokes /│
 │ → asr.* publish        │                  │  clipboard+Ctrl+V)  │
 └───────▲────────────────┘                  └────────▲───────────┘
         │ audio                                     │ observe
 ┌───────┴──────────┐    ┌──────────────────┐         │
 │ mic source       │    │ recorder/replayer│─────────┘
 │ (or WAV/fixture) │    │ (feed capture &  │  timestamped real-world
 └──────────────────┘    │  deterministic   │  text/caret/focus feed
                         │  replay harness) │
                         └──────────────────┘
```

### 4.1 Bus (decided)

* **Transport:** Unix domain socket `$XDG_RUNTIME_DIR/bivox/bus.sock`,
  **NDJSON** one message per line, tiny hello/handshake, no schema framework.
  Rationale: zero heavy deps on both sides (std in Python, `serde_json` in
  Rust), trivially observable with `socat`, replayable fixtures, easy to
  upgrade to shm later. gRPC/zenoh/nats = overkill for 2 processes on one host.
* **Audio path (v1):** the Python worker owns the microphone directly
  (lowest latency, no PCM through the bus). Rust core stays audio-free.
  Shared-memory PCM ring is a **documented v2 option** (if we add Rust-side
  preprocessing/noise gate).
* **Topics / message types (draft):**

```jsonc
// asr-worker → core
{"t":"asr.partial","sid":"…","ts":0.0,"text":"привет world","head":"e2e","final":false}
{"t":"asr.final","sid":"…","ts":0.0,"text":"Привет, world!","vad_silence_ms":412}
{"t":"vad.speech","sid":"…","ts":0.0,"active":true,"prob":0.97}
{"t":"sys.status","ready":true,"device":"cuda:0","model":"v4_rnnt","ctx_ms":320,"rtf":0.04}
// core → asr-worker (and CLI `bivox-ctl`)
{"t":"ctl.session","op":"start"|"stop"|"cancel"}
{"t":"ctl.config","ctx_ms":160,"language":"auto"|"ru"|"en","head":"e2e"|"raw"}
{"t":"ctl.mic","device":"…"}          // + sys.ping / sys.echo
```

* **Sessions:** `sid` ties partials/finals to one push-to-talk press. Cancel
  (`Esc` or hotkey abort) → core sends `ctl.session cancel`, worker resets
  stream state; core rolls back typed text (see §5). **Endpointing (D-009):**
  the worker continuously emits `vad.speech` blocks and, while a session is
  active, publishes `asr.final` itself when VAD silence ≥ `endpoint_silence_ms`
  (the *auto*-mode commit trigger); core interprets events per mode — auto:
  keep stream open across key release, commit on `asr.final` or on next press;
  hold: `ctl.session stop` on release, worker flushes remaining tail into
  `asr.final` once.

### 4.2 Processes & languages

| Module | Lang | Notes |
| --- | --- | --- |
| `bivox-core` | Rust | tray (SNI), overlay (egui), session FSM, patcher, hotkey listener, bus |
| `asr-worker` | Python 3.11 (conda `bivox`) | torch+CUDA primary, ONNX-CPU fallback, mic capture, VAD, streaming |
| `bivox-ctl` | Rust (same bin, subcmd) | `start/stop/status/watch/tray …` talks to bus — scriptable |
| `recorder`/`replayer` | Python | AT-SPI feed capture + replay harness (§5.3) — can precede core |

Repo layout: `core/` (cargo workspace), `asr/` (python package),
`tools/` (recorder, replayer, fixtures), `scripts/`, `docs/`.

---

## 5. The hard problem: writing (and *re-writing*) text into other apps

**Is post-insertion restructuring possible on GNOME/Wayland? Yes — with a
strategy hierarchy.** Wayland gives no global text-input API, but we have three
complementary mechanisms; the design treats every ASR partial as a **diff
against the last committed string**, applied with the best backend available.

### 5.1 Backends

1. **AT-SPI2 (primary, “surgical”)** — via the a11y tree: find focused
   `EditableText`, `insertText`/`deleteText`/`setCaretOffset`, read text back.
   *Rewrites are exact, verifiable, cursor-safe, invisible as keystrokes.*
   Works: GTK3/4, Qt, LibreOffice, Firefox; Chromium/Electron when renderer
   accessibility is on (it auto-enables when an AT client is detected — our
   recorder keeps it warm). Fails/unsupported → fall through.
2. **uinput keystrokes (“blind diff”)** — kernel-level synthetic keyboard.
   Patch = `Backspace × (len(committed) − lcp) + type(new_suffix)`. Works
   everywhere (including XWayland apps, Chrome, games), but **assumes the caret
   hasn't moved**; monotonic-append fast path avoids backspaces entirely when
   text only grows (the common case with stable-prefix ASR).
3. **Clipboard paste (“atomic”)** — `wl-copy` + synthesized `Ctrl+V`. One-shot
   replacement for the final text (erase-own-selection-then-paste pattern),
   safest for fragile fields; also the escape hatch for long texts.

**Policy (per session):** try AT-SPI; if the focused widget supports
`EditableText` and passes a ping-test → mode *verified* (we can read back and
**repair** drift); else *blind* uinput with append-only bias; final commit may
still use clipboard. `password`-type a11y roles → refuse, notify tray.
Autocomplete/bracket-closing apps defeat blind diffs → policy auto-downgrades
to clipboard-final-only after detected mismatch (only *verified* mode can
detect; blind mode mitigates: patch only while **mic button held** — the user
isn't typing then).

**Diff engine rules** (fed by ASR full-so-far partials): longest-common-prefix
keep; replace only the changed tail; never rewrite the *stable prefix*
(prefix grows monotonically except rare rescorings — cap blast radius, e.g.
re-type at most last N words, else clipboard-final fallback).

### 5.2 Safety rails

* Patches only during `listening`/`typing` states; global **cancel key** rolls
  back via recorded reverse-patch (verified) or `Ctrl+A→Del`-never (we only
  delete what we typed — tracked by a11y offsets or by construction in blind
  mode).
* `uinput` device is dedicated (named `bivox`), rate-limited key events
  (tunable per-app delay; some apps drop events at 0 ms).
* Never inject while a modal/permission dialog has focus (a11y role check).

### 5.3 Real-world feed recorder + replayer (**M3, before real injection**, per
your idea — endorsed and concretized)

* **Recorder (Python/pyatspi):** during normal work, at 50 ms cadence + on
  events, log JSONL: focused app (WM_CLASS/app-id, window title), widget role &
  state, field text hash + length, caret, selection; plus our own patch ops
  with timing. Optional mic track (WAV) to replay ASR inputs too.
* **App emulator:** a test widget (GTK + a Qt + a browser page fixture) that
  *replays recorded external mutations* (foreign typing, clicks moving caret,
  autocomplete insertions) on their original timestamps.
* **Replayer drives the patcher in isolation** → deterministic, assertion-based
  tests of diff/sync/repair logic, completely decoupled from ASR. ASR side has
  its own fixture: recorded mic audio → bus recorder files → patcher, end-to-end
  latency measurement offline (`tools/e2e_latency.py`).
* Deliverable doubles as our **latency & desync dataset** across real apps.

---

## 6. Overlay & tray on GNOME 50 (decision matrix)

> **Status (D-012):** OSD window removed from core — matrix below kept as
> research record; remake = shell-extension bubble in M5. Tray is the UI.

| Approach | Float-above-all | At pointer | Fancy | Cost | Verdict |
| --- | --- | --- | --- | --- | --- |
| **egui (eframe) client-side-decor-less window** | usually on top when mapped; no guarantee after focus changes | no (GNOME positions toplevels) | ✅ (shader-ish glow, alpha, anims) | low, pure Rust | **Phase 1** — ephemeral panel mapped at session start is good enough (Whisper Flow shows it only while holding) |
| `gtk4-layer-shell` | ✅ | — | ✅ | needs layer-shell support | ❌ on GNOME for regular clients (verify on 50) |
| XWayland override-redirect trick | ✅ (unmanaged popup) | via warp | ⚠️ alpha/CSD quirks | hacky | park as Phase-2 experiment |
| GNOME Shell extension (St/JS) + D-Bus from core | ✅ real panel/OSD | ✅ exact (seat.get_pointer) | ✅ | JS + review pain on upgrades | **Phase 2** — true “system component” overlay + perfect global hold-key handling |

**Tray (decided):** StatusNotifierItem over D-Bus (hosted by
ubuntu-appindicators): Rust `tray-icon` crate (SNI path) or `sni3`; menu:
● Listening / Paused, chunk-ms, language=auto/ru/en, backend, overlay on/off,
Quit. Icon states via symbolic icon swap (needs Yaru `Adwaita` fallback
bundle — known Ubuntu quirk).

**Hotkey (decided path):** Phase 1: toggle via `gsettings` custom shortcut →
`bivox-ctl session toggle` (zero sudo). Phase 1b: true **hold-to-talk**
via evdev grab of a chosen key (udev uaccess rule, sudo once). Phase 2: shell
extension gets exact press/release. (Portal `GlobalShortcuts` has no release
event; plain X grabbing doesn't exist on Wayland.)

**Session mode (D-009, user-requested UX):** default **auto** mode — press,
start talking, *release whenever*; VAD endpoint (450 ms default) commits;
second press commits immediately; misfire (no speech) cancels silently.
`hold` mode keeps classic Whisper-Flow semantics for keyboard-hold fans.
The worker implements the VAD-endpoint event in M1; mode switching lives in
core (M2/M4) and is purely policy on top of the same bus events.

---

## 7. Latency budget (targets; measure at M1/M4)

| Stage | Budget | Notes |
| --- | --- | --- |
| key down → mic rolling | ≤ 30 ms | worker pre-warmed, model resident |
| speech start → first partial word | ≤ 600 ms | 320 ms future ctx + RTF≪1 |
| partial refresh cadence | ≥ 4 Hz (~250 ms) | chunk-aligned |
| ASR compute per chunk | ≤ 100 ms (GPU) / ≤ 300 ms (CPU/onnx) | 238M RNN-T; measure RTF |
| last word → final (VAD endpoint) | ≤ 500 ms silence | tunable |
| patch apply (≤ 60 chars) | ≤ 50 ms verified / ≤ 150 ms uinput | |
| **perceived end-to-end** | **~0.5–0.9 s** vs Whisper Flow-class feel | |

---

## 8. Milestones

* **M0 — Env & model smoke** (no UI): conda `bivox` py3.11, clone GigaAM +
  `pip -e .[torch]`, `hf download ai-sage/GigaAM-v4 --revision rnnt` + vad;
  `asr_offline.py` on ru/en/mixed samples; RTF on GPU & onnx-CPU; bench
  multilingual_v2 control. **Exit:** WER-sanity by ear on 5 samples, RTF < 0.1
  GPU, < 0.5 CPU. *(needs: `hf auth login`)*
* **M1 — Live streaming loop:** mic→VAD→`transcribe_partial`→NDJSON on socket;
  `bivox-ctl watch` prints live text; **deterministic `--wav` replay harness**
  (same pipeline, simulated clock) for regression tests; VAD-block endpointing
  with `asr.final` on silence (D-009 event) and misfire cancel; latency stats.
  **Exit:** ≥4 Hz partials (160 ms packets @ 320 ctx), endpoint ≤ 500 ms,
  endpoint/auto-mode behavior correct on replay fixtures, no drift on long
  mixed ru-en.
* **M2 — Core skeleton:** Rust workspace, bus client + FSM, SNI tray, egui
  overlay, session start/stop from tray & `ctl`. **Exit:** speak → live overlay
  on GNOME; kill -9 worker → tray shows error, icon recovers on respawn.
  *(M2.5: overlay removed per D-012 — core is a headless tray daemon with the
  D-011 color FSM; egui code + lessons stashed in docs/OSD_DESIGN_NOTES.md.)*
* **M3 — Input feed lab (before touching real apps):** recorder + app emulator
  + replayer harness on Text Editor/Firefox/Chromium/Telegram fixtures; diff
  engine fuzzing (proptest) + replay assertions. **Exit:** replay suite green;
  backend policy table backed by recorded data.
* **M4 — Real-world injection:** uinput module+udev & input-group udev rule
  (sudo, with user consent), hybrid patcher (verified/blind/clipboard),
  hold-to-talk evdev, Esc-rollback, autocomplete downgrade. **Exit:** 10-min
  stress in Text Editor + Chrome + Telegram, zero desync; e2e latency in
  budget.
* **M5 — Polish/package:** TOML config, systemd user service + autostart,
  icon states, model/ctx hot-switch, punctuation edge-cases (e2e head),
  mixed-language stress suite, `scripts/install.sh`, optional GNOME overlay
  extension, screenshots/README GIF.

---

## 9. Considerations & open questions — **v2 (updated list)**

Your original list, now with investigation answers ✅ / new proposals 🆕:

1. ✅ **“Accessibility support may be needed to enter text”** — Confirmed:
   `org.a11y.Bus` is live; AT-SPI2 becomes the *verified* input backend (§5),
   not just a nicety. Chromium-family auto-enables a11y once we connect.
2. ✅ **“Is restructuring recently typed text possible?”** — Yes via
   AT-SPI replace / uinput backspace-diff / clipboard-replace hierarchy.
   ASR partials are full-so-far strings → client-side LCP diff keeps rewrites
   minimal and mostly append-only. Cursor-desync is the real risk → mitigated
   by verified-mode readback + hold-to-talk windowing + clipboard downgrade.
3. ✅ **“Gather timestamped real-life feed → replay for isolated debugging”**
   — Adopted verbatim as **M3** with a concrete recorder/emulator/replayer
   design (§5.3). Also records mic audio → full offline e2e replay.
4. ✅ **“Modular system with a bus”** — Adopted: Unix-socket NDJSON bus, Rust
   core + Python ASR worker + tray/overlay/recorder as peers (§4).
5. ✅ *GigaAM as model / “VAD might be the model of choice”* — Corrected with
   evidence: **v4 RNN-T is the ASR** (238M, ru-en, native streaming, e2e
   head), **GigaAM VAD is endpointing only** (§3). Streaming ONNX = CPU
   fallback and future pure-Rust path.
6. 🆕 **Hold-to-talk vs Wayland:** GNOME blocks global key grabbing for
   sandboxed/normal apps → 3-layer plan (gsettings toggle → evdev+udev hold →
   extension). Needs 2 one-time sudo changes (`uinput` load, input uaccess
   rule) — **approved 2026-11-29 (D-006)**; exact commands will still be shown for
    confirmation right before running.
7. ✅ **Overlay stacking on GNOME:** empirically killed the idea — mutter
   ignores client position/topmost requests (window landed centered, covered by
   any window). egui HUD stashed; **D-012**: no OSD now, tray-color FSM (D-011)
   + console/injection; M5 = shell-extension bubble (text-free, bottom-right).
8. 🆕 **Where to run compute:** GPU 3090 Ti (fp16) primary; ONNX-CPU fallback —
   both kept behind the same worker protocol so policy is a config flag.
9. 🆕 **Punctuation/casing/ITN:** use `e2e` head by default (already formatted);
   `raw` head exposed for debugging/backends that hate punctuation (code
   editors) — config `head=`.
10. 🆕 **Latency-vs-quality knob:** `future_context_ms` 160/320/640 live-
    switchable; tray menu entry; default 320.
11. 🆕 **Language UX:** model `auto` by default (native code-switch); optional
    keyboard-layout hint later (`set_language` FiLM tags); no user-facing
    switch needed for v1.
12. 🆕 **Security/privacy:** local-only; never inject into `password` roles;
    recorded feeds contain real text → fixtures live in gitignored `feeds/`,
    redaction script provided; uinput device dedicated & named.
13. ✅ **Naming/location (D-007):** **`bivox`** (bi- + vox) at
    `~/projects/ai/bivox`. Artifacts: binaries `bivox-core` / `bivox-ctl`,
    socket `$XDG_RUNTIME_DIR/bivox/bus.sock`, conda env `bivox`, uinput device
    name `bivox`.
14. ✅ **M4 sudo steps** — approved in principle 2026-11-29 (D-006):
    `modprobe uinput` via systemd-modules-load + udev uaccess rule for raw
    `/dev/input` reads; one final confirmation right before the sudo commands.

## 10. Setup plan (M0 — one step still blocked on you: `hf auth login`)

```bash
# 1) HF token on this machine is currently invalid. GigaAM weights are MIT and
#    un-gated, so anonymous download may just work; if it refuses, re-auth:
hf auth login --force
# 2) env
conda create -n bivox python=3.11 -y && conda activate bivox
git clone https://github.com/salute-developers/GigaAM.git vendor/GigaAM
pip install -e vendor/GigaAM[torch]        # torch cu12x wheel resolves per CUDA 615 driver
# 3) weights
hf download ai-sage/GigaAM-v4 --revision rnnt --local-dir models/gigaam-v4-rnnt
# vad ships loadable via gigaam.load_model("vad") (auto-download) or hf download
# 4) (M4, sudo) uinput + input uaccess:
sudo install -D /dev/null /etc/modules-load.d/bivox.conf  # + "uinput" line
sudo udevadm …  # rules: KERNEL=="uinput" MODE 0660 GROUP input; uaccess INPUT_GROUP
```

## 11. Risks & mitigations

| Risk | Mitigation |
| --- | --- |
| Blind-mode desync (autocomplete, bracket-close, caret moves) | verified mode wherever AT-SPI works; append-only bias; clipboard-final downgrade; M3 replay suite finds offenders empirically |
| GNOME 50 overlay stacking quirks | ephemeral window OK; extension later; XWayland hack parked |
| Chromium apps w/o a11y | presence of our client triggers a11y auto-enable; else uinput mode |
| LibreOffice Writer a11y quirks (user-reported M-live) | its EditableText exposes different roles/text-changed semantics; needs a per-app patcher profile in M5 polish (verified via feeds) |
| torch/CUDA install friction | conda env isolated; ONNX-CPU fallback keeps pipeline green |
| Ubuntu appindicator icon theme quirks | Adwaita symbolic fallback bundle |
| ONNX↔torch parity drift (frontend/SP detok) | golden-vector gates G1–G2 block default switch; python worker stays selectable via config |
| ORT CUDA EP lib coupling (cudnn) in deb | CPU-first release; cuda variant isolated package, silent fallback |
| D-013/D-014 scope creep | exit criteria in §13 are hard; anything else = M7 |
| 26.04 (dev host) vs 26.10 (declared target) | develop/debug on 26.04.1 / GNOME 50.1; after the 26.10 / GNOME 51 upgrade re-run the M5 acceptance matrix — Shell-extension JS API and overlay quirks may shift |

---

## 12. Decision Log

| ID | Date | Decision | Alternatives / notes |
| --- | --- | --- | --- |
| D-001 | 2026-11-29 | ASR = **GigaAM-v4 `rnnt`**, streaming, `ctx=320 ms` (160 opt.), `e2e` head, `language=auto`; GigaAM VAD = endpointing only; **`multilingual_v2_rnnt` benched as control in M0** | whisper/v3-class and VAD-loop hacks rejected (§3) |
| D-002 | 2026-11-29 | Bus = Unix-domain socket + **NDJSON**; Python owns mic (no PCM over bus in v1) | gRPC/zenoh/nats rejected (§4.1); shm ring documented for v2 |
| D-003 | 2026-11-29 | Input = hybrid **patcher**: AT-SPI verified → uinput blind diff → clipboard-final; LCP-diff engine; M3 lab mandatory before touching real apps | backend table decided by M3 recorded data |
| D-004 | 2026-11-29 | Overlay = **egui ephemeral window now**, GNOME Shell extension OSD at M5+ | XWayland override-redirect trick parked; layer-shell absent on GNOME |
| D-005 | 2026-11-29 | Hotkey = gsettings **toggle first**, evdev **hold-to-talk at M4** | portal GlobalShortcuts rejected (no release event) |
| D-006 | 2026-11-29 | **Sudo approved in principle** (uinput modules-load + input uaccess udev rule); final confirm before execution | no-sudo fallback: toggle + AT-SPI + clipboard |
| D-007 | 2026-11-29 | Name/location = **`bivox`** @ `~/projects/ai/bivox`; artifacts `bivox-core`, `bivox-ctl`, env `bivox`, device `bivox` | user-chosen |
| D-008 | 2026-11-29 | Platform = Ubuntu 26.x GNOME/Wayland; develop on 26.04.1 (GNOME 50.1), re-verify post-26.10 (GNOME 51) | §2 |
| D-011 | 2026-11-29 | **Tray color FSM**: gray idle / blue armed / red transcribing / **yellow release-OK** (auto mode after `release_delay_ms`=1500 ms of speech — key may be released, Telegram-voice semantics) / green committed / dark-red worker down | replaces OSD feedback channel; tooltip mirrors state |
| D-013 | 2026-11-30 | **M6.1 runtime move:** Rust `asr-worker` on `ort` (ONNX), CUDA-EP probe + CPU fallback; conda/torch demoted to dev-only reference for parity gates G1–G4; bus protocol unchanged | torch runtime keeps 2 GB env + driver coupling; CPU RTF 0.02 already product-grade |
| D-015 | 2026-11-30 | deb layout: **split `bivox` + `bivox-models`** pkgs, same release | fat single / thin+download rejected: update size vs offline-install balance |
| D-016 | 2026-11-30 | **CPU-only ORT for v0.2.0**; cuda variant deferred to v0.3 (probe+fallback already in design) | ship-now variants rejected: cudnn bundling + CI cost for marginal latency |
| D-017 | 2026-11-30 | **amd64 only** initial arch | arm64 untested-hardware risk deferred until a device exists |
| D-018 | 2026-11-30 | **Public GitHub repo** for releases/CI; history scrub before push | private-until-built rejected: CI needs public runner convenience + journey docs are valuable |
| D-014 | 2026-11-30 | **M6.2 delivery:** deb with integrated MIT weights → **GitHub Releases first** (v0.2.0), fat-vs-split + cuda variant = open Qs §14; postinst = uinput/udev only, no user-mods | apt repo later; AppImage/tar.zst as portable companion |
| D-012 | 2026-11-29 | **No OSD window** (client-side OSD impossible on GNOME/Wayland: stacking+position). Core is headless tray daemon; live text → console + injected app; notifications dropped (noisy, focus-stealing). Bubble remake = M5 shell extension; egui learnings in docs/OSD_DESIGN_NOTES.md | XWayland `_NET_WM_STATE_ABOVE` route untested (parked); layer-shell absent |
| D-009 | 2026-11-29 | Push-to-talk **auto mode by default** (`ptt_mode=auto`): key may be released while still speaking; VAD silence ≥ `endpoint_silence_ms` (450 ms) auto-commits; re-press commits now; speechless release = silent cancel; **hold mode** = option | classic hold-only rejected as fatiguing; endpoint semantics live in worker, mode policy in core |
| D-010 | 2026-11-29 | Default hotkey = **Right Alt** (`ptt_hotkey=right-alt`; evdev `KEY_RIGHTALT`, keysym `ISO_Level3_Shift`) — thumb-reachable, optimal for 75 % keyboards lacking right Ctrl. Exact right-side detection requires the evdev path (D-005 phase 1b); gsettings shortcuts cannot distinguish L/R Alt, so the no-sudo fallback uses whatever single combo GNOME allows | user-specified; configurable in TOML (M5) |
| D-019 | 2026-12-01 | **Tray palette redesign** (field report): blue = standby (model loaded), green = listening+transcribing (pre-hold split dropped), yellow = release-OK (kept), red = error (worker down OR models-missing w/ tooltip), committed = brief blue | supersedes D-011 gray-idle/blue-armed; user directive "no subdivision for pre-hold, blue=standby green=listening" |
| D-020 | 2026-12-01 | **Model packs self-describe**: each `bivox-models-*` deb drops `/usr/share/bivox/models.d/<slug>.toml` (slug/name/dir/languages); core scans the dir (no dpkg queries) → tray 🧠 Model submenu lists installed packs, ✓ active, click switches (persist `~/.local/state/bivox/active_model`, worker restart). 🎤 Input submenu via pactl | dpkg-query rejected (dpkg coupling, no metadata); manifest = zero-core-change extension for monolingual/other-pair packs |
| D-021 | 2026-12-01 | **Portable tarball dropped** — BiVox is a system utility (tray + systemd + udev), not an episodic app; deb/apt is the only install path | saves ~1 GB build/space; user directive |
| D-029 | 2026-12-04 | **Fallback latency is a first-class number**: the persistent focus watcher caches per-app injectability (`focus.json` gains `edit_cache` = app→bool, refreshed by ONE background `scan_apps` per unseen app, gated on `last_any` freshness so a dead watcher never feeds a decisive verdict); core pre-opens the capture window at `ctl start` from that hint — measured **0.11 s** vs 2–3 s waiting for the patcher to refuse; the injector's `watch_target` fast-path answers from the cache with ZERO tree walking. Racing is safe: a stale hint just means the injector still works, and its exit 0 closes the window. Capture shows a pulsing blue corner badge + "connecting to bivox…" until its bus reader attaches | field report: ~2 s keypress→window. Breakdown: partial-wait ~0.5 + python ~0.3 + scan_apps ~1.7 (nuc, 15 apps) + eframe ~0.4 — the tree walk was the whale. refusal_test 7/7 (cache fast path), capture_test 8/8 (hint pre-open + injectable-negative) |
| D-034 | 2026-12-05 | **Small settings live in tray submenus, not a separate window**: About (binary-stamped static version + releases URL; no update checker), silence endpoint (400/600/800/1200/2000 ms, persisted under XDG_STATE_HOME and hot-switched via worker ctl.config), injection target (default focused-app/auto-fallback vs always-capture; saved per user). Capture-only opens the existing editable pad at session start, suppresses AT-SPI patcher, and preserves/appends text across sessions. DSH claimed sessions remain plugin-owned. **No IBus, uinput, or injector rewrite**: user confirmed the capture-editor workflow is more useful than direct injection because it offers review/correction before insertion; pause at v0.2.26 yielded to small UI settings, then return to field testing | request 2026-12-05; screenshot-free finite-choice settings; tests capture-only and endpoint live forward |
| D-033 | 2026-12-04 | **Claims cannot be silent or sticky**: (a) watcher `scan_apps` moved to the GLib **main loop** (`idle_add`) — pyatspi is not thread-safe, the background-thread scan hung the watcher under real focus traffic (nuc), and a dead watcher made every hint non-decisive → patcher exit 3 → no capture; (b) core opens capture on exits **3/4/5** — ANY unresolvable injection target, not just the decisive refusal; (c) claimed sessions get a **watchdog** (`BIVOX_CLAIM_TIMEOUT_S`, default 20 s of no speech → cancel) and the desktop **outranks the plugin**: Right-Alt during a claimed session cancels it and starts a fresh unclaimed session on the SAME press (previously the press was swallowed as a stop and dictation was lost); (d) `focus.json` writes use per-pid `.tmp` names — two watchers racing on one tmp file produced concatenated JSON (corrupt `watch_state` → silent fallback); (e) ctl ack: ops polled every 15 ms, reply waits 25 ms — `start claim=true` used to answer `claimed:false` before processing (test-visible race); (f) plugin 0.2.0: `GET /bivox/ping` diagnostics (sockets, uid, XDG_RUNTIME_DIR, reachability) + button errors PERSIST until the next click | triple field report from nuc: plugin silent, capture window absent while DSH runs, dictation via hotkey landed in the tray window; root causes: hung watcher (threaded scan), exit-3 gap, leaked claim, corrupt focus.json, ack race — each proven by a test now (capture_test 16/16 incl. watchdog + takeover; dsh host 13/13 incl. ping) |
| D-032 | 2026-12-04 | **A dev build is identified by its own location, never by what else is installed**: `detect_repo` walks up from the exe to the checkout BEFORE the installed-layout heuristic; the rust worker honors `BIVOX_MANIFEST_DIR` (same seam as core — the guard's isolation now really isolates); doctor's worker pattern is `[a]sr-worke` (matches dev `asr-worker` and packaged `bivox-asr-worker` — the old `bivox-asr-worke` prefix lied "NO WORKER" on a healthy dev box); `scripts/mic_test.sh` rewritten for M6 reality (rust worker, models via env/manifests/dev-tree, no `bivox_asr` remnants) | ryzen field report: crash-loop `No module named 'bivox_asr'` — the November dev unit + dev config (python backend, dead since M6.1) met a half-migrated machine; fixing the config exposed the deeper bug: with the deb present, the dev core resolved repo to /usr/share/bivox and spawned a nonexistent worker binary. Post-mortem honesty: two rounds of M2 "fixes" chased a ghost because the harness runs **debug** binaries while I rebuilt only release — rebuild what the test runs |
| D-031 | 2026-12-04 | **DSH composer plugin = the capability-backend seam** (`dsh-plugin/`, package `@bivox/dsh-composer`): host half reads `bus.sock` (same NDJSON fan-out as bivox-capture) → SSE `/bivox/stream`, relays start/stop/cancel → `core.sock` with **`claim=true`**; browser half registers the composer activity slot (same seam as the experimental voice-input), previews partials, inserts the FINAL via the host's own `inputActions.insertText(text, captureInsertion())` — exact cursor, no AT-SPI, no clipboard. Core gained the session-scoped `claim` flag (CtrlReq field + `start_claimed`): a claimed session spawns NEITHER the patcher NOR capture, and the claim clears on final/cancel; a vanished browser mid-session is cancelled by the plugin so the claim never sticks | user direction (D-030): the DSH composer is the flagship web-field target and a plugin is the clean seam — we own both sides. Claim is session-scoped by design: a global "plugin connected" latch would silently disable desktop injection when the tab sleeps. Routes are unauthenticated (loopback-origin trust, documented) |
| D-030 | 2026-12-04 | **Injection roadmap, priorities set by user**: terminal/VS Code dictation is NOT a priority (coding-by-voice is niche; the capture window is the accepted fallback there). Real targets, ordered: (1) **Telegram Desktop** — chat input is the product's core loop; (2) **web fields**, concretely the DeepSeek Harness composer. Telegram (tdesktop/Qt): the a11y bridge usually DOES expose a message-edit node once toolkit-accessibility is on — the decisive refusal today may be a missing env, not a missing tree → **probe before building** (`--probe telegram-desktop` depth dump). If the tree is thin, no official IPC exists → uinput blind-diff (D-003 phase 2) scoped to its window + clipboard-final on drift. Web (Chromium incl. DSH GUI): a11y activates lazily when an AT client queries — our own scan often enables it, so a first-session miss can self-heal; two durable routes — (a) a **DSH plugin** exposing `composer.insert()` that BiVox core treats as a per-app **capability backend** (clean, we own both sides, zero a11y fragility), (b) a browser **extension** with a content-script paste channel (heavier, only honest path for arbitrary web apps). Preference: (a) for DSH first. **Logged, deliberately not started** | user direction 2026-12-04: terminals/VSCode de-prioritized, Telegram then DSH-composer interesting; "для последней задачи нужно смотреть в сторону плагина для DSH" — agreed, a plugin is the clean seam |
| D-028 | 2026-12-04 | **Capture keyboard contract**: Esc = close (anywhere) · **Enter = copy-all + toast + auto-close** (only while the text field is NOT focused) · Ctrl+C and all editing keys belong to the field (native copy-of-selection, newlines, caret). A fallback pad must not fight the text widget it hosts | v0.2.17 hijacked Ctrl+C at window level — users select a phrase in the field and Ctrl+C silently copied the WHOLE buffer instead (field report); Enter-without-focus is the unambiguous whole-window gesture, and focus state comes free from `Response::has_focus()` |
| D-027 | 2026-12-04 | **Capture window APPENDs across sessions** (replace-mode returns as a config option): each new dictation continues the buffer after one space; the live session owns only the region from `session_start`, so earlier sentences survive partial/final updates. `replace_from` clamps the offset to a char boundary — the field is user-editable and a stale byte offset must never panic. Copy UX: success shows a ~1 s toast (✓ Copied to clipboard), then the window auto-closes and focus returns to the app. **egui hard rule discovered the painful way: `send_viewport_cmd`/`input_mut` must NEVER be called inside `ctx.input()` — nested read→write lock deadlocks the event loop** (the v0.2.15 Esc-freeze; button-close worked because it ran outside the closure) | user field report: Esc froze the window, Ctrl+C did not close; append is the dictation-accumulation default people expect from a fallback pad; unit tests cover append/boundary/space-dedup |
| D-026 | 2026-12-04 | **Universal capture fallback**: when the injector DECISIVELY refuses (focused app has no editable a11y tree — exit 5), core spawns `bivox-capture`, a semi-transparent eframe/egui window (~25% of screen) streaming live text with **Copy to clipboard** / **Close** buttons; copy → `wl-copy` (xclip fallback) → auto-close → GNOME restores focus to the previous window, ready for Ctrl+V. Window survives across sessions; closes on the next successful injection (Some(0)); `scan_apps` skips `bivox-capture` (recursion guard); status exposes `capture:open/closed` | the M2 egui spike failed only on MODALITY/always-on-top — neither matters for a fallback whose promise is "never lose text"; beats per-app injectors for VS Code/Terminal as a v1 universal path (specialized injectors remain M-later); Wayland placement is mutter's (documented, not fought) |
| D-025 | 2026-12-03 | **Injection converges by verified repair, never by per-app heuristics**: Patcher.apply always sends spec-correct CHAR lengths, then polls the span and geometrically re-inserts the shortfall (U+FFFD cut-artifacts stripped from buffer first). Widget quirks are DISCOVERED at runtime, not configured: first repair round measures landed-bytes vs sent-chars and flips `byte_cut` for the session (LibreOffice AT-SPI spends nChars as a BYTE budget — measured: 101 chars sent landed exactly 101 bytes = 57 chars, cut mid-символ → `` in the field). Partials get 120 ms budget, final 1.5 s; drift policy unchanged | per-app length-branching rejected: if upstream fixes Writer the heuristic misfires, while probe-and-repair is correct for spec-compliant AND quirky widgets alike; emulator mode `byte_quirk` + tools/writer_quirk_test.py (4 cases) + live-Writer check lock the semantics |
| D-024 | 2026-12-03 | **Packaging integrity is part of the contract**: file modes enter the models hash-gate (content + modes), release pipeline tracks what was ACTUALLY shipped (`packaging/models.shipped.ver`; mismatch forces ship without bump), doctor distinguishes UNREADABLE / NOT UNPACKED / ON DISK, core's worker_error/tooltip name the honest cause | v0.2.11 shipped manifest mode 600 (tool-created file → cp preserved mode → dpkg-deb inlined it) for 2 releases while every layer blamed the disk; content-only hashing + conflated doctor made it invisible |
| D-023 | 2026-12-02 | **Zero dev paths in production binaries** (field report: nuc worker searched `/home/denis/projects/ai/bivox/models`): repo root derived from EXECUTABLE location (walk-up to `tools/atspi_inject.py`), python via env→CLI→config→system (dev conda path lives in dev config.toml only), worker models resolution: env→manifests (dir must be UNPACKED, half-installed pack = "models missing")→dev CWD→actionable exit 4; missing packs ⇒ worker NOT spawned (red tray + apt hint + 30s re-check); `tools/no_dev_paths_test.py` guard fails the build if `/home/denis|miniconda3|projects/ai/bivox` appears in shipped binaries (toolchain panic-paths whitelisted) or if no-models run doesn't name the apt remedy | hardcoded defaults rejected: "works on my machine" by construction; `str_or` semantics kept (models_dir="" is meaningful), empty-value handling localized to worker_binary resolution |
| D-035 | 2026-12-06 | **Strategic fork: prose-first dictation; IBus shelved; growth = point injectors.** The voice-input limit is semantic, not technical — shell/code tokens have no natural spoken form (`rm -rf /` is unpronounceable; `#include <iostream>` is the wrong medium) and auto-execution risk makes terminal/code editors **permanent honest-refusal targets**, not gaps to close. Product identity = prose dictation + **capture window as first-class draft surface** (continue the thought, prune duplicate attempts, copy the result — D-026/27/28) + **point injectors** per the D-031 pattern (own both sides, zero a11y fragility; the Telegram probe of D-030 stays the next candidate). Myna field trial (2026-12-06, intuitive, non-systematic): IBus does deliver into the terminal, but underlined preedit + ~3 s endpoint pause disorient; the window workflow wins everyday tasks — hotkeys make the copy+paste friction nearly invisible | IBus engine as a system-wide channel: shelved (MYNA_COMPARISON pause confirmed by field evidence); manual per-app backend toggle considered, rejected in favor of auto-discovery + override (D-025 grain); "works everywhere" rejected as a goal — Wayland has no universal text-input surface |
| D-036 | 2026-12-06 | **Post-0.2.27 polish axes (field-driven).** (a) **Capture-window visual upgrade** within the Wayland ceiling (mutter owns stacking/placement — no topmost, no pointer anchor; D-012/D-026): typography, color, layout, badge — not a floating HUD. (b) **User-triggered "Insert" automation**: after review in the window → copy final → close → **verify focus returned to the target** (focus.json edit_cache, D-029) → synthesize Ctrl+V via uinput (sudo step approved in principle D-006; absent from the shipped runtime — re-enable + careful sequencing); focus-verify failure or missing uinput → clipboard + toast fallback — never blind, never lost. Review is preserved: insertion is an explicit user action toward a verified target | Auto-paste without focus verification rejected (D-033 lesson); replacing the window with direct injection rejected (field evidence above) |
| D-037 | 2026-12-06 | **CI/CD phase starts (0.2.27 soaking in the field).** GitHub Actions on **ubuntu-24.04** — resolves the glibc floor (binaries built on 26.04 need glibc ≥ 2.43, README): CI on push/PR = release build of core + asr-rs (`--locked`) + core unit tests + the two headless guards (no-dev-paths D-023, refusal D-033, both verified headless-capable). Closes the D-018/M6.2 CI promise — until now no workflow existed and every build was a laptop build. **Releases stay local/deliberate in phase 1**: a tag-triggered CI release would duplicate scripts/release.sh (notes + models-link judgment + state commits = two sources of truth); phase-2 candidates: tag-triggered code-only deb build, models-parity job (G1/G2 with payload download), xvfb live suites | Full test battery in CI rejected for v1 (needs display/models/mic — live suites stay local); auto-release rejected for now (conflicts with release.sh's notes/state flow) |
| D-038 | 2026-12-06 | **Repo relocated into the DSH session workspace**: canonical dev path is now `~/projects/ai/deepseek-harness-workspace/bivox` (was `~/projects/ai/bivox`, D-007's location clause superseded — historical entries keep their original paths). Reason: inside the sandbox-writable area, agent-assisted development stops needing per-write approvals. Move verified lossless BEFORE the old path was removed (14309/14309 files, byte-identical tracked files, git HEAD+status intact); repathed: dev systemd units (`~/.config/systemd/user/bivox-{core,hotkey}.service`), dev `config.toml` (`patcher_script`), `scripts/m6_export.py` (ROOT). **After such a move: `systemctl --user daemon-reload` + restart both services**; historical docs/runs keep old paths by design | Alternative kept: repo outside the workspace + approval per write — rejected by user as friction for ongoing development |
| D-022 | 2026-12-02 | **Release policy: models ship only when payload changes.** Code `bivox_*.deb` every release (VER); models `bivox-models-ru-en_*.deb` version-independent (dist/models.ver), gated by 17-file SHA-256 vs dist/models.sha256 (`--force-models` overrides). Code-only releases link the **permanent** download URL of the last models-bearing release. Version coupling loosened: code Recommends models (no `=`), models Depend bivox ≥ | GitHub has no cross-release asset alias; but release-download URLs are immutable & apt keeps models installed independently → link suffices; `latest/download` alias rejected (forces 499 MB re-upload) |

---

## 13. M6 plan — production runtime & packaging (2 major tasks)

### M6.1 — Complete move to ONNX: drop conda/torch; Rust worker on `ort`
Evidence (investigated 2026-11-30): GigaAM ships **streaming ONNX export**
(`to_onnx(streaming=True)`) whose graphs carry **state tensors as
inputs/outputs** (encoder chunk/conv caches, predictor RNN state);
`OnnxGigaAMStreaming` keeps the same semantics as the torch stream, and ONNX
Runtime already does CUDA-EP with automatic CPU fallback (`_providers_list`).
Measured CPU baseline: full-context RTF 0.02 (≈50× realtime) — CPU is a
complete product, CUDA is a latency/parallelism bonus.

```
gigaam-onnx-export (python, dev-only)     asr-worker-rs (Rust, runtime)
┌───────────────────────────────┐         ┌────────────────────────────────┐
│ v4_rnnt: encoder_streaming,   │  .onnx  │ PortAudio/pipewire capture     │
│ predictor, joint, advance(?), │────────▶│ FeatureExtractor (rustfft +    │
│ vad, tokenizers .model, yaml  │  +yaml  │   mel from cfg)  [parity gate] │
│ (python reference kept for    │         │ ort sessions: CUDA EP probe →  │
│  golden tests & re-export)    │         │   CPU fallback; io_binding,    │
└───────────────────────────────┘         │   persistent session states    │
                                          │ RNNT greedy loop (transcribe_  │
                                          │   partial deltas), SentencePiece│
                                          │   detok (pure-rust piece map + │
                                          │   byte-fallback), VAD window +  │
                                          │   endpointer (D-009/D-011)      │
                                          │ → SAME NDJSON bus protocol      │
                                          └────────────────────────────────┘
core (Rust) supervisor: config `worker.backend = "rust" | "python"` (default
rust once gates pass; python stays as reference/dev tool — no runtime need)
```

**Parity gates (must all pass before default switch):**
- G1 feature parity: rustfft/mel frontend vs Python `FeatureExtractor` —
  max |Δ| < 1e-4 on 3 fixtures;
- G2 text parity: per-packet partials + finals identical (or WER-0 after
  normalization) on ru/en/mixed fixtures — reuse `tools/m1_check.py` against
  the Rust worker unchanged (protocol-identical);
- G3 timing: streaming cadence ≥ same as torch-GPU today (partials ≥4 Hz) on
  **CPU only**; GPU-ORT bonus pass when EP available;
- G4 full regression: M1 21/21, M3 14/14 (engine unchanged), E2E 8/8,
  stress 4/4 with `worker.backend=rust`.
Risks: SentencePiece detok in Rust (mitigate: static vocab file dumped from
.model at export; byte-fallback decode for unknowns); feature-frontend bit-
match (mitigate: golden vectors); ONNX Runtime CUDA EP needs bundled
cudnn9/cublas — ship as optional variant (§ M6.2).

### M6.2 — deb package with integrated weights (MIT allows redistribution)
- **Artifacts (D-015..D-018):** split pair **`bivox_<ver>_amd64.deb`** (binaries
  ~10 MB) + **`bivox-models_<ver>_all.deb`** (~700 MB data pkg, Recommends
  relation) — both in one GitHub Release (tag `v0.2.0`) with SHA256SUMS; plus
  portable `.tar.zst`. **amd64 only** for now. **CPU-only ORT** for v0.2.0;
  `bivox-cuda` may follow in v0.3 (runtime probe + silent CPU fallback keeps
  the same code path either way). Public GitHub repo + Actions CI. apt repo
  (Cloudsmith/GH-Pages-apt) later, out of scope.
- **Layout:** binaries `/usr/bin/bivox-{core,ctl,hotkey,asr-worker}`;
  ONNX data `/usr/share/bivox/models/` (~0.7 GB: v4-rnnt streaming graphs +
  vad + tokenizers); systemd user units + autostart; tray icon; udev rule
  file. Dependencies: `libasound2`, `libpipewire`, `wl-clipboard`,
  `python3 {python3-gi,python3-pyatspi}` (injector only), `ca-certificates`.
  **No conda, no torch anywhere in the installed product.**
- **Models pkg layout:** `/usr/share/bivox/models/*.onnx|*.yaml|*.model` —
  versioned together with app via release tag; app reads BIVOX_MODELS_DIR
  override (dev/tests) → system path → ~/.local/share fallback.
- **postinst (root by design):** installs modules-load.d uinput line,
  99-bivox.rules, reloads udev; prints `usermod -aG input <user>` hint
  (never auto-modifies users); `systemctl --user enable` via user marker or
  documented manual step.
- **CI:** GitHub Actions ubuntu-24.04 builder: cargo build --release,
  ort static-linked, ONNX export step (from HF ai-sage) baked into data
  artifact, dpkg-buildpackage, integration smoke runner (rust worker on
  fixtures, xvfb-free headless), release upload. Self-update later
  (out of scope).
- **Versioning:** M6 lands as **v0.2.0** ("all-Rust, packaged"); v0.1.0 tag
  = current M5 state (python worker) so history is installable.

### M6 exit criteria
1. Fresh Ubuntu 24.04/26.04 VM: `apt install ./bivox_*.deb` → Right-Alt
   dictation ru⇄en into Text Editor; zero python/conda processes at runtime
   (injector aside); all suites green against packaged build.
2. deb size documented & acceptable (<1 GB); install time < 30 s on SSD.
3. Boot-to-ready (session armed) < 3 s after login (no 9 s model load —
   ONNX mmap warm-up + tiny VAD first).

## 14. M6 decisions (asked & settled 2026-11-30)

1. ✅ **Split packages** — `bivox` (code) + `bivox-models` (data): lighter app
   updates, one release holds both (D-015).
2. ✅ **CPU-only for v0.2.0** — RTF 0.02 already 50× realtime; `bivox-cuda`
   candidate for v0.3, same code path (D-016).
3. ✅ **amd64 only** initially; arm64 on demand with real test hardware (D-017).
4. ✅ **Public GitHub repo** — required for Releases + Actions CI; MIT-clean;
   push at M6.2 execution after final history scrub (feeds/ stay gitignored)
   (D-018).

---

*Maintained by the project; update the Decision Log rows instead of adding new
sections.*
