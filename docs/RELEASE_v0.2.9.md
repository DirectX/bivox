# BiVox v0.2.9 — red tray is no longer terminal

Your doctor output diagnosed it precisely: models repaired (0.2.7 on disk,
manifest visible to doctor) — but the tray stayed **red forever**, and
`worker_restarts: 3` with `budget exhausted` in the journal.

## Root cause: three compounding supervisor flaws
1. **Terminal budget.** 3 fast crashes → core NEVER respawns again. The budget
   exists to stop tight crash-loops, but it turned every transient failure
   (boot with models missing/broken) into a permanent dead state requiring a
   manual `systemctl --user restart bivox-core bivox-hotkey`.
2. **Ready computed once at boot.** Your sequence: code 0.2.8 installed →
   core booted while models were still broken (0.2.6's hard dep) → manifest
   scan empty → dev-fallback path → worker `NoSuchFile` ×3 → budget dead.
   Repairing models afterwards changed NOTHING without a restart.
3. **Indistinguishable red.** Tooltip said "models missing" even though models
   were present — the real state was "worker crashing".

## Fix (verified on a reproduction of your exact sequence)
- Budget exhaustion **degrades to a slow retry**: worker respawned every 30 s,
  and before each attempt core **re-reads model manifests + ready state**.
  The moment `bivox-models-ru-en` becomes valid (apt repair, or any fix), the
  next retry resets the budget and connects — **no manual restart, ever**.
- Successful bus connect clears slow-retry + resets budget.
- Tooltip now distinguishes: `⛔ models missing: sudo apt install bivox-models-ru-en`
  vs `⛔ worker crashing (last error line), retrying every 30s`.
- `bivox-ctl status` gained `models_path`, `slow_retry`, `worker_error`;
  doctor verifies the manifest's `dir` is actually unpacked (`ON DISK ✓` /
  `NOT UNPACKED ✗`) and interprets the degraded state with the exact cause.

**Reproduction test:** rust worker + bad manifest dir → 3 crashes → "budget
exhausted — slow retry every 30s" → repair manifest → healed in 6 s
(`model packs appeared since boot — budget reset` → `worker bus connected`),
zero manual intervention.

## Also
- M2 suite made deterministic (latent since day one): the systemd bivox-core
  service raced the test core for sockets (2 s respawn after pkill), and the
  G fixture's `--exit-after 0.8` let the worker exit gracefully right before
  the bus-alive assertion. Now: units stopped/restored around the test,
  fixture holds through the assertion window. 9/9 twice in a row.

## Assets
Code-only release per D-022: models payload unchanged (v0.2.7, see install
matrix). If your tray is red right now: **do nothing** — v0.2.9 heals it
within 30 s of the models becoming valid; or upgrade and it heals instantly.

Suites at tag: M1 21/21 · M2 9/9×2 · M3 13/13 · E2E 8/8 · refusal 5/5 ·
G2 3/3 · stress 2/2 · boot-race recovery verified.

<!-- bivox-install-matrix -->
## Install

| Component | Package |
| --- | --- |
| Engine (code) | `bivox_0.2.9_amd64.deb` (this release) |
| Models (unchanged, v0.2.7) | [https://github.com/DirectX/bivox/releases/download/v0.2.8/bivox-models-ru-en_0.2.7_all.deb](https://github.com/DirectX/bivox/releases/download/v0.2.8/bivox-models-ru-en_0.2.7_all.deb) — already installed if you have any BiVox ≥ 0.2.6 |

```bash
sudo apt install ./bivox_0.2.9_amd64.deb
```
