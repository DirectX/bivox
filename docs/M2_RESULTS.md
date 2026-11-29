# BiVox M2 results — 2026-11-29 13:34:54

Check suite: `python tools/m2_check.py` (needs built `core/target/debug/`,
conda env `bivox`; drives real `bivox-core` + worker + `bivox-ctl`).
Visual demo: `scripts/m2_demo.sh` (overlay + tray on desktop, looped fixture).

## Verdict: 9/9 PASS

| Area | Result |
| --- | --- |
| G end-to-end demo | worker→bus→core→commits.jsonl: full **ru+en** fixture committed with `reason=endpoint`; FSM cycles listening→speaking→ready→idle; ctl toggle/cancel accepted |
| I resilience | `kill -9` worker → state=worker down (tray/overlay reflect) → **auto-respawn** → idle; crash budget 3/min, **graceful exit (code 0) = free restart** |
| H no-worker | `ctl start` without worker → clean `worker down` state, no crash |

## Rust core (new in repo)
- `core/src/lib.rs` — bus client (reconnect+writer thread), `core.sock` ctl
  server, worker supervisor
- `core/src/bin/core.rs` — eframe/egui translucent overlay (Cyrillic font,
  VAD level bar, state machine, D-009 auto/hold), SNI tray (pure-rust **ksni**
  backend — no GTK system deps), commit sink `runs/commits.jsonl`
- `core/src/bin/ctl.rs` — `bivox-ctl start|stop|cancel|toggle|status|quit`
- `tools/m2_check.py`, `scripts/m2_demo.sh`

## Findings / notes
- eframe: window transparency requires **0.31+** (`with_transparent`);
  `tray-icon` needs `default-features=false, features=["ksni"]` to avoid the
  GTK/libappindicator system-dep — builds and registers fine with GNOME's
  appindicator host (StatusNotifierWatcher).
- **D-009 auto semantics proven on real recitation audio**: a >endpoint
  rhetorical pause *correctly* ends and commits the session (dictation
  semantics). Product default stays 450 ms; the G-scenario uses 2000 ms to
  keep the fixture one session.
- Overlay window stacking on GNOME: shown as mapped toplevel (per D-004
  acceptable for v1); GNOME-extension OSD remains M5+.
