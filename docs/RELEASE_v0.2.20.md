# BiVox v0.2.20 — the capture window now appears in ~0.1 s (was ~2 s)

Your timing observation was exact, and the breakdown (measured) was:

| stage | cost |
| --- | --- |
| wait for first partial before patcher spawns | ~0.5 s |
| python + pyatspi boot in the patcher | ~0.3 s |
| `scan_apps` — the a11y tree walk before refusing | **~1.7 s** (nuc, 15 apps) |
| eframe window init | ~0.4 s |

The tree walk was the whale. Fix (D-029): the persistent focus watcher —
which already logs every focus event — now also caches **per-app
injectability** (`edit_cache` in `focus.json`, one background scan per unseen
app, never blocking the event callbacks). At `ctl start` core reads that hint:
focused app known to be non-injectable → **the capture window opens
immediately, in parallel with the patcher** — measured **0.11 s** in the
integration test. The patcher's `watch_target` uses the same cache, so even
the old refusal path got ~1.7 s faster.

**Racing is safe by construction**: if the cached verdict is stale and the
injector actually writes, its exit 0 closes the window (the close-on-success
logic from v0.2.15). The cache is gated on focus freshness — a dead watcher
never feeds a decisive answer.

## Also in this release
- **Connecting feedback** (your UX note): the window paints a pulsing blue
  dot in its top-right corner + "connecting to bivox…" header until its bus
  reader attaches — no more silent empty window.
- **Roadmap logged, not started** (D-030, per your direction): terminals and
  VS Code are de-prioritized (capture window is the accepted fallback there);
  next real targets are Telegram Desktop (probe the Qt a11y tree first — the
  refusal may be a missing env, not a missing tree) and web fields via a
  **DSH plugin seam** (`composer.insert()` as a per-app capability backend —
  we own both sides, zero a11y fragility; a browser extension remains the
  heavier general-web option). Notes are in the Decision Log; implementation
  awaits your go.

## Verified
- `capture_test.py` **8/8** — includes: hint pre-opens the window in 0.11 s
  with a patcher that never exits (only the hint can open it), and the
  negative case (injectable hint must NOT pre-open — the patcher owns it).
- `refusal_test.py` **7/7** — cache fast path decisive with zero tree
  walking, both directions (non-injectable refuses, injectable targets).
- Full battery at tag: M1 21/21 · M2 9/9 · M3 13/13 · E2E 8/8 · m4 9/9 ·
  writer-quirk 4/4 · G2 3/3 · no-dev-paths guard PASS · unit tests 3/3.

## Install

```bash
sudo apt install ./bivox_0.2.20_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```

Code-only release per D-022 (models unchanged, v0.2.8 — URL embedded in deb).

<!-- bivox-install-matrix -->
## Install

| Component | Package |
| --- | --- |
| Engine (code) | `bivox_0.2.20_amd64.deb` (this release) |
| Models (unchanged, v0.2.8) | [https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb](https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb) — already installed if you have any BiVox ≥ 0.2.6 |

```bash
sudo apt install ./bivox_0.2.20_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```
