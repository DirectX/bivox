//! Per-session streaming state machine + RNNT greedy decode.
//! Mirrors gigaam/streaming.py + decoding.py (RNNTDecoding.decode) exactly.
use crate::model::Model;
use ort::value::{Tensor, Value};

const WINDOW: usize = 8;
const MAX_SYMBOLS: usize = 10;

pub struct DecHead {
    pub prev: Option<i64>,
    pub h: Vec<f32>, // [1,1,320]
    pub c: Vec<f32>,
    pub prediction: Option<Vec<f32>>,
    pub pred_h: Option<Vec<f32>>,
    pub pred_c: Option<Vec<f32>>,
    pub tokens: Vec<i64>,
    pub published: String,
    pub repeats: usize,
}

impl DecHead {
    fn new() -> Self {
        DecHead {
            prev: None,
            h: vec![0.0; 320],
            c: vec![0.0; 320],
            prediction: None,
            pred_h: None,
            pred_c: None,
            tokens: Vec::new(),
            published: String::new(),
            repeats: 0,
        }
    }
}

pub struct Stream {
    pub mel_pending: Vec<f32>,
    pub front: [Vec<f32>; 4],
    front_shapes: [Vec<usize>; 4],
    pub caches: Vec<Vec<f32>>,
    cache_shapes: Vec<Vec<usize>>,
    pub position: i64,
    pub valid: i64,
    pub head_name: String,
    dec: [DecHead; 2], // [e2e, raw]
    pieces: [Vec<String>; 2],
    n_parts: usize,
    pub voiced_now: bool,
    pub had_speech: bool,
    pub last_voiced: std::time::Instant,
    pub finished: bool,
}

fn tf(shape: &[usize], data: Vec<f32>) -> Value {
    Tensor::from_array((shape.to_vec(), data.into_boxed_slice())).unwrap().into()
}
fn ti(shape: &[usize], data: Vec<i64>) -> Value {
    Tensor::from_array((shape.to_vec(), data.into_boxed_slice())).unwrap().into()
}

impl Stream {
    pub fn new(head: String, m: &Model) -> Stream {
        let front_shapes: [Vec<usize>; 4] =
            [vec![1, 1, 2, 64], vec![1, 16, 1, 64], vec![1, 32, 1, 31], vec![1, 64, 2, 15]];
        let front = front_shapes.iter().map(|s| vec![0f32; s.iter().product()]).collect::<Vec<_>>().try_into().unwrap();
        let cache_shapes: Vec<Vec<usize>> = (0..54)
            .map(|i| match i {
                3 | 7 | 11 | 15 | 41 | 45 | 49 | 53 => vec![1, 768, 2],
                16..=37 => vec![1, 16, 1024],
                _ => vec![1, 32, 768],
            })
            .collect();
        let caches = cache_shapes.iter().map(|s| vec![0f32; s.iter().product()]).collect();
        Stream {
            mel_pending: Vec::new(),
            front,
            front_shapes,
            caches,
            cache_shapes,
            position: 0,
            valid: 0,
            head_name: head.clone(),
            dec: [DecHead::new(), DecHead::new()],
            pieces: [m.pieces["e2e"].clone(), m.pieces["raw"].clone()],
            n_parts: 0,
            voiced_now: false,
            had_speech: false,
            last_voiced: std::time::Instant::now(),
            finished: false,
        }
    }

    /// feed log-mel rows [frames x 64]; Some(delta) when a 32-frame step fired
    pub fn feed_mel(&mut self, m: &mut Model, mel: &[f32], n: usize, nmels: usize) -> Option<String> {
        self.mel_pending.extend_from_slice(&mel[..n * nmels]);
        let size = 32usize; // mel ROWS per encoder step (4 subsample x 8 chunk)
        let rows = self.mel_pending.len() / nmels;
        if rows < size {
            return None;
        }
        let take_rows = rows / size * size;
        let chunk: Vec<f32> = self.mel_pending.drain(..take_rows * nmels).collect();
        self.encode_step(m, &chunk, take_rows);
        let text = self.publish(false, m);
        if text.is_empty() {
            None
        } else {
            self.n_parts += 1;
            Some(text)
        }
    }

