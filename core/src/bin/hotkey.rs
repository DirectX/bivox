//! bivox-hotkey — Right-Alt (KEY_RIGHTALT=100) watcher over evdev.
//! Reads /dev/input/event* (needs group `input`), forwards press/release to
//! bivox-core via core.sock. Auto-reconnects on device plug/unplug.

use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::sync::mpsc::Sender;
use std::thread;
use std::time::Duration;

const EV_KEY: u16 = 1;
const KEY_RIGHTALT: u16 = 100;

fn core_sock() -> PathBuf {
    bivox::runtime_dir("core.sock")
}

fn send(op: &str) {
    if let Ok(mut s) = UnixStream::connect(core_sock()) {
        let _ = writeln!(s, "{{\"op\":\"{op}\"}}");
        let _ = s.flush();
    } else {
        eprintln!("[hotkey] core not reachable ({})", core_sock().display());
    }
}

fn spawn_reader(path: PathBuf, tx: Sender<(PathBuf, bool)>) {
    thread::spawn(move || {
        // udev applies group/ACL to freshly created nodes asynchronously:
        // retry opens with backoff for ~20 s before giving up.
        let mut f = None;
        for i in 0..80 {
            match OpenOptions::new().read(true).open(&path) {
                Ok(x) => {
                    f = Some(x);
                    break;
                }
                Err(e) => {
                    if i == 79 {
                        eprintln!("[hotkey] OPEN FAILED {}: {e}", path.display());
                        return;
                    }
                    thread::sleep(Duration::from_millis(250));
                }
            }
        }
        let mut f = f.unwrap();
        println!("[hotkey] reader started on {}", path.display());
        let mut buf = [0u8; 24]; // struct input_event on 64-bit
        let mut last: Option<bool> = None;
        loop {
            match f.read(&mut buf) {
                Ok(n) if n == 24 => {
                    let ty = u16::from_ne_bytes([buf[16], buf[17]]);
                    let code = u16::from_ne_bytes([buf[18], buf[19]]);
                    let value = i32::from_ne_bytes([buf[20], buf[21], buf[22], buf[23]]);
                    if ty == EV_KEY && code == KEY_RIGHTALT && value != 2 {
                        let down = value == 1;
                        if last != Some(down) {
                            last = Some(down);
                            if tx.send((path.clone(), down)).is_err() {
                                return;
                            }
                        }
                    }
                }
                Ok(_) => {} // partial read: retry
                Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                    thread::sleep(Duration::from_millis(20))
                }
                Err(_) => return, // device gone
            }
        }
    });
}

fn main() {
    println!("[hotkey] watching Right-Alt on /dev/input/event* -> core.sock");
    let (tx, rx) = std::sync::mpsc::channel::<(PathBuf, bool)>();
    let mut known: Vec<PathBuf> = Vec::new();
    loop {
        // (re)scan every 2s for event devices
        if let Ok(rd) = fs::read_dir("/dev/input") {
            for ent in rd.flatten() {
                let p = ent.path();
                let name = p.file_name().and_then(|n| n.to_str()).unwrap_or("").to_string();
                if name.starts_with("event") && !known.contains(&p) && p.exists() {
                    known.push(p.clone());
                    spawn_reader(p.clone(), tx.clone());
                    println!("[hotkey] watching {}", p.display());
                }
            }
            // prune dead readers lazily: next open in their thread just fails
            known.retain(|p| p.exists());
        }
        match rx.recv_timeout(Duration::from_millis(500)) {
            Ok((dev, down)) => {
                let op = if down { "hotkey_down" } else { "hotkey_up" };
                println!("[hotkey] {op}  (from {})", dev.display());
                send(op);
            }
            Err(std::sync::mpsc::RecvTimeoutError::Timeout) => {}
            Err(_) => break,
        }
    }
}
