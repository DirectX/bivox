# BiVox M6.2 results — deb packaging (2026-12-01 09:42:27)

## Delivered (scripts/build_deb.sh)
| Artifact | Size | Contents |
| --- | ---: | --- |
| `dist/bivox_0.2.0_amd64.deb` | 7.9 MB | 4 binaries (`bivox-core/ctl/hotkey/asr-worker`), `/usr/share/bivox/config.toml` (rust backend + models_dir), systemd user units, udev rules, modules-load.d, postinst/prerm, MIT copyright |
| `dist/bivox-models_0.2.0_all.deb` | 499 MB | streaming ONNX graphs the Rust worker needs (step/frontend/decoders/joints/tokenizers/yaml — **full-context 910 MB 'whole' graphs excluded**), vad.onnx+yaml, golden tables (mel/window/tokenizers) |
| `dist/bivox-0.2.0-portable.tar.zst` | 598 MB | both trees, no-root portable run |
| `dist/SHA256SUMS` | — | all three |

Split packages per D-015; amd64-only D-017; CPU-only ORT D-016; MIT re-distribution
(GigaAM weights, LICENSE vendored).

## Verification (no-VM, strongest available here)
1. `dpkg-deb -x` both packages into a temp root; **packaged `bivox-asr-worker`
   run from extracted layout → G2 text parity PASS** (ru_short, exact vs ref).
2. Packaged `bivox-core` + config `worker_backend=rust` + extracted models:
   supervisor spawns rust worker (log confirms `worker spawned (rust: …)`),
   graceful-exit restart loop healthy.
3. `ldd` packaged worker: only libc/libstdc++/libm/libgcc — **ORT statically
   linked, no runtime libonnxruntime dep** (deps: pipewire, wl-clipboard,
   python3 + python3-gi + python3-pyatspi (injector only), libasound2).
4. systemd units resolve to `/usr/bin/*` + `/usr/share/bivox/config.toml`.
5. postinst: daemon-reload + modprobe uinput + udev reload; **never modifies
   user groups** (prints the `usermod` hint instead, per plan).

## Bugs found & fixed during packaging
- **Socket collision**: `BIVOX_SOCK` env overrode bus path but `core.sock`
  stayed on the shared XDG path → smoke instances hijacked the live daemon's
  control socket (worker-down on prod). Fix: `BIVOX_RUNTIME` env overrides the
  whole runtime dir (lib.rs `runtime_dir`). Production restored & verified
  (bus_alive, python worker running).
- dev `config.toml` accidentally flipped to `worker_backend=rust` with empty
  `models_dir` → worker looked in `/usr/share/bivox/models` (absent on dev) →
  died. Reverted to python; packaged config keeps rust+models_dir.
- SHA256SUMS glob missed `bivox-models` (different name) → fixed.
- Runs dir hardcoded to `<repo>/runs` breaks under `/usr` (read-only) →
  `Daemon::runs_dir()` redirects to `$XDG_RUNTIME_DIR/bivox` when repo starts
  with `/usr`.

## Honest gap vs exit criteria
Exit criterion #1 wants a **fresh-VM apt install → Right-Alt dictation**.
Extract-and-run covers everything except the actual `apt install`/postinst
execution and graphical-session autostart (needs a throwaway VM or a
re-login on this box for the `input` group). Recommend: one manual
`sudo apt install ./dist/bivox_*.deb` + re-login test by you, or script a
multipass/qemu VM if you want it fully automated (out of current scope).

## Tag
`v0.2.0` — all-Rust runtime + packages. Suites at tag: M1 21/21 · M2 9/9 ·
M3 14/14 · hotkey 9/9 · E2E 8/8 · stress 4/4(py)/3/3(rust) · G2 3/3.


## v0.2.1 addendum (field report, 2026-12-01)
- Injector missing from deb → text input dead on installs — FIXED (ships now).
- postinst auto-installs missing deps (dpkg -i path) — FIXED.
- XDG autostart self-enabler replaces manual systemctl — ADDED.
- Tray palette D-019 (blue standby / green active / yellow release-OK /
  red error incl. models-missing tooltip) + D-020 manifest-driven Model
  submenu (packs self-describe via /usr/share/bivox/models.d/*.toml) +
  🎤 Input device submenu — ADDED.
- D-021: portable tarball dropped (system utility, deb-only install path).
- Models package renamed bivox-models-ru-en (Provides: bivox-models).
