<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/bivox-logo-dark.svg">
  <img src="images/bivox-logo-light.svg" width="160" alt="BiVox">
</picture>

# BiVox

**Live voice dictation for Ubuntu GNOME (Wayland): press Right-Alt, speak, and the text appears in the focused app — with automatic Russian ⇄ English switching, fully on your machine.**

**[English](README.md)** | [Русский](README.ru.md)

Speak a mixed sentence — BiVox writes both languages correctly. No cloud, no accounts, no telemetry: audio never leaves your PC. Recognition runs on [GigaAM-v4](https://huggingface.co/ai-sage/GigaAM) ONNX graphs, CPU-only, streaming: text grows live as you talk, ~50× faster than real time on a desktop CPU.

## How it works

- **Push-to-talk** on **Right-Alt**. Default *auto* mode: press, speak, pause ~0.6 s — the session ends and the final text is committed. Hold the key down and it behaves like a walkie-talkie (*hold* mode).
- **Verified injection.** BiVox writes through the accessibility bridge (AT-SPI2), reads the document back, and patches **only its own span** — your existing text can't be destroyed. If the focused app exposes no editable field, BiVox **refuses** instead of typing blind.
- **Tray colors** tell the state at a glance: 🔵 armed · 🟢 listening · 🟡 safe to release (auto mode, Telegram-style) · 🔴 error (tooltip + `doctor` name the exact cause).
- **Tray menus:** 🧠 Model (switch installed model packs) and 🎤 Input (pick the microphone).
- **Capture fallback.** When an app refuses injection (GNOME Terminal, Electron without a11y), a semi-transparent window opens instead, streaming your words live — **Copy to clipboard** puts the text on the clipboard and returns focus to your app, ready to paste. Dictation is never lost.

<div align="center">
<img src="images/screenshot.png" width="700" alt="BiVox capture window streaming dictation with Copy-to-clipboard button">
</div>

## Supported apps

| Apps | Reliability |
| --- | --- |
| GNOME Text Editor, gedit, LibreOffice Writer | ✅ verified patch, exact to the character |
| VS Code, Chrome, Telegram (Electron) | ⚠ best-effort (partial a11y trees) |
| GNOME Terminal | ❌ refuses synthetic input by design — the capture window streams instead |
| Apps with no accessible text field | ❌ honest refusal (data safety first) |

## Installation

Requires **Ubuntu 24.04+ (amd64), GNOME on Wayland, PipeWire**. Two packages from [Releases](https://github.com/DirectX/bivox/releases): the engine (~8 MB) and the model pack (~500 MB, one-time).

```bash
# 1. download both .deb files from the latest release, then:
sudo apt install ./bivox_<ver>_amd64.deb ./bivox-models-ru-en_<mver>_all.deb

# 2. restart the services in your desktop session
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey

# 3. tray icon turns blue — press Right-Alt and speak
```

**Nuances worth knowing:**

- **Run `apt install` from your desktop session** (a terminal in your graphical login), not from a root SSH shell — the postinst activates user services for the logged-in user; an XDG autostart helper covers the case if it misses (services come up at next login).
- **Accessibility bridge:** GNOME ships with `toolkit-accessibility = off`. BiVox enables it at startup automatically, but **apps launched before the flip stay invisible** until restarted. Simple rule: install BiVox, then open your editors. Or check manually: `gsettings get org.gnome.desktop.interface toolkit-accessibility` → `true`.
- **Hotkey permissions:** the watcher reads raw key events (`/dev/input/event*`) — a shipped udev rule grants the active session access via `uaccess`. If Right-Alt does nothing right after install, **log out and in once** (or run `systemctl --user restart bivox-hotkey` from your session).
- **glibc floor:** binaries built on Ubuntu 26.04 need glibc ≥ 2.43. On 24.04 (glibc 2.39) prefer a deb built on 24.04, or build from source (`cargo build --release`; see [CLAUDE.md](CLAUDE.md)).
- **Models are versioned separately** (D-022): code-only releases don't re-download 500 MB; the release notes link the models package you need.

## Diagnostics

`bivox-ctl doctor` audits the whole chain — a11y setting and bridge, services, worker, model packs (with exact repair commands), patcher, logs — and prints what to do. Other verbs: `status`, `toggle` (auto ⇄ hold), `cancel` (roll back the current dictation), `start`, `stop`, `quit`, `config ctx_ms=160|320|640 head=e2e|raw` (hot-switch recognizer context and output head: `e2e` = punctuated text, `raw` = plain).

Config: `/usr/share/bivox/config.toml` — PTT mode (`auto`/`hold`), release delay, endpoint timing, VAD thresholds, worker backend, microphone source (also switchable from the 🎤 tray menu). Edit, then restart both services.

## Building from source

Rust (stable) + `scripts/build_deb.sh` produces both debs; the architecture, decision log and the full test battery live in **[CLAUDE.md](CLAUDE.md)** — the single source of truth for development.

## License

MIT — see [LICENSE](LICENSE). Model weights: [GigaAM](https://huggingface.co/ai-sage/GigaAM), also MIT, free for commercial use.
