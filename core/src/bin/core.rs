//! bivox-core: translucent egui overlay + SNI tray + session FSM (D-009)
//! + worker bus client + worker supervisor.

use std::process::ExitCode;
use std::sync::mpsc::{channel, Receiver};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use eframe::egui::{
    self, Color32, FontData, FontDefinitions, FontFamily, Frame, Margin, RichText, Vec2,
    ViewportBuilder, ViewportCommand,
};
use serde_json::json;
use tray_icon::menu::{CheckMenuItem, Menu, MenuEvent, MenuItem, PredefinedMenuItem};
use tray_icon::{Icon, TrayIcon, TrayIconBuilder};

use bivox::{spawn_bus, spawn_ctrl, BusHandle, CtrlReq, InMsg, Supervisor, WMsg};

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Mode {
    Auto,
    Hold,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum St {
    WorkerDown,
    Idle,
    Listening,
    Speaking,
    Ended,
}

impl St {
    fn label(self) -> &'static str {
        match self {
            St::WorkerDown => "worker down",
            St::Idle => "idle",
            St::Listening => "listening",
            St::Speaking => "speaking",
            St::Ended => "ready",
        }
    }
    fn active(self) -> bool {
        matches!(self, St::Listening | St::Speaking)
    }
}

fn mode_of(m: &Option<String>) -> Mode {
    if m.as_deref() == Some("hold") {
        Mode::Hold
    } else {
        Mode::Auto
    }
}

struct Args {
    spawn: bool,
    python: String,
    repo: String,
    worker_extra: Vec<String>,
}

fn parse_args() -> Args {
    let mut a = Args {
        spawn: true,
        python: std::env::var("BIVOX_PYTHON")
            .unwrap_or_else(|_| "/home/denis/miniconda3/envs/bivox/bin/python".into()),
        repo: std::env::var("BIVOX_REPO")
            .unwrap_or_else(|_| "/home/denis/projects/ai/bivox".into()),
        worker_extra: vec![],
    };
    let mut it = std::env::args().skip(1);
    while let Some(arg) = it.next() {
        match arg.as_str() {
            "--no-spawn" => a.spawn = false,
            "--python" => a.python = it.next().expect("--python <path>"),
            "--repo" => a.repo = it.next().expect("--repo <path>"),
            "--worker-extra" => a.worker_extra = it.by_ref().collect(),
            other => eprintln!("[core] ignoring arg {other}"),
        }
    }
    a
}

/// 32x32 mic-ish icon; teal disc when active.
fn make_icon(active: bool) -> Icon {
    const S: usize = 32;
    let (br, bg, bb) = if active { (38u8, 196u8, 180u8) } else { (120u8, 125u8, 135u8) };
    let mut rgba = vec![0u8; S * S * 4];
    for y in 0..S {
        for x in 0..S {
            let dx = x as f32 - 15.5;
            let dy = y as f32 - 15.5;
            let i = (y * S + x) * 4;
            if dx * dx + dy * dy <= 15.0f32.powi(2) {
                let mic = (x >= 13 && x <= 18 && y >= 7 && y <= 16)
                    || (x >= 10 && x <= 21 && y >= 14 && y <= 17)
                    || (x >= 14 && x <= 17 && y >= 18 && y <= 21)
                    || (x >= 12 && x <= 19 && y == 22);
                if mic {
                    rgba[i..i + 4].copy_from_slice(&[245, 246, 247, 255]);
                } else {
                    rgba[i..i + 4].copy_from_slice(&[br, bg, bb, 235]);
                }
            }
        }
    }
    Icon::from_rgba(rgba, S as u32, S as u32).expect("icon")
}

struct App {
    st: St,
    prev_st: St,
    mode: Mode,
    text: String,
    committed: Option<(String, String)>,
    prob: f32,
    ev_rx: Receiver<InMsg>,
    bus: BusHandle,
    ops_rx: Receiver<CtrlReq>,
    snap: Arc<Mutex<serde_json::Value>>,
    _tray: TrayIcon,
    m_auto: MenuItem,
    m_hold: MenuItem,
    m_cancel: MenuItem,
    m_always: CheckMenuItem,
    m_quit: MenuItem,
    always: bool,
    ended_at: Option<Instant>,
    sup: Supervisor,
    args: Args,
    restart_pending: Option<Instant>,
    started_at: Option<Instant>,
}

impl App {
    fn note(&self, s: &str) {
        println!("[core] {s}");
    }