    /// flush(): like Python take_ready(final) — full 32-row blocks with real
    /// audio FIRST (attention chunk boundaries matter!), then zero-padded
    /// remainder, then publish(final=true) which keeps trailing chars.
    pub fn flush(&mut self, m: &mut Model) -> String {
        let size = 32usize;
        let mut chunk = std::mem::take(&mut self.mel_pending);
        // ONE zero-padded call on all pending rows (python take_ready(final):
        // physical = ceil(pending/32)*32, F.pad then single encoder run)
        let rows = chunk.len() / 64;
        let pad = (size - rows % size) % size;
        chunk.resize(chunk.len() + pad * 64, 0.0);
        if rows + pad > 0 {
            self.encode_step(m, &chunk, rows); // real (unpadded) length!
        }
        self.finished = true;
        self.publish(true, m)
    }

    fn encode_step(&mut self, m: &mut Model, mel: &[f32], real_frames: usize) {
        let frames = mel.len() / 64; // PHYSICAL (padded) rows in tensor
        let real = real_frames.max(1);
        // frontend wants [1, 64, frames]
        let mut ft = vec![0f32; frames * 64];
        for f in 0..frames {
            for c in 0..64 {
                ft[c * frames + f] = mel[f * 64 + c];
            }
        }
        let mut fe_in: Vec<Value> =
            vec![tf(&[1, 64, frames], ft), ti(&[1], vec![real as i64])];
        for i in 0..4 {
            fe_in.push(tf(&self.front_shapes[i], self.front[i].clone()));
        }
        let names: Vec<String> = m.fe.inputs.iter().map(|i| i.name.to_string()).collect();
        let pairs: Vec<(String, Value)> = names.into_iter().zip(fe_in).collect();
        let outs = match m.fe.run(pairs) {
            Ok(o) => o,
            Err(e) => {
                eprintln!("[stream] frontend err: {e}\n  mel_frames={frames} vlv_late=true front_shapes={:?}",
                    self.front_shapes.iter().map(|s| s.len()).collect::<Vec<_>>());
                for (i, sh) in self.front_shapes.iter().enumerate() {
                    eprintln!("  front_{i}: shape={sh:?} n={}", self.front[i].len());
                }
                std::process::abort();
            }
        };
        let (pe_shape, pe) = outs[0].try_extract_tensor::<f32>().unwrap();
        let feats: Vec<f32> = pe.to_vec();
        let (_, vl0) = outs[1].try_extract_tensor::<i64>().unwrap();
        let vlv: Vec<i64> = vl0.to_vec();
        let feat_frames = if pe_shape.len() == 3 { pe_shape[1] as usize } else { 0 };
        for i in 0..4 {
            let (ns, nd) = outs[2 + i].try_extract_tensor::<f32>().unwrap();
            self.front[i] = nd.to_vec();
            self.front_shapes[i] = ns.iter().map(|&x| x as usize).collect();
        }
        drop(outs);
        if feat_frames == 0 {
            return;
        }

        // stream_step: features [1, feat_frames, 768]
        let mut enc_in: Vec<Value> = vec![
            tf(&[1, feat_frames, 768], feats),
            ti(&[1], vlv),
            ti(&[1], vec![8]),
            ti(&[1], vec![self.position]),
            ti(&[1], vec![self.valid]),
        ];
        for i in 0..54 {
            enc_in.push(tf(&self.cache_shapes[i], self.caches[i].clone()));
        }
        let names: Vec<String> = m.enc.inputs.iter().map(|i| i.name.to_string()).collect();
        let pairs: Vec<(String, Value)> = names.into_iter().zip(enc_in).collect();
        let outs = match m.enc.run(pairs) {
            Ok(o) => o,
            Err(e) => {
                eprintln!("[stream] encoder err: {e}");
                return;
            }
        };
        let (es0, ed) = outs[0].try_extract_tensor::<f32>().unwrap();
        let es: Vec<i64> = es0.to_vec();
        let edata: Vec<f32> = ed.to_vec();
        let (_, uld0) = outs[1].try_extract_tensor::<i64>().unwrap();
        let uld: Vec<i64> = uld0.to_vec();
        let (_, pd0) = outs[2].try_extract_tensor::<i64>().unwrap();
        let (_, vd0) = outs[3].try_extract_tensor::<i64>().unwrap();
        self.position = pd0[0];
        self.valid = vd0[0];
        for i in 0..54 {
            let (ns, nd) = outs[4 + i].try_extract_tensor::<f32>().unwrap();
            self.caches[i] = nd.to_vec();
            self.cache_shapes[i] = ns.iter().map(|&x| x as usize).collect();
        }
        drop(outs);

        let k = if es.len() == 3 { es[2] as usize } else { 0 };
        let limit = usize::try_from(uld[0]).unwrap_or(0).min(k);
        // [1,768,k] -> x[k,768]
        let mut x = vec![0f32; k * 768];
        for f in 0..k {
            for d in 0..768 {
                x[f * 768 + d] = edata[d * k + f];
            }
        }
        self.greedy(m, &x, limit, k);
    }

