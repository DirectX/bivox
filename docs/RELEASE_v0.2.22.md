# BiVox v0.2.22 — dev-box crash-loop, root-caused to three real bugs

The ryzen field report (`worker_error: ...bivox_asr... ModuleNotFound`) was a
healthy deb install fighting a half-migrated dev checkout — and pulling that
thread exposed three genuine defects, all fixed here.

## 1. `detect_repo` trusted the machine, not the binary (the whale)
A dev build run from `<repo>/core/target/*` decided it was "installed" merely
because `/usr/share/bivox/config.toml` exists on the box — then resolved the
worker to `/usr/share/bivox/asr-rs/target/release/asr-worker` (nonexistent)
and crash-looped. Dev vs installed is now decided by **the executable's own
location** first; the deb layout check is the fallback. Machines with both a
checkout and an install (the common dev reality) work correctly in both roles.

## 2. The rust worker ignored `BIVOX_MANIFEST_DIR`
Core honored the env override; the worker hardcoded `/usr/share/bivox/models.d`
— so the no-dev-paths guard's isolation silently found the real packs on any
box with the deb installed. Now both sides share the same manifest seam (D-023
symmetry).

## 3. Doctor lied "NO WORKER" on a healthy dev box
The process pattern was the packaged name prefix (`bivox-asr-worke`); the dev
binary is `.../asr-rs/.../asr-worker` — no match. Pattern is now `[a]sr-worke`
(15-char comm-safe), covering both names.

## Also
- `scripts/mic_test.sh` rewritten for M6 reality: builds/uses the **rust**
  worker from the dev tree, models resolve via `BIVOX_MODELS_DIR` env →
  installed manifests → `<repo>/models` fallback, no dead `bivox_asr`
  references. **Running from a checkout without installing anything:**
  `scripts/mic_test.sh` (foreground, tray + hotkey via `sg input`), or
  point the dev systemd unit at the checkout with `worker_backend = "rust"`
  in `config.toml` (done on this machine — dev config now matches runtime).
- M2 harness: worker identity check is backend-agnostic (rust or python),
  pgrep pattern fixed to ERE; dev `config.toml` default switched to the rust
  backend (the python/torch worker left the product with M6.1; the conda env
  remains for the m1/m2 reference harnesses via `worker.python`).

## Post-mortem note (process honesty)
Two rounds of M2 debugging chased a ghost: the harness runs **debug** binaries
while I rebuilt only release — the stale debug binary kept the old
`detect_repo`. Rebuild what the test runs; the fix was invisible until then.

## Verified
Full battery at tag: M1 21/21 · M2 9/9 · M3 13/13 · E2E 8/8 · m4 9/9 ·
refusal 7/7 · writer-quirk 4/4 · G2 3/3 · stress 2/2 (rust) ·
dsh-plugin host 11/11 · capture 11/11 · no-dev-paths guard PASS.
Live on the reporting machine: `worker: asr-worker (rust) running, bus bound`,
`state: idle`, tray blue.

## Assets
Code-only release per D-022 (models unchanged, v0.2.8 — URL embedded in deb).

```bash
sudo apt install ./bivox_0.2.22_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```

<!-- bivox-install-matrix -->
## Install

| Component | Package |
| --- | --- |
| Engine (code) | `bivox_0.2.22_amd64.deb` (this release) |
| Models (unchanged, v0.2.8) | [https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb](https://github.com/DirectX/bivox/releases/download/v0.2.13/bivox-models-ru-en_0.2.8_all.deb) — already installed if you have any BiVox ≥ 0.2.6 |

```bash
sudo apt install ./bivox_0.2.22_amd64.deb
systemctl --user daemon-reload
systemctl --user restart bivox-core bivox-hotkey
```
