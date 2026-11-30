//! NDJSON bus server (D-002), mirroring bivox_asr protocol.py exactly.
use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::PathBuf;
use std::sync::mpsc::{channel, Receiver};
use std::sync::{Arc, Mutex};
use std::thread;

pub fn sock_path() -> PathBuf {
    if let Ok(v) = std::env::var("BIVOX_SOCK") {
        return PathBuf::from(v);
    }
    let base = std::env::var("XDG_RUNTIME_DIR").unwrap_or_else(|_| "/tmp".into());
    PathBuf::from(base).join("bivox").join("bus.sock")
}

pub struct Bus {
    clients: Arc<Mutex<Vec<UnixStream>>>,
    pub ctl_rx: Receiver<serde_json::Value>,
}

impl Bus {
    pub fn bind(path: &PathBuf) -> std::io::Result<Bus> {
        if path.exists() {
            std::fs::remove_file(path).ok();
        }
        std::fs::create_dir_all(path.parent().unwrap()).ok();
        let listener = UnixListener::bind(path)?;
        let clients: Arc<Mutex<Vec<UnixStream>>> = Arc::new(Mutex::new(Vec::new()));
        let (tx, ctl_rx) = channel();

        {
            let clients = clients.clone();
            let tx = tx.clone();
            thread::spawn(move || {
                for conn in listener.incoming().flatten() {
                    if let Ok(rd) = conn.try_clone() {
                        clients.lock().unwrap().push(rd);
                    }
                    let tx = tx.clone();
                    thread::spawn(move || {
                        for line in BufReader::new(conn).lines().map_while(Result::ok) {
                            if let Ok(v) = serde_json::from_str::<serde_json::Value>(&line) {
                                let _ = tx.send(v);
                            }
                        }
                    });
                }
            });
        }
        Ok(Bus { clients, ctl_rx })
    }

    pub fn publish(&self, v: &serde_json::Value) {
        let buf = format!("{v}\n");
        let mut dead = Vec::new();
        for (i, c) in self.clients.lock().unwrap().iter_mut().enumerate() {
            if c.write_all(buf.as_bytes()).is_err() {
                dead.push(i);
            }
        }
        let mut cl = self.clients.lock().unwrap();
        for i in dead.into_iter().rev() {
            cl.remove(i);
        }
    }
}
