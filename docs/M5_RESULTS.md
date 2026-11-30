# BiVox M5 results — 2026-11-30 04:49:43

## Delivered
1. **TOML config** — `config.toml` (+ `--config`): ptt_mode, release_delay_ms,
   autostart_patcher (off | auto | "<app>"), patcher_python; worker:
   device/cpu, ctx_ms, vad thresholds & window, input index.
2. **Hot-switch** — `bivox-ctl config ctx_ms=160 head=e2e|raw` → core →
   `ctl.config` on bus → worker live (verified: ctx_ms=160 via sys.ping).
3. **Auto-patcher (repo default ON)** — core spawns `tools/atspi_inject.py` on
   session start; `autostart_patcher = "auto"` resolves the *focused* app via
   an AT-SPI focus probe (the 16/16 soak ran in this mode: every pass text
   landed in whatever editor held focus). Manual runs unchanged.
4. **Full-chain stress: 16/16 passes** (~5 min soak; mixed ru→en fixture ×16,
   core+worker+patcher+editor): every pass — endpoint commit, >40 chars,
   final-30-chars verified inside the editor buffer. Zero drifts, zero hangs.
   (`tools/stress_test.py`, run with system python3)
5. **systemd user services** — `bivox-core.service`, `bivox-hotkey.service`
   (enabled + active; release binaries, PartOf=graphical-session; hotkey runs
   via `sg input` until re-login picks up group membership).
6. **`scripts/install.sh`** — idempotent: release build, uinput/udev/input
   group, wl-clipboard, conda+system python deps, units install+enable.

## Live stack state
- services: active/active; tray daemon + worker + Right-Alt watcher autostart
- config: /home/denis/projects/ai/bivox/config.toml
- logs: runs/worker.out, runs/patcher.out, runs/commits.jsonl,
  journalctl --user -u bivox-core

## Remaining polish (deferred, non-blocking)
- LibreOffice Writer patcher profile (per-app roles/lag semantics)
- uinput blind-diff fallback (non-a11y apps) + clipboard-final on freeze
- GNOME extension OSD bubble (spec + stashed egui notes in OSD_DESIGN_NOTES.md)
- 2-strike drift heuristic unification (M3 lab ↔ live injector)
- commit-aware Esc rollback (verified-mode undo via recorded ops)

## Suite totals
M1 21/21 · M2 9/9 · M3 14/14 · hotkey chain 9/9 · E2E editor 8/8 ·
full-chain stress 16/16
