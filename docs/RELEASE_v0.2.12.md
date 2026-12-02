# BiVox v0.2.12 — doctor repairs itself: disk check, download integrity, dpkg-first repair

Your nuc box hit the one state the software cannot fix alone: dpkg believes
`bivox-models-ru-en` is installed (the manifest survived) but the ~920 MB of
graphs were never unpacked — the classic signature of a **truncated 499 MB
download** or a **disk that filled mid-extract**. My earlier repair advice was
wrong twice more: `apt install --reinstall` can answer "already newest
version" while files are missing, and `dpkg-deb --info` validates only the
control metadata, not the data archive.

## What changed
`bivox-ctl doctor` at `NOT UNPACKED` now prints a repair sequence that
actually works for this exact state:

```
disk free at /usr/share: … (need ~1 GB)          <- diagnoses the usual cause
wget -c https://github.com/DirectX/bivox/releases/download/v0.2.8/bivox-models-ru-en_0.2.7_all.deb
dpkg-deb -c ./bivox-models-ru-en_0.2.7_all.deb >/dev/null || echo CORRUPT-DOWNLOAD
sudo dpkg -i ./bivox-models-ru-en_0.2.7_all.deb   <- dpkg ALWAYS re-extracts files
sudo apt install -f -y
systemctl --user restart bivox-core bivox-hotkey
```

- `wget -c` resumable (weak links on mini-PCs);
- `dpkg-deb -c` reads the **data archive** — a truncated download fails here,
  before wasting your time on install;
- `dpkg -i` bypasses the apt solver that was lying "already installed";
- services restarted at the end — the slow-retry (v0.2.9) would heal within
  30 s anyway, but this makes it instant.
- postinst gained a disk preflight warning (< 2 GB free on /usr/share) at the
  models-missing check.

## Verified locally
Deb integrity: extracted tree = 17 files, 948 MB stream_step intact; worker
loads from the extracted layout in 2.6 s and reproduces G2 parity. Doctor
simulation (manifest + missing dir) prints exactly the block above.

## Run this on the nuc box

```bash
sudo apt install ./bivox_0.2.12_amd64.deb
bivox-ctl doctor        # prints the exact repair commands
# then execute them (copy-paste the block it shows)
```

## Assets
Code-only release per D-022 (models unchanged, v0.2.7 — URL embedded in deb).

Suites at tag: M1 21/21 · M2 9/9 · M3 13/13 · E2E 8/8 · m4 9/9 · refusal 5/5 ·
stress 2/2 (rust) · G2 3/3 · no-dev-paths guard PASS.

<!-- bivox-install-matrix -->
## Install

| Component | Package |
| --- | --- |
| Engine (code) | `bivox_0.2.12_amd64.deb` (this release) |
| Models (unchanged, v0.2.7) | [https://github.com/DirectX/bivox/releases/download/v0.2.8/bivox-models-ru-en_0.2.7_all.deb](https://github.com/DirectX/bivox/releases/download/v0.2.8/bivox-models-ru-en_0.2.7_all.deb) — already installed if you have any BiVox ≥ 0.2.6 |

```bash
sudo apt install ./bivox_0.2.12_amd64.deb
```
