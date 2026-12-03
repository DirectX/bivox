# BiVox v0.2.11 — doctor prints the exact repair command

Follow-up to your v0.2.10 field report: the red tray behaved **exactly as
designed** now (`models_path: ""`, honest `no unpacked model packs — sudo apt
install bivox-models-ru-en`, no dev-path leak). The remaining pain was purely
operational: your box has the manifest but not the models dir, and *which*
models deb to fetch wasn't discoverable on the machine.

Also — my repair instruction in v0.2.10 notes was wrong twice: it told you to
`--reinstall` models **before** installing the new code, and on a clean box
`bivox-models-ru-en` cannot be installed before `bivox` at all (models
Depends on code). Corrected below and in the notes.

## What changed
- **`bivox-ctl doctor` is now self-healing advice**: when a pack is
  `NOT UNPACKED`, it prints the exact `wget` URL + `apt install --reinstall`
  command. The URL is baked into the code package at build time
  (`/usr/share/bivox/models.url`, maintained by the release pipeline per
  D-022 — every models-shipping release records its download URL in git).
- **Repair order, correctly**: one apt call with both debs — apt resolves the
  order itself (models Depends `bivox >= 0.2.6`, code never depends on models).
- M2 test launcher now passes dev python explicitly (`--python` from
  `config.toml`) — D-023 closed the binary's dev-path defaults, and the test
  had been relying on them (caught by the battery, fixed honestly).

## Repair your nuc box (code 0.2.10 already installed — models only)

```bash
wget https://github.com/DirectX/bivox/releases/download/v0.2.8/bivox-models-ru-en_0.2.7_all.deb
sudo apt install --reinstall ./bivox-models-ru-en_0.2.7_all.deb
systemctl --user restart bivox-core bivox-hotkey
bivox-ctl doctor   # expect: model pack … ON DISK ✓, worker running, bus bound
```

(v0.2.11's doctor will print these exact two commands itself once installed.)

## Assets
Code-only release per D-022 (models unchanged, v0.2.7 — URL now embedded in
the deb).

Suites at tag: M1 21/21 · M2 9/9 · M3 13/13 · E2E 8/8 · m4 9/9 · refusal 5/5 ·
stress 2/2 (rust) · G2 3/3 · no-dev-paths guard PASS.

<!-- bivox-install-matrix -->
## Install

| Component | Package |
| --- | --- |
| Engine (code) | `bivox_0.2.11_amd64.deb` (this release) |
| Models (unchanged, v0.2.7) | [https://github.com/DirectX/bivox/releases/download/v0.2.8/bivox-models-ru-en_0.2.7_all.deb](https://github.com/DirectX/bivox/releases/download/v0.2.8/bivox-models-ru-en_0.2.7_all.deb) — already installed if you have any BiVox ≥ 0.2.6 |

```bash
sudo apt install ./bivox_0.2.11_amd64.deb
```
