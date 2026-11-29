//! bivox-core (M2.5): headless daemon — SNI tray with color states + session
//! FSM (D-009/D-011) + worker supervisor + bus/ctl. NO OSD window: egui HUD is
//! stashed in docs/OSD_DESIGN_NOTES.md (Wayland forbids topmost/positioned
//! client windows on GNOME; the real bubble comes via shell extension in M5).

use std::process::ExitCode;
use std::sync::mpsc::{channel, Receiver, RecvTimeoutError};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde_json::json;
use tray_icon::menu::{Menu, MenuEvent, MenuItem, PredefinedMenuItem};
use tray_icon::{Icon, TrayIcon, TrayIconBuilder};

use bivox::{runtime_dir, spawn_bus, spawn_ctrl, BusHandle, CtrlReq, InMsg, Supervisor, WMsg};

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Mode {
    Auto,
    Hold,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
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
            St::Speaking => "transcribing",
            St::Ended => "committed",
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
    release_delay_ms: u64,
}

fn parse_args() -> Args {
    let mut a = Args {
        spawn: true,
        python: std::env::var("BIVOX_PYTHON")
            .unwrap_or_else(|_| "/home/denis/miniconda3/envs/bivox/bin/python".into()),
        repo: std::env::var("BIVOX_REPO")
            .unwrap_or_else(|_| "/home/denis/projects/ai/bivox".into()),
        worker_extra: vec![],
        release_delay_ms: std::env::var("BIVOX_RELEASE_DELAY_MS")
            .ok()
            .and_then(|v| v.parse().ok())
            .unwrap_or(1500),
    };
    let mut it = std::env::args().skip(1);
    while let Some(arg) = it.next() {
        match arg.as_str() {
            "--no-spawn" => a.spawn = false,
            "--python" => a.python = it.next().expect("--python <path>"),
            "--repo" => a.repo = it.next().expect("--repo <path>"),
            "--release-delay-ms" => {
                a.release_delay_ms = it.next().expect("ms").parse().unwrap_or(1500)
            }
            "--worker-extra" => a.worker_extra = it.by_ref().collect(),
            other => eprintln!("[core] ignoring arg {other}"),
        }
    }
    a
}

// ---------------------------------------------------------------- tray icon

/// 32x32 mic glyph on a colored disc.
fn make_icon(color: (u8, u8, u8)) -> Icon {
    const S: usize = 32;
    let (br, bg, bb) = color;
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
                    rgba[i..i + 4].copy_from_slice(&[250, 250, 251, 255]);
                } else {
                    rgba[i..i + 4].copy_from_slice(&[br, bg, bb, 245]);
                }
            }
        }
    }
    Icon::from_rgba(rgba, S as u32, S as u32).expect("icon")
}

/// D-011 color FSM:
/// gray idle · blue armed · red transcribing · yellow release-OK (auto mode,
/// after `release_delay_ms` of speech — key may be released, like Telegram
/// voice-lock) · green committed · dark-red worker down.
fn icon_color(st: St, release_ok: bool) -> (u8, u8, u8) {
    match st {
        St::WorkerDown => (195, 55, 55),
        St::Idle => (118, 123, 133),
        St::Listening => (76, 158, 250),
        St::Speaking if release_ok => (244, 198, 62),
        St::Speaking => (233, 68, 68),
        St::Ended => (86, 208, 108),
    }
}

// ------------------------------------------------------------------ daemon

struct Daemon {
    st: St,
    mode: Mode,
    text: String,
    committed: Option<(String, String)>,
    prob: f32,
    speech_at: Option<Instant>,
    release_ok: bool,
    ended_at: Option<Instant>,
    restart_pending: Option<Instant>,
    started_at: Option<Instant>,
    ev_rx: Receiver<InMsg>,
    ops_rx: Receiver<CtrlReq>,
    bus: BusHandle,
    snap: Arc<Mutex<serde_json::Value>>,
    sup: Supervisor,
    args: Args,
    tray: TrayIcon,
    m_auto: MenuItem,
    m_hold: MenuItem,
    m_cancel: MenuItem,
    m_quit: MenuItem,
    icon_key: ((u8, u8, u8), String),
}

impl Daemon {
    fn note(&self, s: &str) {
        println!("[core] {s}", );
    }

    fn send_session(&self, op: &str) {
        self.bus.send(json!({"t": "ctl.session", "op": op}));
    }

