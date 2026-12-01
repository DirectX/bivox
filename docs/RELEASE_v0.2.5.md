# BiVox v0.2.5 — root-shell install fix, honest doctor logs

Your doctor output on the fresh 0.2.4 install decoded the remaining mystery:

## 1. Nothing was running — postinst skipped the desktop session
Evidence: v0.2.3's message printed `usermod -aG input root` → your install ran
from a **root shell** with no `SUDO_USER`. My service-activation block was
guarded by `[ -n "$SUDO_USER" ]` → skipped entirely; the XDG autostart enabler
only fires at next login. **Fix:** postinst now resolves the desktop user as
`${SUDO_USER:-owner of the active /run/user/<uid>}` and activates
`bivox-core`/`bivox-hotkey` in that session regardless; on failure it prints
the exact one-line remedy.

## 2. Stale worker errors looked like the boot bug was back
`worker.out` still showed `NoSuchFile: /home/denis/projects/ai/bivox/models/...`
— those were **v0.2.2-era lines**: supervisors open logs in append mode with
no separator, so doctor's tail mixed past and present. Fixed three ways:
* every supervised spawn writes a timestamped `=== [<stamp>] spawn <cmd> ===`
  separator line;
* doctor tails only the **last run block** (stale-proof, with fallback for
  pre-0.2.5 logs);
* doctor gained a **journalctl section** (timestamped systemd truth: last 2
  lines per unit) — immune to any log-file staleness.

## 3. Actionable doctor
When core is unreachable, doctor now ends with the copy-paste remedy:
`systemctl --user enable --now bivox-core bivox-hotkey` (+ the root-shell
caveat). Injector auto-mode focus wait bumped 2→3 s (fresh sessions where the
editor registers late).

## Verified on your machine's data
* rust worker running (v0.2.4 boot fix effective), model pack discovered,
* `gnome-text-editor` present on the a11y bus (self-heal worked) — restart it
  once after install if it was opened earlier, then dictation lands,
* packaged worker reproduces G2 text parity exactly (28 partials + final).

## Assets
| Asset | Size |
| --- | ---: |
| `bivox_0.2.5_amd64.deb` | 7.9 MB |
| `bivox-models-ru-en_0.2.5_all.deb` | 499 MB |

Suites at tag: M1 21/21 · M2 9/9 · E2E 8/8 · packaged parity PASS.
