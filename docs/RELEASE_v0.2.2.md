# BiVox v0.2.2 — install diagnostics & a11y self-heal

Field-report follow-up (second machine, clean Ubuntu): sessions ran, VAD
committed, but **no text reached any editor** and the hotkey needed a manual
service restart.

## Root causes & fixes
1. **AT-SPI bridge off on a clean system.** GNOME decides at *app startup*
   whether to expose the a11y tree (`toolkit-accessibility` gsetting, false
   by default). Editors then register nowhere on the a11y bus → the injector
   finds no target. **Fix:** `bivox-core` now ensures the setting at boot
   (standard Orca approach) and logs the flip. **After upgrading: restart
   your editors once** (apps started before the flip stay invisible until
   relaunched; next login is fully clean).
2. **Services not activated in the current session.** The XDG autostart
   enabler only fires at next login. **Fix:** postinst now runs
   `systemctl --user enable --now bivox-core bivox-hotkey` inside the
   installing user's session (via `$SUDO_USER`), best-effort.
3. **Remote diagnosis without the machine in hand.** New:

   ```
   bivox-ctl doctor
   ```

   prints in one screen: `toolkit-accessibility`, apps visible on the a11y
   bus, which worker runs (rust/python), patcher liveness, installed model
   packs, live core status (now includes `patcher` + `a11y_bridge` fields),
   and log tails. Paste its output when reporting issues.
4. **Hotkey group.** Reminder printed at install (your suggestion): after
   `sudo usermod -aG input $USER` either re-login OR just
   `systemctl --user restart --now bivox-core bivox-hotkey` — the unit's
   `/usr/bin/sg input` wrapper re-reads /etc/group, so restart suffices.

## Note on the apt warning
`Download is performed unsandboxed as root … couldn't be accessed by user '_apt'`
is cosmetic: apt's sandbox user can't traverse your home directory, so it falls
back to root. Install still succeeds. To silence: copy the debs to `/tmp` first
(`cp bivox*.deb /tmp && sudo apt install /tmp/bivox*.deb`).

## Assets
| Asset | Size |
| --- | ---: |
| `bivox_0.2.2_amd64.deb` | 7.9 MB |
| `bivox-models-ru-en_0.2.2_all.deb` | 499 MB |

Suites at tag: M1 21/21 · M2 9/9 · E2E 8/8 · packaged G2 parity PASS.
