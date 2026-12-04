//! bivox-capture — universal dictation fallback (D-026).
//!
//! When the AT-SPI injector REFUSES to write (focused app has no editable
//! a11y tree — GNOME Terminal, Electron without a11y, …), core spawns this
//! small eframe window instead. It connects to the ASR bus as a second
//! client and streams the live text into a big field. Two buttons:
//!
//!   * **Close** — dismiss (text lost; session already committed to bus log)
//!   * **Copy to clipboard** — `wl-copy` the final text, then dismiss.
//!     GNOME restores focus to the previous window on close: ready Ctrl+V.
//!
//! Modality is irrelevant (the M2 lesson: client-side windows cannot be
//! modal nor reliably on-top on mutter) — this window is a plain toplevel
//! whose only promise is that it never lies about where the text goes.
//! Semi-transparent, ~25% of the screen, centered by the compositor
//! (placement on Wayland is mutter's decision, not ours).

use std::io::{BufRead, BufReader, Write};
use std::process::{Command, Stdio};
use std::sync::mpsc::{channel, Receiver};
use std::thread;

use serde_json::Value;

enum Ev {
    Partial(String),
    Final(String),
    BusGone,
}

fn bus_sock() -> std::path::PathBuf {
    bivox::runtime_dir("bus.sock")
}

fn bus_reader(tx: std::sync::mpsc::Sender<Ev>) {
    // core spawns us right at session start; the bus is already bound, but
    // retry briefly to survive the connect race after worker restarts
    for _ in 0..50 {
        if let Ok(stream) = std::os::unix::net::UnixStream::connect(bus_sock()) {
            let mut rd = BufReader::new(stream);
            let mut line = String::new();
            loop {
                line.clear();
                match rd.read_line(&mut line) {
                    Ok(0) | Err(_) => break, // worker restart / EOF
                    Ok(_) => {
                        if let Ok(v) = serde_json::from_str::<Value>(line.trim()) {
                            match v["t"].as_str() {
                                Some("asr.partial") => {
                                    if let Some(t) = v["text"].as_str() {
                                        if tx.send(Ev::Partial(t.to_string())).is_err()
                                        {
                                            return;
                                        }
                                    }
                                }
                                Some("asr.final") => {
                                    let t = v["text"].as_str().unwrap_or("").to_string();
                                    if tx.send(Ev::Final(t)).is_err() {
                                        return;
                                    }
                                }
                                _ => {}
                            }
                        }
                    }
                }
            }
            let _ = tx.send(Ev::BusGone);
            return;
        }
        thread::sleep(std::time::Duration::from_millis(100));
    }
    let _ = tx.send(Ev::BusGone);
}

struct Capture {
    rx: Receiver<Ev>,
    text: String,
    done: bool, // asr.final received; next partial starts a new session
    copied: bool,
    sized: bool,
    status: String, // transient footer note
}

impl Capture {
    fn new(rx: Receiver<Ev>) -> Self {
        Self { rx, text: String::new(), done: false, copied: false,
               sized: false, status: String::new() }
    }

    fn drain(&mut self) {
        while let Ok(ev) = self.rx.try_recv() {
            match ev {
                Ev::Partial(t) => {
                    if self.done {
                        // fresh session in the same window: start clean
                        self.text.clear();
                        self.done = false;
                        self.status.clear();
                    }
                    self.text = t;
                }
                Ev::Final(t) => {
                    if !t.is_empty() {
                        self.text = t;
                    }
                    self.done = true;
                }
                Ev::BusGone => {
                    if self.status.is_empty() {
                        self.status = "bus closed — text kept".into();
                    }
                }
            }
        }
    }

    fn copy_to_clipboard(&mut self) {
        let text = self.text.clone();
        if text.is_empty() {
            self.status = "nothing to copy".into();
            return;
        }
        // Wayland first, X11 fallback. wl-copy forks and retains ownership
        // after our exit (required for paste to work later).
        let res = Command::new("wl-copy")
            .stdin(Stdio::piped())
            .spawn()
            .and_then(|mut c| {
                c.stdin.as_mut().unwrap().write_all(text.as_bytes())?;
                c.wait()
            });
        self.copied = match res {
            Ok(s) if s.success() => true,
            _ => Command::new("xclip")
                .args(["-selection", "clipboard", "-quiet"])
                .stdin(Stdio::piped())
                .spawn()
                .and_then(|mut c| {
                    c.stdin.as_mut().unwrap().write_all(text.as_bytes())?;
                    c.wait()
                })
                .map(|s| s.success())
                .unwrap_or(false),
        };
        self.status = if self.copied {
            "copied — paste with Ctrl+V".into()
        } else {
            "CLIPBOARD FAILED — text is still here".into()
        };
    }
}

impl eframe::App for Capture {
    fn clear_color(&self, _visuals: &egui::Visuals) -> [f32; 4] {
        [0.0, 0.0, 0.0, 0.0] // transparent backdrop (0.31: trait method)
    }

    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        self.drain();

        // ~25% of the primary monitor (user spec 20-30%); mutter places it
        if !self.sized {
            self.sized = true;
            if let Some(m) = ctx.input(|i| i.viewport().monitor_size) {
                let w = (m.x * 0.30).max(420.0);
                let h = (m.y * 0.28).max(240.0);
                ctx.send_viewport_cmd(egui::ViewportCommand::InnerSize(
                    egui::vec2(w, h)));
            }
        }

        // keyboard: Esc = close; Ctrl+Shift+C / Ctrl+C = copy+close
        let mut want_copy = false;
        ctx.input(|i| {
            if i.key_pressed(egui::Key::Escape) {
                ctx.send_viewport_cmd(egui::ViewportCommand::Close);
            }
            if i.key_pressed(egui::Key::C)
                && (i.modifiers.ctrl || i.modifiers.command)
            {
                want_copy = true;
            }
        });
        if want_copy {
            self.copy_to_clipboard();
        }

