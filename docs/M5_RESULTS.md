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
4. **Full-chain stress: 4/4 (+16/16 soak before hardening)** —
   `tools/stress_test.py`, system python3. Per pass asserts: `patcher spawned`
   in core log, endpoint commit, MARKER line intact at buffer pos 0, committed
   tail appears exactly k-th time after pass k (append grows, never doubles,
   foreign content preserved). Zero drifts, patch lat p95 1 ms.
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

## Bug hunt of the day (why the first 16/16 was false)
1. **auto-patcher never spawned in stress** — `spawn_patcher()` was hooked only
   into `core.start()` (ctl/tray/hotkey), but the worker's `--auto-ctl` starts
   sessions worker-side. Core now *adopts* worker-initiated sessions (status
   `listening` -> FSM + patcher spawn).
2. **Data-safety bug found by review, not by tests**: injector cleared the
   buffer (`clear=True` legacy) — a live auto-session on a non-empty document
   would have destroyed user text. Now **anchor=end** default: dictated text is
   appended after existing content, edits are span-scoped (marker@0 asserted in
   every stress pass).
3. **gnome-shell shadowed focus resolution** — `--app auto` fell back to
   shell's always-FOCUSED frame; excluded, deep FOCUSED-widget walk added.
4. **gnome-text-editor draft restore** accumulated buffers across runs and
   faked passes 2+; stress now wipes
   `~/.local/share/org.gnome.TextEditor/drafts` before each run.
5. **Two cores raced** (orphan from a previous manual run hijacked the bus);
   core now has a **single-instance guard** (`status` probe on core.sock at
   startup -> exit if another live core answers).
6. Meta: two test-runner self-kills via `pkill -f` matching the caller's own
   command line (bracket patterns still leak when the pattern appears in a
   sibling cp/grep on the same line) — split commands when cleaning up.

## Remaining polish (deferred, non-blocking)
- LibreOffice Writer patcher profile (per-app roles/lag semantics)
- uinput blind-diff fallback (non-a11y apps) + clipboard-final on freeze
- GNOME extension OSD bubble (spec + stashed egui notes in OSD_DESIGN_NOTES.md)
- 2-strike drift heuristic unification (M3 lab ↔ live injector)
- commit-aware Esc rollback (verified-mode undo via recorded ops)

## Suite totals
M1 21/21 · M2 9/9 · M3 14/14 · hotkey chain 9/9 · E2E editor 8/8 ·
full-chain stress 16/16
