//! asr-worker (M6.1): all-Rust streaming worker on ort, NDJSON bus (D-002).
//! Drop-in replacement for the Python worker: same messages, same flags.
//! mic = `pw-record` raw s16 PCM child; or --wav (16k mono: f32-LE raw or RIFF).

mod bus;
mod mel;
mod model;
mod stream;
mod vad;

use bus::Bus;
use mel::Mel;
use model::Model;
use serde_json::json;
use std::io::{Read, Seek, SeekFrom};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};
use stream::Stream;
use vad::Vad;

pub struct Args {
    pub wav: Option<PathBuf>,
    pub speed: f64,
    #[allow(dead_code)]
    pub auto_ctl: bool,
    pub exit_after: f64,
    pub ctx: u32,
    pub head: String,
    pub endpoint_ms: u64,
    pub vad_thresh: f32,
    pub vad_thresh_lo: f32,
    pub vad_win_s: f32,
    pub out: Option<PathBuf>,
    pub models: PathBuf,
}

fn arg<T: std::str::FromStr, I: Iterator<Item = String>>(it: &mut I, d: T) -> T {
    it.next().and_then(|v| v.parse().ok()).unwrap_or(d)
}

/// Resolve the models dir WITHOUT any baked-in absolute dev path:
/// 1. BIVOX_MODELS_DIR env, 2. installed manifests (/usr/share/bivox/models.d,
/// first pack actually unpacked), 3. dev checkout: ./models next to CWD,
/// 4. empty -> caller fails with an actionable message.
fn default_models() -> PathBuf {
    if let Ok(v) = std::env::var("BIVOX_MODELS_DIR") {
        if !v.is_empty() {
            return PathBuf::from(v);
        }
    }
    // same manifest seam as core (BIVOX_MANIFEST_DIR) — tests and odd
    // layouts override; default is the packaged dir
    let md = match std::env::var("BIVOX_MANIFEST_DIR") {
        Ok(v) if !v.is_empty() => std::path::PathBuf::from(v),
        _ => std::path::PathBuf::from("/usr/share/bivox/models.d"),
    };
    let md: &std::path::Path = &md;
    if let Ok(rd) = std::fs::read_dir(md) {
        let mut files: Vec<_> = rd.flatten().map(|e| e.path()).collect();
        files.sort();
        for f in files {
            if f.extension().map(|x| x == "toml").unwrap_or(false) {
                if let Ok(text) = std::fs::read_to_string(&f) {
                    for line in text.lines() {
                        if let Some((k, v)) = line.split_once('=') {
                            if k.trim() == "dir" {
                                let d = v.trim().trim_matches('"');
                                if !d.is_empty()
                                    && std::path::Path::new(d).join("onnx/streaming").exists()
                                {
                                    return PathBuf::from(d);
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    if let Ok(cwd) = std::env::current_dir() {
        let dev = cwd.join("models");
        if dev.join("onnx/streaming").exists() {
            return dev;
        }
    }
    PathBuf::new()
}

fn parse() -> Args {
    let envn = |k: &str, d: f64| std::env::var(k).ok().and_then(|v| v.parse().ok()).unwrap_or(d);
    let mut a = Args {
        wav: None,
        speed: 1.0,
        auto_ctl: false,
        exit_after: 0.0,
        ctx: envn("BIVOX_CTX_MS", 320.0) as u32,
        head: "e2e".into(),
        endpoint_ms: envn("BIVOX_ENDPOINT_MS", 600.0) as u64,
        vad_thresh: 0.5,
        vad_thresh_lo: 0.35,
        vad_win_s: 2.0,
        out: None,
        models: default_models(),
    };
    let mut it = std::env::args().skip(1);
    while let Some(x) = it.next() {
        match x.as_str() {
            "--wav" => a.wav = it.next().map(PathBuf::from),
            "--speed" => a.speed = arg(&mut it, 1.0),
            "--auto-ctl" => a.auto_ctl = true,
            "--exit-after" => a.exit_after = arg(&mut it, 0.0),
            "--ctx" => a.ctx = arg(&mut it, 320u32),
            "--head" => a.head = it.next().unwrap_or_else(|| "e2e".into()),
            "--endpoint-ms" => a.endpoint_ms = arg(&mut it, 600u64),
            "--vad-thresh" => a.vad_thresh = arg(&mut it, 0.5f32),
            "--vad-thresh-lo" => a.vad_thresh_lo = arg(&mut it, 0.35f32),
            "--vad-win-s" => a.vad_win_s = arg(&mut it, 2.0f32),
            "--out" => a.out = it.next().map(PathBuf::from),
            "--models" => a.models = PathBuf::from(it.next().unwrap_or_default()),
            "--device" | "--input" | "--vad-block-ms" => {
                it.next();
            }
            "--cpu" => {}
            _ => eprintln!("[worker-rs] ignoring arg {x}"),
        }
    }
    a
}

enum Reader {
    Wav(std::fs::File, bool, usize), // is_float, bytes/sample
    Mic(Box<dyn Read + Send>),
}

impl Reader {
    fn read(&mut self, b: &mut [u8]) -> std::io::Result<usize> {
        match self {
            Reader::Wav(f, _, _) => f.read(b),
            Reader::Mic(r) => r.read(b),
        }
    }
}

/// returns (file positioned at data, sample bytes, is_float)
fn open_wav(path: &str) -> std::io::Result<(std::fs::File, usize, bool)> {
    let mut f = std::fs::File::open(path)?;
    let mut magic = [0u8; 4];
    f.read_exact(&mut magic)?;
    if &magic != b"RIFF" {
        f.seek(SeekFrom::Start(0))?;
        return Ok((f, 4, true)); // raw f32 fallback
    }
    f.seek(SeekFrom::Start(12))?;
    let mut sb = 2usize;
    let mut isf = false;
    loop {
        let mut ch = [0u8; 4];
        let mut szb = [0u8; 4];
        if f.read_exact(&mut ch).is_err() || f.read_exact(&mut szb).is_err() {
            return Ok((f, sb, isf));
        }
        let sz = u32::from_le_bytes(szb) as u64;
        if &ch == b"fmt " {
            let mut fmtb = vec![0u8; sz as usize];
            f.read_exact(&mut fmtb)?;
            let audio_format = u16::from_le_bytes([fmtb[0], fmtb[1]]);
            let bits = u16::from_le_bytes([fmtb[14], fmtb[15]]) as usize;
            isf = audio_format == 3;
            sb = bits / 8;
        } else if &ch == b"data" {
            return Ok((f, sb, isf));
        } else {
            f.seek(SeekFrom::Current(sz as i64 + (sz % 2) as i64))?;
        }
    }
}

fn test_mel(md: &str) -> Result<(), Box<dyn std::error::Error>> {
    // G1 gate: rust frontend vs golden features (max|delta|)
    let melb = Mel::load(&format!("{md}/onnx/golden"))?;
    let x: Vec<f32> = {
        let b = std::fs::read(format!("{md}/onnx/golden/audio_ru_short.f32"))?;
        b.chunks_exact(4).map(|c| f32::from_le_bytes(c.try_into().unwrap())).collect()
    };
    let gold: Vec<f32> = {
        let b = std::fs::read(format!("{md}/onnx/golden/features_ru_short.f32"))?;
        b.chunks_exact(4).map(|c| f32::from_le_bytes(c.try_into().unwrap())).collect()
    };
    let frames = Mel::frames(x.len());
    let mut out = vec![0f32; frames * melb.n_mels];
    melb.process(&x, frames, &mut out);
    let mut worst: Vec<(f32, usize, usize, f32, f32)> = Vec::new();
    for f in 0..frames {
        for m in 0..64 {
            let i = f * 64 + m;
            let d = (out[i] - gold[i]).abs();
            worst.push((d, f, m, out[i], gold[i]));
        }
    }
    worst.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap());
    let mx = worst[0].0;
    for w in &worst[..5] {
        println!("  worst: f={} m={} delta={:.3e} mine={:.6} gold={:.6}", w.1, w.2, w.0, w.3, w.4);
    }
    println!("G1 mel parity: frames={frames} max|delta|={mx:.3e} {}",
             if mx < 1e-4 { "PASS" } else { "FAIL" });
    std::process::exit(if mx < 1e-4 { 0 } else { 1 });
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let a0 = parse();
    let md0 = if a0.models.as_os_str().is_empty() {
        eprintln!("[worker-rs] no model packs found: install bivox-models-ru-en, \
                  or set BIVOX_MODELS_DIR / pass --models (checked /usr/share/bivox/models.d and ./models)");
        std::process::exit(4);
    } else {
        a0.models.to_string_lossy().to_string()
    };
    if std::env::args().any(|x| x == "--test-mel") {
        return test_mel(&md0);
    }
    let mut a = a0;
    let t_boot = Instant::now();
    let md = a.models.to_str().unwrap().to_string();
    let mut m = Model::load(&md, a.ctx)?;
    let mut v = Vad::load(&md)?;
    let melb = Mel::load(&format!("{md}/onnx/golden"))?;
    eprintln!(
        "[worker-rs] models loaded in {:.1}s (ctx {})",
        t_boot.elapsed().as_secs_f64(),
        a.ctx
    );

    let bus = Bus::bind(&bus::sock_path())?;
    let mut logf: Option<std::fs::File> = a.out.as_ref().and_then(|p| std::fs::File::create(p).ok());
    let t0 = Instant::now();

    // publish closure can't be FnMut capturing bus+log and also borrow in loops
    // cleanly; wrap in a small struct.
    struct Pub {
        bus: Bus,
        logf: Option<std::fs::File>,
        t0: Instant,
        ctx: u32,
    }
    impl Pub {
        fn ts(&self) -> f64 {
            (self.t0.elapsed().as_secs_f32() as f64 * 1000.0).round() / 1000.0
        }
        fn publish(&mut self, msg: &serde_json::Value) {
            self.bus.publish(msg);
            if let Some(f) = self.logf.as_mut() {
                use std::io::Write;
                let _ = writeln!(f, "{msg}");
            }
        }
        fn status(&mut self, state: &str, sid: Option<&str>, extra: Vec<(&str, serde_json::Value)>) {
            let mut msg = json!({"t":"sys.status","state":state,"ready":true,
                "device":"ort-cpu","model":"v4_rnnt-onnx","ctx_ms":self.ctx,
                "pid":std::process::id(),"ts":self.ts()});
            if let Some(s) = sid {
                if let serde_json::Value::Object(o) = &mut msg {
                    o.insert("sid".into(), json!(s));
                }
            }
            for (k, val) in extra {
                if let serde_json::Value::Object(o) = &mut msg {
                    o.insert(k.to_string(), val);
                }
            }
            self.publish(&msg);
        }
    }

    let mut pubx = Pub { bus, logf, t0, ctx: a.ctx };
    pubx.status("idle", None, vec![("boot", json!(true)), ("vad_thresh", json!(a.vad_thresh)), ("endpoint_ms", json!(a.endpoint_ms))]);

    // ---- audio source
    let mut child: Option<Child> = None;
    let mut reader = if let Some(w) = &a.wav {
        let (f, sb, isf) = open_wav(w.to_str().unwrap())?;
        Reader::Wav(f, isf, sb)
    } else {
        let mut ch = Command::new("pw-record")
            .args(["--rate", "16000", "--channels", "1", "--format", "s16", "-"])
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()?;
        let st = ch.stdout.take().unwrap();
        child = Some(ch);
        Reader::Mic(Box::new(st))
    };

    let mut sess: Option<(String, Stream)> = None;
    let mut vad_hist: Vec<f32> = Vec::new();
    let win_samples = (a.vad_win_s * 16000.0) as usize;
    let mut acc: Vec<f32> = Vec::new();
    let packet = 2560usize;
    let is_wav = a.wav.is_some();
    let mut pcm: Vec<f32> = Vec::with_capacity(8192);
    let bytes_per_sample = match &reader {
        Reader::Wav(_, _, sb) => *sb,
        _ => 2,
    };
    let raw_len = packet * bytes_per_sample;
    let mut raw = vec![0u8; raw_len];
    let mut replay_start = Instant::now();
    let mut replay_samples: u64 = 0;
    let mut stop = false;

    while !stop {
        while let Ok(msg) = pubx.bus.ctl_rx.try_recv() {
            match msg["t"].as_str().unwrap_or("") {
                "ctl.session" => match msg["op"].as_str().unwrap_or("") {
                    "start" => {
                        let sid = format!("{:08x}", rand32());
                        sess = Some((sid.clone(), Stream::new(a.head.clone(), &m)));
                        vad_hist.clear();
                        acc.clear();
                        pcm.clear();
                        pubx.status("listening", Some(&sid), vec![]);
                    }
                    "stop" => {
                        if let Some((sid, mut s)) = sess.take() {
                            if s.had_speech {
                                push_leftover(&mut pcm, &mut acc);
                                drain_tail(&mut s, &melb, &mut acc);
                                let _ = s.flush(&mut m);
                                pubx.publish(&json!({"t":"asr.final","sid":sid,"ts":pubx.ts(),
                                    "text":s.full_text(),"reason":"stop","n_partial":s.n_partials()}));
                            } else {
                                pubx.publish(&json!({"t":"asr.final","sid":sid,"ts":pubx.ts(),
                                    "text":"","cancelled":true,"reason":"misfire"}));
                            }
                            pubx.status("ended", Some(&sid), vec![]);
                        }
                    }
                    "cancel" => {
                        if let Some((sid, _)) = sess.take() {
                            pubx.publish(&json!({"t":"asr.final","sid":sid,"ts":pubx.ts(),
                                "text":"","cancelled":true,"reason":"cancel"}));
                            pubx.status("ended", Some(&sid), vec![]);
                        }
                    }
                    _ => {}
                },
                "ctl.config" => {
                    if let Some(h) = msg["head"].as_str() {
                        if h == "e2e" || h == "raw" {
                            if let Some((_, ss)) = sess.as_mut() {
                                ss.set_head(h);
                            }
                            println!("[worker-rs] head -> {h}");
                        }
                    }
                    if let Some(ep) = msg["endpoint_ms"].as_u64() {
                        a.endpoint_ms = ep;
                        println!("[worker-rs] endpoint_ms -> {ep}");
                    }
                }
                "sys.ping" => {
                    let st = if sess.is_some() { "listening" } else { "idle" };
                    pubx.status(st, None, vec![("pong", json!(true))]);
                }
                _ => {}
            }
        }

        let mut filled = 0;
        while filled < raw_len {
            match reader.read(&mut raw[filled..]) {
                Ok(0) => {
                    stop = true;
                    break;
                }
                Ok(n) => filled += n,
                Err(ref e) if e.kind() == std::io::ErrorKind::Interrupted => {}
                Err(_) => {
                    stop = true;
                    break;
                }
            }
            if !is_wav {
                break; // mic: process what arrived
            }
        }
        if filled == 0 {
            if stop {
                break;
            }
            std::thread::sleep(Duration::from_millis(10));
            continue;
        }
        match &reader {
            Reader::Wav(_, true, _) => {
                for i in 0..filled / 4 {
                    pcm.push(f32::from_le_bytes(raw[i * 4..i * 4 + 4].try_into().unwrap()));
                }
            }
            Reader::Wav(_, false, _) => {
                for i in 0..filled / 2 {
                    pcm.push(i16::from_le_bytes(raw[i * 2..i * 2 + 2].try_into().unwrap()) as f32 / 32768.0);
                }
            }
            Reader::Mic(_) => {
                for i in 0..filled / 2 {
                    pcm.push(i16::from_le_bytes(raw[i * 2..i * 2 + 2].try_into().unwrap()) as f32 / 32768.0);
                }
            }
        }

        while pcm.len() >= packet {
            if a.auto_ctl && is_wav && sess.is_none() && replay_samples == 0 {
                let sid = format!("{:08x}", rand32());
                sess = Some((sid.clone(), Stream::new(a.head.clone(), &m)));
                vad_hist.clear();
                acc.clear();
                pubx.status("listening", Some(&sid), vec![]);
            }
            let block: Vec<f32> = pcm.drain(..packet).collect();
            if is_wav {
                replay_samples += packet as u64;
                let target = replay_start
                    + Duration::from_secs_f64(replay_samples as f64 / 16000.0 / a.speed);
                let d = target.saturating_duration_since(Instant::now());
                if !d.is_zero() {
                    std::thread::sleep(d);
                }
            }

            // ---- VAD (sliding window, tail-4 max)
            vad_hist.extend_from_slice(&block);
            if vad_hist.len() > win_samples {
                vad_hist.drain(..vad_hist.len() - win_samples);
            }
            let probs = v.probs(&melb, &vad_hist);
            let tailn = probs.len().saturating_sub(4);
            let p = probs[tailn..].iter().cloned().fold(0f32, f32::max);
            if let Some((sid, s)) = sess.as_mut() {
                let sid = sid.clone();
                let th = if s.voiced_now { a.vad_thresh_lo } else { a.vad_thresh };
                let voiced = p > th;
                pubx.publish(&json!({"t":"vad.speech","sid":sid,"ts":pubx.ts(),
                    "active":voiced,"prob":(p as f64 * 1e3).round() / 1e3}));
                if voiced {
                    s.voiced_now = true;
                    if !s.had_speech {
                        s.had_speech = true;
                        pubx.status("speaking", Some(&sid), vec![]);
                    }
                    s.last_voiced = Instant::now();
                }
            }

            // ---- mel accumulate (overlap exact)
            acc.extend_from_slice(&block);
            let frames = if acc.len() >= mel::N_FFT {
                (acc.len() - mel::N_FFT) / mel::HOP + 1
            } else {
                0
            };
            if frames > 0 {
                let mut out = vec![0f32; frames * melb.n_mels];
                melb.process(&acc, frames, &mut out);
                acc.drain(..frames * mel::HOP);
                if let Some((sid, s)) = sess.as_mut() {
                    let sid = sid.clone();
                    if s.feed_mel(&mut m, &out, frames, melb.n_mels).is_some() {
                        let hd = s.head_name.clone();
                        pubx.publish(&json!({"t":"asr.partial","sid":sid,"ts":pubx.ts(),
                            "text":s.full_text(),"head":hd,"final":false}));
                    }
                }
            }

            // ---- endpoint (D-009 auto commit)
            let fire = sess
                .as_ref()
                .map_or(false, |(_, s)| s.had_speech && s.silence_since_ms() >= a.endpoint_ms as f64);
            if fire {
                if let Some((sid, mut s)) = sess.take() {
                    // python finalize() parity (711cb94): the sub-packet
                    // remainder in pcm holds the last ~160ms of speech when
                    // mic reads arrive bursty — without this the last word
                    // never reaches the decoder and finals truncate
                    push_leftover(&mut pcm, &mut acc);
                    drain_tail(&mut s, &melb, &mut acc);
                    let _ = s.flush(&mut m);
                    s.debug_tokens();
                    pubx.publish(&json!({"t":"asr.final","sid":sid,"ts":pubx.ts(),
                        "text":s.full_text(),"reason":"endpoint","n_partial":s.n_partials()}));
                    pubx.status("ended", Some(&sid), vec![]);
                }
            }
        }
    }

    if let Some((sid, mut s)) = sess.take() {
        if s.had_speech {
            push_leftover(&mut pcm, &mut acc);
            drain_tail(&mut s, &melb, &mut acc);
            let _ = s.flush(&mut m);
            s.debug_tokens();
            pubx.publish(&json!({"t":"asr.final","sid":sid,"ts":pubx.ts(),
                "text":s.full_text(),"reason":"stop","n_partial":s.n_partials()}));
        } else {
            pubx.publish(&json!({"t":"asr.final","sid":sid,"ts":pubx.ts(),
                "text":"","cancelled":true,"reason":"misfire"}));
        }
        pubx.status("ended", Some(&sid), vec![]);
    }
    pubx.status("idle", None, vec![("source", json!(if is_wav { "wav" } else { "mic" })), ("replay_done", json!(is_wav))]);
    if a.exit_after > 0.0 {
        std::thread::sleep(Duration::from_secs_f64(a.exit_after));
    }
    if let Some(mut ch) = child {
        let _ = ch.kill();
    }
    let _ = std::fs::remove_file(bus::sock_path());
    Ok(())
}

/// Python flush() runs _features() once more on the leftover wave (≥ n_fft
/// samples still yield frames) before take_ready(final) pads to 32. Mirror it.
/// last sub-packet samples (python feeds them too) into the mel accumulator
fn push_leftover(pcm: &mut Vec<f32>, acc: &mut Vec<f32>) {
    if !pcm.is_empty() {
        acc.extend_from_slice(pcm);
        pcm.clear();
    }
}

fn drain_tail(s: &mut Stream, melb: &Mel, acc: &mut Vec<f32>) {
    let frames =
        if acc.len() >= mel::N_FFT { (acc.len() - mel::N_FFT) / mel::HOP + 1 } else { 0 };
    if frames > 0 {
        let mut out = vec![0f32; frames * melb.n_mels];
        melb.process(acc, frames, &mut out);
        acc.drain(..frames * mel::HOP);
        s.mel_pending.extend_from_slice(&out);
    }
}

fn rand32() -> u32 {
    use std::time::{SystemTime, UNIX_EPOCH};
    (SystemTime::now().duration_since(UNIX_EPOCH).unwrap().subsec_nanos() ^ 0x5f3759df)
        .wrapping_mul(2654435761)
        >> 8
}
