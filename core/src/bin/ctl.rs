//! bivox-ctl — talk to the running bivox-core (control socket).
use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::UnixStream;
use serde_json::json;

fn main() {
    let mut it = std::env::args().skip(1);
    let op = it.next().unwrap_or_else(|| "status".into());
    let mode = it.next();
    if !matches!(
        op.as_str(),
        "start" | "stop" | "cancel" | "toggle" | "status" | "quit" | "config"
    ) {
        eprintln!("usage: bivox-ctl start|stop|cancel|toggle|status|quit [auto|hold]");
        eprintln!("       bivox-ctl config ctx_ms=160|320|640 head=e2e|raw");
        std::process::exit(2);
    }
    let path = bivox::runtime_dir("core.sock");
    let mut s = UnixStream::connect(&path).unwrap_or_else(|e| panic!(
        "cannot reach {} ({e})\n  -> bivox-core is not running. Start it:  scripts/mic_test.sh\n     (or core/target/debug/bivox-core &)",
        path.display()));
    let mut req = json!({"op": op, "mode": mode});
    if op == "config" {
        req = json!({"op": "config"});
        if let Some(m) = mode.as_ref().filter(|m| !m.is_empty()) {
            if let Some((k, v)) = m.split_once('=') {
                match k {
                    "ctx_ms" => req["ctx_ms"] = json!(v.parse::<u64>().unwrap_or(320)),
                    "head" => req["head"] = json!(v),
                    _ => {}
                }
            }
        }
        for kv in it {
            if let Some((k, v)) = kv.split_once('=') {
                match k {
                    "ctx_ms" => req["ctx_ms"] = json!(v.parse::<u64>().unwrap_or(320)),
                    "head" => req["head"] = json!(v),
                    _ => {}
                }
            }
        }
    }
    writeln!(s, "{req}").unwrap();
    s.flush().unwrap();
    if let Some(Ok(line)) = BufReader::new(s).lines().next() {
        println!("{line}");
    }
}