    fn send_session(&self, op: &str) {
        self.bus.send(json!({"t": "ctl.session", "op": op}));
    }

    fn start(&mut self, m: Mode) {
        self.mode = m;
        self.text.clear();
        self.committed = None;
        if self.bus.alive.load(std::sync::atomic::Ordering::Relaxed) {
            self.send_session("start");
            self.st = St::Listening;
            self.note(&format!("session start mode={m:?}"));
        } else {
            self.st = St::WorkerDown;
            self.note("cannot start: worker bus down");
        }
    }

    fn toggle(&mut self, m: Mode) {
        if self.st.active() {
            self.send_session("stop");
            self.note("session stop requested");
        } else {
            self.start(m);
        }
    }

    fn commit(&mut self, text: String, reason: String) {
        if text.trim().is_empty() {
            return;
        }
        let line = json!({
            "ts": std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_secs_f64())
                .unwrap_or(0.0),
            "text": &text,
            "reason": &reason,
        });
        use std::io::Write;
        if let Ok(mut f) = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(format!("{}/runs/commits.jsonl", self.args.repo))
        {
            let _ = writeln!(f, "{line}");
        }
        self.note(&format!("commit [{reason}]: {text}"));
        self.committed = Some((text, reason));
    }

    fn update_snap(&self) {
        use std::sync::atomic::Ordering::Relaxed;
        *self.snap.lock().unwrap() = json!({
            "state": self.st.label(),
            "mode": format!("{:?}", self.mode).to_lowercase(),
            "text": self.text,
            "committed": self.committed.as_ref().map(|c| c.0.clone()),
            "bus_alive": self.bus.alive.load(Relaxed),
            "worker_restarts": self.sup.restarts,
            "always_overlay": self.always,
        });
    }

    fn tray_refresh(&self) {
        let _ = self
            ._tray
            .set_tooltip(Some(format!("BiVox — {}", self.st.label())));
        let _ = self._tray.set_icon(Some(make_icon(self.st.active())));
    }
}

