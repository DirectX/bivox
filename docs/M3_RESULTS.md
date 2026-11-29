# BiVox M3 results — 2026-11-29 20:16:30

## Delivered
- `tools/bivox_patch.py` — pure diff/patch engine + **AT-SPI widget emulator**
  (models GTK4 lagging a11y readback, external user edits, caret moves).
  Lab spec, 14-check suite green: `python3 tools/m3_replay.py`.
- `tools/atspi_recorder.py` — live JSONL feed recorder (focus/text/caret @50 ms,
  sha256-redacted) — smoke-passed against gnome-text-editor earlier.
- Feed replay hook (S8): redacted length-streams replay through the patcher.

## Policy validated in lab (PatcherCore)
1. **Model-anchored LCP ops** — delete never extends past our model span ⇒
   user end-appends shift right and survive (I2).
2. **Settle-reads** — double-read with prefix rule absorbs GTK4 cache lag
   (13 lag hits exercised, 0 false drifts in S1).
3. **True (non-prefix) drift ⇒ freeze + downgrade** — no live edits after
   conflict; user text untouched; M4 finishes via clipboard-replace of our span.
4. Rescoring tail rewrites converge; fuzz 60 trials, invariant-clean.

## Live-vs-lab divergence (why injector keeps its proven policy for now)
Porting freeze-on-first-non-prefix-drift to the *live* editor made E2E fail
(early freeze at ~2 patches; transient non-prefix reads from GTK4's async cache
are more frequent than the emulator models). The live patcher's original
**adopt-reality + lag-classify** behavior passes E2E 8/8 (p95 1 ms, 31/49 lag
records self-absorbed, zero true desyncs) — restored at 711cb94, re-verified.

**M4 hardening plan:** two-consecutive-non-prefix-reads-before-freeze heuristic
(or drift-rate window), richer emulator (interleaved del+ins async reads),
then unify. This is exactly what the M3 lab exists for.

## Suite state
- m3_replay.py: **14/14** (with feed; 13/13 without)
- e2e_editor_test.py: **8/8**
- m1_check.py: **21/21**