    fn greedy(&mut self, m: &mut Model, x: &[f32], limit: usize, total: usize) {
        if limit == 0 {
            return;
        }
        for hi in 0..2 {
            self.greedy_head(m, x, limit, total, hi);
        }
    }

    fn greedy_head(&mut self, m: &mut Model, x: &[f32], limit: usize, total: usize, hi: usize) {
        let blank = m.blank;
        let hname = if hi == 0 { "e2e" } else { "raw" };
        let mut pos = 0usize;
        let mut repeats = self.dec[hi].repeats;
        let mut prev = self.dec[hi].prev;
        let mut h = std::mem::take(&mut self.dec[hi].h);
        let mut c = std::mem::take(&mut self.dec[hi].c);
        let mut prediction = self.dec[hi].prediction.take();
        let mut pred_h = self.dec[hi].pred_h.take();
        let mut pred_c = self.dec[hi].pred_c.take();

        while pos < limit && self.dec[hi].tokens.len() < 100_000 {
            // ensure prediction exists
            if prediction.is_none() {
                let label = prev.unwrap_or(blank);
                let outs = {
                    let (dec, _) = m.heads.get_mut(hname).unwrap();
                    let xv = Tensor::from_array((vec![1usize, 1], vec![label].into_boxed_slice())).unwrap();
                    dec.run(ort::inputs![xv, tf(&[1, 1, 320], h.clone()), tf(&[1, 1, 320], c.clone())]).unwrap()
                };
                let (_, g) = outs[0].try_extract_tensor::<f32>().unwrap();
                let prediction_v: Vec<f32> = g.to_vec();
                let (_, nh) = outs[1].try_extract_tensor::<f32>().unwrap();
                let (_, nc) = outs[2].try_extract_tensor::<f32>().unwrap();
                prediction = Some(prediction_v);
                pred_h = Some(nh.to_vec());
                pred_c = Some(nc.to_vec());
            }
            // joint over window
            let count = WINDOW.min(limit - pos);
            let pred = prediction.as_ref().unwrap().clone();
            let labels: Vec<i64> = {
                let mut et = vec![0f32; 768 * WINDOW];
                for w in 0..WINDOW {
                    let f = (pos + w).min(total.saturating_sub(1));
                    et[w * 768..(w + 1) * 768].copy_from_slice(&x[f * 768..(f + 1) * 768]);
                }
                let mut tt = vec![0f32; 768 * WINDOW];
                for w in 0..WINDOW {
                    for d in 0..768 {
                        tt[d * WINDOW + w] = et[w * 768 + d];
                    }
                }
                let (dec, jnt) = m.heads.get_mut(hname).unwrap();
                let _ = dec;
                let ev = Tensor::from_array((vec![1usize, 768, WINDOW], tt.into_boxed_slice())).unwrap();
                let dv = Tensor::from_array((vec![1usize, 320, 1], pred.into_boxed_slice())).unwrap();
                let jo = jnt.run(ort::inputs![ev, dv]).unwrap();
                let (_, lab) = jo[0].try_extract_tensor::<f32>().unwrap();
                let mut out = Vec::with_capacity(WINDOW);
                for w in 0..WINDOW {
                    let base = w * 1025;
                    let mut best = 0usize;
                    let mut bv = f32::MIN;
                    for (i, &vv) in lab[base..base + 1025].iter().enumerate() {
                        if vv > bv {
                            bv = vv;
                            best = i;
                        }
                    }
                    out.push(best as i64);
                }
                out
            };
            let delta = labels[..count].iter().position(|&t| t != blank);
            match delta {
                None => {
                    pos += count;
                    repeats = 0;
                }
                Some(d) => {
                    pos += d;
                    repeats = if d == 0 { repeats + 1 } else { 1 };
                    let token = labels[d];
                    self.dec[hi].tokens.push(token);
                    prev = Some(token);
                    h = pred_h.clone().unwrap();
                    c = pred_c.clone().unwrap();
                    prediction = None;
                    pred_h = None;
                    pred_c = None;
                    if repeats >= MAX_SYMBOLS {
                        pos += 1;
                        repeats = 0;
                    }
                }
            }
        }
        self.dec[hi].repeats = repeats;
        self.dec[hi].prev = prev;
        self.dec[hi].h = h;
        self.dec[hi].c = c;
        self.dec[hi].prediction = prediction;
        self.dec[hi].pred_h = pred_h;
        self.dec[hi].pred_c = pred_c;
    }