impl eframe::App for App {
    fn update(&mut self, ctx: &egui::Context, _fp: &mut eframe::Frame) {
        // ---- bus events
        while let Ok(ev) = self.ev_rx.try_recv() {
            match ev {
                InMsg::Connected(true) => {
                    if self.st == St::WorkerDown {
                        self.st = St::Idle;
                        self.note("worker bus connected");
                    }
                }
                InMsg::Connected(false) => {
                    if self.st.active() {
                        self.note("worker lost during session");
                    }
                    self.st = St::WorkerDown;
                    self.text.clear();
                }
                InMsg::W(WMsg::Partial { text, .. }) => {
                    self.text = text;
                    if self.st == St::Listening {
                        self.st = St::Speaking;
                    }
                }
                InMsg::W(WMsg::Final {
                    text,
                    reason,
                    cancelled,
                    ..
                }) => {
                    if cancelled.unwrap_or(false) {
                        self.note(&format!("session cancelled ({})", reason.unwrap_or_default()));
                        self.text.clear();
                        self.st = St::Idle;
                    } else {
                        self.commit(text, reason.unwrap_or_default());
                        self.st = St::Ended;
                        self.ended_at = Some(Instant::now());
                    }
                }
                InMsg::W(WMsg::Vad { prob, active, .. }) => {
                    self.prob = if active { 1.0 } else { (prob as f32 * 0.25).min(0.3) };
                }
                InMsg::W(WMsg::Status { state, source }) => {
                    self.note(&format!("worker status: {state:?} src={source:?}"));
                }
                InMsg::W(WMsg::Other) => {}
            }
        }

        // ---- ctl ops (bivox-ctl over core.sock)
        while let Ok(req) = self.ops_rx.try_recv() {
            match req.op.as_str() {
                "start" => self.start(mode_of(&req.mode)),
                "stop" => self.send_session("stop"),
                "cancel" => self.send_session("cancel"),
                "toggle" => self.toggle(mode_of(&req.mode)),
                "status" => {}
                "quit" => {
                    self.note("quit requested via ctl");
                    ctx.send_viewport_cmd(ViewportCommand::Close);
                }
                other => self.note(&format!("unknown ctl op: {other}")),
            }
        }

        // ---- tray menu
        while let Ok(me) = MenuEvent::receiver().try_recv() {
            if me.id() == self.m_auto.id() {
                self.toggle(Mode::Auto);
            } else if me.id() == self.m_hold.id() {
                self.toggle(Mode::Hold);
            } else if me.id() == self.m_cancel.id() {
                self.send_session("cancel");
            } else if me.id() == self.m_always.id() {
                self.always = !self.always;
                self.m_always.set_checked(self.always);
            } else if me.id() == self.m_quit.id() {
                ctx.send_viewport_cmd(ViewportCommand::Close);
            }
        }

        // ---- supervisor: worker death + restart budget
        if let Some(code) = self.sup.poll_death() {
            self.note(&format!("worker died (code={code:?})"));
            self.st = St::WorkerDown;
            self.text.clear();
            let graceful = code == Some(0);
            if graceful {
                // intentional worker exit (e.g. --exit-after in demo/test mode):
                // restart freely, budget applies to crashes only
                self.sup.restarts = 0;
                self.restart_pending = Some(Instant::now() + Duration::from_millis(500));
            } else {
                let recent = self
                    .started_at
                    .map(|t| t.elapsed() < Duration::from_secs(60));
                if recent == Some(true) {
                    self.sup.restarts += 1;
                }
                if self.sup.restarts < 3 {
                    self.restart_pending = Some(Instant::now() + Duration::from_secs(1));
                } else {
                    self.note("worker restart budget exhausted (3/min)");
                }
            }
        }
        if let Some(at) = self.restart_pending {
            if Instant::now() >= at {
                self.restart_pending = None;
                self.sup
                    .start(&self.args.python, &self.args.repo, &self.args.worker_extra);
                self.started_at = Some(Instant::now());
                self.note("worker restarted");
            }
        }

        // ---- ended -> idle
        if self.st == St::Ended
            && self
                .ended_at
                .map_or(false, |t| t.elapsed() > Duration::from_secs(3))
        {
            self.st = St::Idle;
            self.text.clear();
        }

        if self.st != self.prev_st {
            self.tray_refresh();
            self.prev_st = self.st;
        }
        self.update_snap();

        // ---- overlay
        let visible =
            self.always || matches!(self.st, St::Listening | St::Speaking | St::Ended | St::WorkerDown);
        ctx.send_viewport_cmd(ViewportCommand::Visible(visible));

        if visible {
            let (dot, state_str) = match self.st {
                St::WorkerDown => (Color32::from_rgb(230, 80, 80), "⛔ worker down"),
                St::Idle => (Color32::from_rgb(150, 150, 150), "⚪ idle"),
                St::Listening => (Color32::from_rgb(90, 200, 250), "● listening"),
                St::Speaking => (Color32::from_rgb(60, 220, 170), "🔴 speaking"),
                St::Ended => (Color32::from_rgb(120, 220, 120), "✓ committed"),
            };
            let mode_str = match self.mode {
                Mode::Auto => "auto",
                Mode::Hold => "hold",
            };
            egui::Area::new(egui::Id::new("overlay"))
                .default_pos([12.0, 12.0])
                .show(ctx, |ui| {
                    Frame::none()
                        .fill(Color32::from_black_alpha(185))
                        .corner_radius(16.0)
                        .inner_margin(Margin::symmetric(28i8, 18i8))
                        .show(ui, |ui| {
                    ui.set_width(780.0);
                    ui.horizontal(|ui| {
                        ui.label(
                            RichText::new(state_str)
                                .strong()
                                .size(30.0)
                                .color(dot),
                        );
                        ui.label(
                            RichText::new(format!(
                                " · ru ⇄ en auto · ctx 320 ms · {mode_str}"
                            ))
                            .weak()
                            .size(24.0),
                        );
                    });
                    let tail: String = if self.text.chars().count() > 110 {
                        let t: Vec<char> = self.text.chars().collect();
                        t[t.len() - 110..].iter().collect()
                    } else {
                        self.text.clone()
                    };
                    let disp = if tail.is_empty() && self.st == St::Listening {
                        "…".into()
                    } else {
                        tail
                    };
                    ui.label(RichText::new(disp).size(38.0));
                    // live level bar from VAD prob
                    let (rect, _) =
                        ui.allocate_exact_size(Vec2::new(780.0, 6.0), egui::Sense::hover());
                    let painter = ui.painter();
                    painter.rect_filled(rect, 2.0, Color32::from_gray(60));
                    let mut r2 = rect;
                    r2.max.x = rect.min.x + rect.width() * self.prob;
                    painter.rect_filled(r2, 2.0, dot);
                    if let Some((c, reason)) = &self.committed {
                        if self.st != St::Idle {
                            ui.label(
                                RichText::new(format!("✓ {reason}: {c}"))
                                    .size(24.0)
                                    .color(Color32::from_rgb(140, 230, 140)),
                            );
                        }
                    }
                    if self.st == St::WorkerDown {
                        ui.label(
                            RichText::new("check runs/worker.out")
                                .size(24.0)
                                .color(Color32::from_rgb(240, 130, 130)),
                        );
                    }
                    });
                });
        }

        ctx.request_repaint_after(Duration::from_millis(if visible { 50 } else { 250 }));
    }