        let panel_fill = egui::Color32::from_rgba_premultiplied(16, 18, 32, 235);
        egui::CentralPanel::default()
            .frame(
                egui::Frame::new()
                    .fill(panel_fill)
                    .corner_radius(18.0)
                    .inner_margin(18.0),
            )
            .show(ctx, |ui| {
                // header: state line
                let (dot, hint, col) = if self.done {
                    ("●", "dictation finished — copy & paste",
                     egui::Color32::from_rgb(60, 200, 120))
                } else if self.text.is_empty() {
                    ("○", "listening… speak now",
                     egui::Color32::from_rgb(76, 158, 250))
                } else {
                    ("◐", "live", egui::Color32::from_rgb(76, 158, 250))
                };
                ui.horizontal(|ui| {
                    ui.label(egui::RichText::new(dot).color(col).size(16.0));
                    ui.label(
                        egui::RichText::new(format!("BiVox capture — {hint}"))
                            .color(egui::Color32::from_rgb(150, 160, 190))
                            .size(13.0),
                    );
                });
                ui.add_space(6.0);

                // the big field: editable (fix a word before pasting).
                // extreme_bg_color is TextEdit's frame background — lift it
                // off the panel fill so the field reads as a distinct surface
                ui.visuals_mut().extreme_bg_color =
                    egui::Color32::from_rgb(38, 43, 68);
                let avail = ui.available_size();
                // reserve exactly the button row (34) + its gap (10): the row
                // then lands flush against the bottom padding
                ui.add_sized(
                    [avail.x, (avail.y - 44.0).max(60.0)],
                    egui::TextEdit::multiline(&mut self.text)
                        .font(egui::FontId::proportional(21.0))
                        .desired_width(f32::INFINITY)
                        .frame(true),
                );

                ui.add_space(10.0);
                ui.horizontal(|ui| {
                    let copy = ui.add(
                        egui::Button::new(
                            egui::RichText::new("Copy to clipboard").size(15.0))
                            .min_size(egui::vec2(180.0, 34.0)),
                    );
                    if copy.clicked() {
                        self.copy_to_clipboard();
                    }
                    if ui.add(
                        egui::Button::new(egui::RichText::new("Close").size(15.0))
                            .min_size(egui::vec2(90.0, 34.0)),
                    ).clicked() {
                        ctx.send_viewport_cmd(egui::ViewportCommand::Close);
                    }
                    if !self.status.is_empty() {
                        ui.label(
                            egui::RichText::new(&self.status)
                                .size(12.5)
                                .color(if self.copied
                                    || self.status.starts_with("nothing")
                                    || self.status.starts_with("bus")
                                {
                                    egui::Color32::from_rgb(60, 200, 120)
                                } else {
                                    egui::Color32::from_rgb(244, 198, 62)
                                }),
                        );
                    }
                });
            });

        // auto-close after a successful copy: focus returns to the app
        if self.copied {
            ctx.send_viewport_cmd(egui::ViewportCommand::Close);
        }

        // repaint while live; idle cheap once final
        if self.done {
            ctx.request_repaint_after(std::time::Duration::from_millis(400));
        } else {
            ctx.request_repaint_after(std::time::Duration::from_millis(120));
        }
    }
}

fn selftest() -> i32 {
    // connect to the bus, stream until asr.final (or 15s), report what the
    // capture view WOULD show. Verifies the reader/parse path headlessly.
    let (tx, rx) = channel::<Ev>();
    thread::spawn(move || bus_reader(tx));
    let mut last = String::new();
    let mut finals = 0;
    let t0 = std::time::Instant::now();
    loop {
        match rx.recv_timeout(std::time::Duration::from_millis(300)) {
            Ok(Ev::Partial(t)) => last = t,
            Ok(Ev::Final(t)) => {
                if !t.is_empty() { last = t; }
                finals += 1;
                break;
            }
            Ok(Ev::BusGone) => break,
            Err(_) if t0.elapsed().as_secs() > 15 => break,
            Err(_) => {}
        }
    }
    println!("SELFTEST partials→final={} text={:?}", finals, last);
    if finals >= 1 && !last.is_empty() { 0 } else { 1 }
}

fn main() -> eframe::Result<()> {
    if std::env::args().any(|a| a == "--selftest") {
        std::process::exit(selftest());
    }
    let (tx, rx) = channel::<Ev>();
    thread::spawn(move || bus_reader(tx));

    let opts = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_app_id("bivox-capture")
            .with_title("BiVox — capture")
            .with_transparent(true)
            .with_decorations(false)
            .with_always_on_top()
            .with_resizable(true)
            .with_inner_size([560.0, 320.0]), // resized to 25% of monitor
                                            // on the first frame
        ..Default::default()
    };
    eframe::run_native(
        "BiVox — capture",
        opts,
        Box::new(|cc| {
            // Cyrillic-capable font (egui default lacks full Cyrillic)
            let mut fonts = egui::FontDefinitions::default();
            for path in [
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            ] {
                if let Ok(bytes) = std::fs::read(path) {
                    fonts.font_data.insert(
                        "ui".into(),
                        std::sync::Arc::new(egui::FontData::from_owned(bytes)),
                    );
                    fonts
                        .families
                        .entry(egui::FontFamily::Proportional)
                        .or_default()
                        .insert(0, "ui".into());
                    break;
                }
            }
            cc.egui_ctx.set_fonts(fonts);
            Ok(Box::new(Capture::new(rx)))
        }),
    )
}
