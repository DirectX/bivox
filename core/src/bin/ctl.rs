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
        "start" | "stop" | "cancel" | "toggle" | "status" | "quit"
    ) {
        eprintln!("usage: bivox-ctl start|stop|cancel|toggle|status|quit [auto|hold]");
        std::process::exit(2);
    }
    let path = bivox::runtime_dir("core.sock");
    let mut s = UnixStream::connect(&path).unwrap_or_else(|e| panic!(
        "cannot reach {} ({e})\n  -> bivox-core is not running. Start it:  scripts/mic_test.sh\n     (or core/target/debug/bivox-core &)",
        path.display()));
    let req = json!({"op": op, "mode": mode});
    writeln!(s, "{req}").unwrap();
    s.flush().unwrap();
    if let Some(Ok(line)) = BufReader::new(s).lines().next() {
        println!("{line}");
    }
}
