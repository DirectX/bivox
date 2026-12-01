# BiVox v0.2.0 — first public release

All-local, near-zero-latency **ru⇄en live voice dictation** for GNOME/Wayland:
press **Right-Alt**, speak, text appears in the focused app — streamed, with
automatic language switching. No cloud, no torch/conda at runtime.

## What's inside

| Asset | What |
| --- | --- |
| `bivox_0.2.0_amd64.deb` (7.9 MB) | binaries (`bivox-core/ctl/hotkey/asr-worker`), systemd user units, udev rules, `/usr/share/bivox/config.toml` |
| `bivox-models_0.2.0_all.deb` (499 MB) | GigaAM-v4 RNN-T **streaming ONNX** graphs + VAD + golden frontend tables (MIT, re-distributed) |
| `bivox-0.2.0-portable.tar.zst.01/.02` | no-root portable build (`cat *.01 *.02 > portable.tar.zst && tar --zstd -xf`) |
| `SHA256SUMS` | checksums for all assets |

## Install

```bash
sudo apt install ./bivox_0.2.0_amd64.deb ./bivox-models_0.2.0_all.deb
sudo usermod -aG input $USER     # once; then re-login
systemctl --user enable --now bivox-core bivox-hotkey
```

Then: focus any text field → **hold Right-Alt** → speak → watch the tray
(blue=armed, red=transcribing, **yellow=you can release now** (auto mode,
1.5 s), green=committed). Pause ~600 ms and the session commits itself.
Second press = commit now. `bivox-ctl status` / `watch` for console text.

## Highlights (vs v0.1 dev)

- **All-Rust runtime**: ONNX Runtime (`ort`, statically linked), CPU-only,
  RTF ≈ 0.14 (7× realtime headroom on 320 ms chunks); boot-to-armed < 3 s.
- **GigaAM-v4 RNN-T streaming** (238M, ru-en, MIT): en WER 0.0% on test refs,
  ru avg 5.99 vs Whisper-large-v3 16.0; native code-switching in one pass.
- **Verified text injection** (AT-SPI LCP-diff, append-anchored — your
  existing text is never destroyed; p95 patch latency 1 ms).
- **Telegram-style auto mode** (D-009/D-011): key release mid-speech is fine;
  VAD endpoint commits; misfire cancels silently.
- Tray color FSM; hotkey via evdev (Right-Alt, D-010); systemd autostart.

## Known limitations (roadmap in README §13/§14, docs/)

- LibreOffice Writer needs a per-app a11y profile (M-polish).
- No OSD bubble yet — GNOME/Wayland forbids client-side topmost windows;
  shell-extension bubble planned (docs/OSD_DESIGN_NOTES.md).
- uinput blind-diff fallback for non-a11y apps: deferred.
- amd64 only; CPU-only (cuda variant = v0.3 candidate).

## Proven at this tag

M1 21/21 · M2 9/9 · M3 14/14 · hotkey 9/9 · E2E editor 8/8 · stress 4/4 ·
G2 parity 3/3 fixtures (exact text vs torch reference, incl. final token).

Architecture, decisions (D-001…D-018) and the full milestone journey:
see **README.md**.