    /// Fully transparent window background; only the rounded panel paints.
    fn clear_color(&self, _visuals: &egui::Visuals) -> [f32; 4] {
        [0.0, 0.0, 0.0, 0.0]
    }
}

fn main() -> ExitCode {
    let args = parse_args();
    let (ev_tx, ev_rx) = channel();
    let bus = spawn_bus(ev_tx);
    let (ops_tx, ops_rx) = channel();
    let snap = Arc::new(Mutex::new(json!({"state":"boot"})));
    let ctrl_path = spawn_ctrl(ops_tx, snap.clone());
    println!("[core] boot ctrl_socket={}", ctrl_path.display());

    let mut sup = Supervisor::new();
    if args.spawn {
        sup.start(&args.python, &args.repo, &args.worker_extra);
    }
    let started_at = if args.spawn { Some(Instant::now()) } else { None };

    // ---- tray
    let menu = Menu::new();
    let m_auto = MenuItem::new("▶/⏹  Session (auto mode)", true, None);
    let m_hold = MenuItem::new("▶/⏹  Session (hold mode)", true, None);
    let m_cancel = MenuItem::new("⏻  Cancel session", true, None);
    let m_always = CheckMenuItem::new("Overlay always visible", true, false, None);
    let m_quit = MenuItem::new("Quit BiVox", true, None);
    menu.append(&m_auto).unwrap();
    menu.append(&m_hold).unwrap();
    menu.append(&m_cancel).unwrap();
    menu.append(&PredefinedMenuItem::separator()).unwrap();
    menu.append(&m_always).unwrap();
    menu.append(&PredefinedMenuItem::separator()).unwrap();
    menu.append(&m_quit).unwrap();
    let tray = TrayIconBuilder::new()
        .with_menu(Box::new(menu))
        .with_tooltip("BiVox — idle")
        .with_icon(make_icon(false))
        .build()
        .expect("tray icon (SNI) — is the appindicator extension enabled?");

    let mut app = App {
        st: St::WorkerDown, // until first bus Connected event
        prev_st: St::Idle,
        mode: Mode::Auto,
        text: String::new(),
        committed: None,
        prob: 0.0,
        ev_rx,
        ops_rx,
        bus,
        snap,
        _tray: tray,
        m_auto,
        m_hold,
        m_cancel,
        m_always,
        m_quit,
        always: false,
        ended_at: None,
        sup,
        args,
        restart_pending: None,
        started_at,
    };

    // Cyrillic-capable font
    let fonts = |ctx: &egui::Context| {
        for path in [
            "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ] {
            if let Ok(bytes) = std::fs::read(path) {
                let mut f = FontDefinitions::default();
                f.font_data.insert(
                    "bivox".into(),
                    Arc::new(FontData::from_owned(bytes)),
                );
                f.families
                    .entry(FontFamily::Proportional)
                    .or_default()
                    .insert(0, "bivox".into());
                ctx.set_fonts(f);
                return;
            }
        }
        eprintln!("[core] WARN: no cyrillic font found, egui defaults in use");
    };

    let opts = eframe::NativeOptions {
        viewport: ViewportBuilder::default()
            .with_title("BiVox")
            .with_inner_size([840.0, 300.0])
            .with_position((240.0, 760.0))
            .with_decorations(false)
            .with_transparent(true)
            .with_always_on_top()
            .with_resizable(false)
            .with_visible(true),
        ..Default::default()
    };
    let res = eframe::run_native(
        "BiVox",
        opts,
        Box::new(move |cc| {
            fonts(&cc.egui_ctx);
            app.tray_refresh();
            Ok(Box::new(app))
        }),
    );
    match res {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("[core] eframe error: {e}");
            ExitCode::FAILURE
        }
    }
}
