# BiVox v0.2.1 — installation & tray polish (field-report driven)

Fixes from the first real install (thanks!):

## 1. Missing text input — root cause: injector was never packaged
`atspi_inject.py` shipped only in the git repo, so the auto-patcher silently
failed on installed systems. **Now:** `/usr/share/bivox/atspi_inject.py` is in
the deb; config points to it via `core.patcher_script`.

## 2. Dependencies
`wl-clipboard` / `python3-pyatspi` / `python3-gi` were declared in `Depends`,
but `dpkg -i` does not resolve them. **Now:** postinst detects missing ones and
best-effort `apt-get install`s them (loud failure message if offline). Prefer
`sudo apt install ./bivox_*.deb` — apt resolves Depends natively.

## 3. No manual systemctl after install
New `/etc/xdg/autostart/bivox-setup.desktop` self-enables the user services on
first login after install. `sudo usermod -aG input $USER` still needs one
re-login for *direct* evdev access, but the hotkey unit wraps `/usr/bin/sg`
which reads /etc/group fresh — enabling without re-login works.

## 4. Tray palette redesign (D-019)
- **blue** = standby, model loaded (was gray idle / blue armed — unified)
- **green** = listening + transcribing (no more pre-hold split confusion)
- **yellow** = release-OK (kept, auto mode)
- **red** = error: worker down OR **models missing** — tooltip now says
  “⛔ models missing: sudo apt install bivox-models-ru-en”

## 5. Model submenu (D-020) + pack rename
`bivox-models` → **`bivox-models-ru-en`** (Provides: bivox-models). Each model
pack drops a manifest `/usr/share/bivox/models.d/<slug>.toml` (slug/name/dir/
languages). Core scans the directory — **no dpkg queries** — and the tray
“🧠 Model” submenu lists every installed pack with ✓ on the active one;
clicking switches the active model (persisted in `~/.local/state/bivox/
active_model`) and restarts the worker. Future monolingual / other-pair packs
plug in with zero core changes.

## 6. Input submenu
“🎤 Input device” lists PipeWire sources (pactl, ✓ = default, capped at 10);
click sets it as default source and restarts the worker.

## Packages
| Asset | Size |
| --- | ---: |
| `bivox_0.2.1_amd64.deb` | 7.9 MB |
| `bivox-models-ru-en_0.2.1_all.deb` | 499 MB |

Portable tarball **removed** (D-021): BiVox is a system utility, not an
episodic app — deb + apt are the only supported install path.

Suites at tag: M1 21/21 · M2 9/9 (latent wire-label flake in test G fixed) ·
M3 14/14 · hotkey 9/9 · E2E 8/8 · stress green · G2 packaged parity PASS.