    /// SP pieces -> text (no byte-escapes in v4 vocab)
    fn decode_tokens(pieces: &[String], tokens: &[i64]) -> String {
        let mut out = String::new();
        for &t in tokens {
            if t < 0 || t as usize >= pieces.len() {
                continue;
            }
            let p = &pieces[t as usize];
            if p == "▁" {
                out.push(' ');
            } else if let Some(rest) = p.strip_prefix('▁') {
                out.push(' ');
                out.push_str(rest);
            } else {
                out.push_str(p);
            }
        }
        if out.starts_with(' ') {
            out.remove(0);
        }
        out
    }

    fn hidx(&self) -> usize {
        if self.head_name == "raw" { 1 } else { 0 }
    }
    pub fn set_head(&mut self, h: &str) {
        self.head_name = h.to_string();
    }
    pub fn publish(&mut self, final_: bool, _m: &mut Model) -> String {
        let hi = self.hidx();
        let text = Self::decode_tokens(&self.pieces[hi], &self.dec[hi].tokens);
        let mut shown = text.clone();
        if !final_ {
            while shown.ends_with('\u{fffd}') {
                shown.pop();
            }
        }
        let pub_prev = self.dec[hi].published.clone();
        let delta = if shown.starts_with(&pub_prev) {
            shown[pub_prev.len()..].to_string()
        } else {
            shown.clone()
        };
        self.dec[hi].published = shown;
        delta
    }

    pub fn debug_tokens(&self) {
        if std::env::var("BIVOX_DUMP_TOKENS").is_ok() {
            eprintln!("[tokens] {:?}", self.dec[self.hidx()].tokens);
        }
    }
    pub fn full_text(&self) -> String {
        self.dec[self.hidx()].published.clone()
    }
    pub fn n_partials(&self) -> usize {
        self.n_parts
    }
    pub fn silence_since_ms(&self) -> f64 {
        self.last_voiced.elapsed().as_secs_f64() * 1000.0
    }
}
