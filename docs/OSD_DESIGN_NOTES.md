# OSD design notes (stashed implementation, M5 remake)

Status: **all OSD windows removed from core (D-012, 2026-11-29).** Current UI =
SNI tray icon color FSM (D-011) + console (`bivox-ctl watch`) + injection into
the target app. This file keeps everything learned so the future bubble can be
built right the first time.

## Why client-side OSD fails on GNOME/Wayland (measured, not folklore)

1. **Position**: the Wayland protocol gives top-level placement to the
   compositor; mutter ignores `OuterPosition`/`with_position` for regular
   clients (observed: window lands center-center regardless).
2. **Stacking**: no always-on-top for normal clients; `set_window_type(DOCK)`
   via winit is unsupported on mutter; observed: any focused window covers it.
3. **`wlr-layer-shell`** is the standard solution — absent from GNOME (their
   stance: shell components are extensions' job).
4. XWayland escape hatch: mutter *does* honor `_NET_WM_STATE_ABOVE` + geometry
   for X11 windows, and eframe can be forced there (`WINIT_UNIX_BACKEND=x11`).
   **Untested by us** (abandoned before verification per user's "don't
   complicate"); known caveats: transparency flakiness on XWayland, wrong DPI,
   the window is still focusable and may steal focus without
   `MousePassthrough`.

## The only durable topmost-bubble paths (M5 candidates)

| Path | How | Cost |
| --- | --- | --- |
| **GNOME Shell extension** (recommended) | JS `St.Bin` in the chrome panel layer; core publishes state over D-Bus (`org.bivox.HUD`); extension draws the bubble at bottom-right, pulse via CSS animations | JS + extension packaging; rock-solid stacking, exact pointer/monitor placement |
| ext positional trick | extension only reserves a corner region + D-Bus; a separate small Wayland client renders into it | complex, same review burden |
| XWayland override-redirect | raw X11 `CreateWindow(override_redirect=True)` + XRender/cairo; bypasses WM entirely | hacky; mutter may still stack it below focus; alpha quirks |
| `gtk4-layer-shell` + non-GNOME | n/a on GNOME 50 | rejected |

## Bubble spec (user-approved direction, 2026-11-29)

- **No text in the bubble.** "Test to console and/or editor is ok, not in the
  bubble." Live text: `bivox-ctl watch`, and the target app via injector.
- Small **round Siri-like mic bubble, bottom-right** (~96–112 px),
  semi-transparent disc + **pulsing mic glyph** while recording; expanding halo
  ring during active session; thin **VAD level arc** on the rim; color = tray
  FSM palette (below). Optional: gentle scale "breathing" while speaking.
- Click-through (informational only); all control via tray/hotkey.
- Idle → hidden (or faint, config `hud=off|active|always`).

## D-011 tray color FSM (implemented, headless core)

| State | Color | Meaning |
| --- | --- | --- |
| idle | gray (118,123,133) | ready |
| armed (listening, no speech yet) | blue (76,158,250) | key held / session started |
| transcribing | red (233,68,68) | speech active |
| **release-OK** | **yellow (244,198,62)** | auto mode, speech ≥ `release_delay_ms` (default 1500, env `BIVOX_RELEASE_DELAY_MS`): key may be released, recording continues to VAD endpoint — Telegram voice-message semantics |
| committed | green (86,208,108) | final delivered (3 s) |
| worker down | dark red (195,55,55) | supervisor will respawn (budget 3/min; graceful exit = free) |

Tooltip mirrors state; `release_ok` also exposed in `bivox-ctl status` JSON.

## Stashed egui implementation — reusable pieces

The removed code lived in git history (commit `ec59b72`, file
`core/src/bin/core.rs`). Hard-won API facts for the next attempt:

- **Window**: `eframe 0.31` (`0.29` lacks transparency):
  `ViewportBuilder::default().with_decorations(false).with_transparent(true)
   .with_always_on_top().with_resizable(false)`; trait method
  `App::clear_color -> [0,0,0,0]` for a fully transparent backdrop (there is
  *no* `NativeOptions.clear_color` field in 0.31).
- **Click-through**: `ctx.send_viewport_cmd(ViewportCommand::MousePassthrough(true))`
  — works via winit `set_cursor_hittest` (both backends).
- **Dynamic resize/pos**: `ViewportCommand::InnerSize(Vec2)` /
  `OuterPosition(Pos2)` — position ignored on GNOME/Wayland (see above).
- **Monitor size**: `ctx.input(|i| i.viewport().monitor_size)` (NOT on
  `InputState`).
- **Custom painting**: `ctx.layer_painter(LayerId::new(Order::Foreground, id))`
  for window-sized canvases; `Frame::none()` deprecated → `Frame::new()`;
  `Margin::symmetric` takes `i8` in 0.31; `corner_radius(f32)`; egui 0.31 has
  **no `Painter::arc_c`** — arcs need `epaint::Arc`-equivalent (verify in 0.3x
  shapes module) or manual polyline approximation (planned for the level arc).
- **Cyrillic**: load `/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf` into
  `FontDefinitions` under `FontFamily::Proportional`.
- **Tray**: `tray-icon` with `default-features=false, features=["ksni"]` —
  pure-Rust SNI, no GTK system deps, works on Ubuntu appindicator host.
- Repaint discipline: `request_repaint_after(40ms)` while animating, 400 ms
  idle; a pulsing dot needs ~25 fps.

## Notifications — deliberately dropped (D-012)

GNOME's notification banners (`org.freedesktop.Notifications` → gnome-shell):
heavy UI, focus-stealing pop-down, rate-limited, and per-commit banners would
become noise at dictation pace (~1 commit/5–10 s). If ever wanted: single
*silent* hint (`desktop-entry` + low urgency) on `reason=endpoint`, config-gated.
Tray color already conveys the same without congestion.

## M5 remake checklist (bubble)

1. `bivox-hud` GNOME extension: corner `St.Bin`, mic icon (symbolic), CSS
   pulse/halo; D-Bus `org.bivox.Hud { StateChanged(s color, b active, d prob) }`.
2. Core: publish state changes to D-Bus (add `zbus` — already a tray dep).
3. Keep console/injection as the text channel (no text in bubble).
4. Test matrix: multi-monitor, fractional scaling, lock screen, focus steal.