    fn start(&mut self, m: Mode) {
        self.mode = m;
        self.text.clear();
        self.committed = None;
        self.speech_at = None;
        self.release_ok = false;
        if self.bus.alive.load(std::sync::atomic::Ordering::Relaxed) {
            self.send_session("start");
            self.st = St::Listening;
            self.note(&format!("session start mode={m:?}"));
        } else {
            self.st = St::WorkerDown;
            self.note("cannot start: worker bus down");
        }
        self.refresh_tray();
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

    fn refresh_tray(&mut self) {
        let color = icon_color(self.st, self.release_ok);
        let tip = match (self.st, self.release_ok) {
            (St::Speaking, true) => "BiVox — recording · you can release now".into(),
            (s, _) => format!("BiVox — {}", s.label()),
        };
        if (color, tip.clone()) != self.icon_key {
            let _ = self.tray.set_icon(Some(make_icon(color)));
            let _ = self.tray.set_tooltip(Some(&tip));
            self.icon_key = (color, tip);
        }
    }

    fn status(&self) {
        use std::sync::atomic::Ordering::Relaxed;
        *self.snap.lock().unwrap() = json!({
            "state": self.st.label(),
            "mode": format!("{:?}", self.mode).to_lowercase(),
            "text": self.text,
            "committed": self.committed.as_ref().map(|c| c.0.clone()),
            "release_ok": self.release_ok,
            "bus_alive": self.bus.alive.load(Relaxed),
            "worker_restarts": self.sup.restarts,
        });
    }

    fn on_ev(&mut self, ev: InMsg) {
        match ev {
            InMsg::Connected(true) => {
                if self.st == St::WorkerDown {
                    self.st = St::Idle;
                    self.note("worker bus connected");
                    self.refresh_tray();
                }
            }
            InMsg::Connected(false) => {
                if self.st.active() {
                    self.note("worker lost during session");
                }
                self.st = St::WorkerDown;
                self.text.clear();
                self.refresh_tray();
            }
            InMsg::W(WMsg::Partial { text, .. }) => {
                if self.st == St::Listening {
                    self.st = St::Speaking;
                }
                if self.speech_at.is_none() {
                    self.speech_at = Some(Instant::now());
                }
                self.text = text;
            }
            InMsg::W(WMsg::Final { text, reason, cancelled, .. }) => {
                if cancelled.unwrap_or(false) {
                    self.note(&format!("session cancelled ({})", reason.unwrap_or_default()));
                    self.text.clear();
                    self.st = St::Idle;
                } else {
                    self.commit(text, reason.unwrap_or_default());
                    self.st = St::Ended;
                    self.ended_at = Some(Instant::now());
                }
                self.speech_at = None;
                self.release_ok = false;
                self.refresh_tray();
            }
            InMsg::W(WMsg::Vad { prob, active, .. }) => {
                self.prob = if active { 1.0 } else { (prob as f32 * 0.25).min(0.3) };
                if active && self.st == St::Listening {
                    self.st = St::Speaking;
                    if self.speech_at.is_none() {
                        self.speech_at = Some(Instant::now());
                    }
                }
            }
            InMsg::W(WMsg::Status { state, source }) => {
                self.note(&format!("worker status: {state:?} src={source:?}"));
            }
            InMsg::W(WMsg::Other) => {}
        }
    }

    /// returns true on quit
    fn on_ctl(&mut self, req: CtrlReq) -> bool {
        match req.op.as_str() {
            "start" => self.start(mode_of(&req.mode)),
            "stop" => self.send_session("stop"),
            "cancel" => self.send_session("cancel"),
            "toggle" => self.toggle(mode_of(&req.mode)),
            // Right-Alt hotkey daemon (bivox-hotkey, D-010) — mode semantics D-009
            "hotkey_down" => match self.st {
                St::Listening | St::Speaking => {
                    if self.mode == Mode::Auto {
                        self.send_session("stop"); // re-press = commit now
                        self.note("hotkey: commit now (auto re-press)");
                    }
                }
                _ => {
                    let m = std::env::var("BIVOX_PTT_MODE")
                        .map(|v| mode_of(&Some(v)))
                        .unwrap_or(Mode::Auto);
                    self.start(m);
                }
            },
            "hotkey_up" => {
                match self.st {
                    St::Listening => {
                        // released before any speech: hold-mode stop OR
                        // auto-mode misfire -> silent cancel via stop
                        self.send_session("stop");
                        self.note("hotkey up: stop/cancel (no speech yet)");
                    }
                    St::Speaking if self.mode == Mode::Hold => {
                        self.send_session("stop");
                        self.note("hotkey up: hold-mode flush");
                    }
                    St::Speaking => {} // auto: release-OK, endpoint rules
                    _ => {}
                }
            }
            "status" => {}
            "quit" => {
                self.note("quit requested via ctl");
                return true;
            }
            other => self.note(&format!("unknown ctl op: {other}")),
        }
        false
    }

    /// returns true on quit
    fn on_menu(&mut self) -> bool {
        while let Ok(me) = MenuEvent::receiver().try_recv() {
            if me.id() == self.m_auto.id() {
                self.toggle(Mode::Auto);
            } else if me.id() == self.m_hold.id() {
                self.toggle(Mode::Hold);
            } else if me.id() == self.m_cancel.id() {
                self.send_session("cancel");
            } else if me.id() == self.m_quit.id() {
                self.note("quit via tray");
                return true;
            }
        }
        false
    }

    fn tick(&mut self) {
        // release-OK transition (D-011 yellow)
        if self.st == St::Speaking
            && self.mode == Mode::Auto
            && !self.release_ok
            && self
                .speech_at
                .map_or(false, |t| t.elapsed() >= Duration::from_millis(self.args.release_delay_ms))
        {
            self.release_ok = true;
            self.note("release-OK: key may be released, recording continues");
        }
        // ended -> idle
        if self.st == St::Ended
            && self.ended_at.map_or(false, |t| t.elapsed() > Duration::from_secs(3))
        {
            self.st = St::Idle;
            self.text.clear();
        }
        // supervisor
        if let Some(code) = self.sup.poll_death() {
            self.note(&format!("worker died (code={code:?})"));
            self.st = St::WorkerDown;
            self.text.clear();
            let graceful = code == Some(0);
            if graceful {
                self.sup.restarts = 0;
                self.restart_pending = Some(Instant::now() + Duration::from_millis(500));
            } else {
                let recent = self.started_at.map(|t| t.elapsed() < Duration::from_secs(60));
                if recent == Some(true) {
                    self.sup.restarts += 1;
                }
                if self.sup.restarts < 3 {
                    self.restart_pending = Some(Instant::now() + Duration::from_secs(1));
                } else {
                    self.note("worker restart budget exhausted (3/min)");
                }
            }
            self.refresh_tray();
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
        self.refresh_tray();
    }

    fn shutdown(&mut self) {
        if let Some(ch) = self.sup.child.as_mut() {
            let _ = ch.kill();
        }
        let _ = std::fs::remove_file(runtime_dir("core.sock"));
    }
}

fn main() -> ExitCode {
    let args = parse_args();
    let (ev_tx, ev_rx) = channel();
    let bus = spawn_bus(ev_tx);
    let (ops_tx, ops_rx) = channel();
    let snap = Arc::new(Mutex::new(json!({"state": "boot"})));
    let ctrl_path = spawn_ctrl(ops_tx, snap.clone());
    println!("[core] boot (headless) ctrl_socket={}", ctrl_path.display());

    let mut sup = Supervisor::new();
    let started_at = if args.spawn {
        sup.start(&args.python, &args.repo, &args.worker_extra);
        Some(Instant::now())
    } else {
        None
    };

    let menu = Menu::new();
    let m_auto = MenuItem::new("▶/⏹  Session (auto mode)", true, None);
    let m_hold = MenuItem::new("▶/⏹  Session (hold mode)", true, None);
    let m_cancel = MenuItem::new("⏻  Cancel session", true, None);
    let m_quit = MenuItem::new("Quit BiVox", true, None);
    menu.append(&m_auto).unwrap();
    menu.append(&m_hold).unwrap();
    menu.append(&m_cancel).unwrap();
    menu.append(&PredefinedMenuItem::separator()).unwrap();
    menu.append(&m_quit).unwrap();
    let tray = TrayIconBuilder::new()
        .with_menu(Box::new(menu))
        .with_tooltip("BiVox — idle")
        .with_icon(make_icon(icon_color(St::WorkerDown, false)))
        .build()
        .expect("tray icon (SNI) — is the appindicator extension enabled?");

    let mut d = Daemon {
        st: St::WorkerDown,
        mode: Mode::Auto,
        text: String::new(),
        committed: None,
        prob: 0.0,
        speech_at: None,
        release_ok: false,
        ended_at: None,
        restart_pending: None,
        started_at,
        ev_rx,
        ops_rx,
        bus,
        snap,
        sup,
        args,
        tray,
        m_auto,
        m_hold,
        m_cancel,
        m_quit,
        icon_key: ((0, 0, 0), String::new()),
    };
    d.refresh_tray();
    d.status();

    let mut quit = false;
    while !quit {
        match d.ev_rx.recv_timeout(Duration::from_millis(50)) {
            Ok(ev) => {
                d.on_ev(ev);
                while let Ok(ev) = d.ev_rx.try_recv() {
                    d.on_ev(ev);
                }
            }
            Err(RecvTimeoutError::Timeout) => {}
            Err(RecvTimeoutError::Disconnected) => break,
        }
        while let Ok(req) = d.ops_rx.try_recv() {
            if d.on_ctl(req) {
                quit = true;
                break;
            }
        }
        if !quit && d.on_menu() {
            quit = true;
        }
        d.tick();
        d.status();
    }
    d.shutdown();
    ExitCode::SUCCESS
}
