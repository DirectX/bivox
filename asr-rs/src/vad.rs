//! VAD: vad.onnx session + sliding-window speech probability (M1 semantics).
use ort::session::Session;
use ort::value::Tensor;

pub struct Vad {
    pub sess: Session,
}

const SR: usize = 16000;

impl Vad {
    pub fn load(md: &str) -> Result<Vad, Box<dyn std::error::Error>> {
        let sess = Session::builder()?
            .with_intra_threads(2)?
            .commit_from_file(format!("{md}/onnx/vad/vad.onnx"))?;
        Ok(Vad { sess })
    }

    /// probs per 40 ms step over the given window (f32 mono, any length ≥ nfft)
    pub fn probs(&mut self, melb: &crate::mel::Mel, win: &[f32]) -> Vec<f32> {
        let frames = crate::mel::Mel::frames(win.len());
        if frames == 0 {
            return vec![];
        }
        let mut feats = vec![0f32; frames * melb.n_mels];
        melb.process(win, frames, &mut feats);
        // [1, 64, frames] transposed
        let mut t = vec![0f32; frames * melb.n_mels];
        for f in 0..frames {
            for m in 0..melb.n_mels {
                t[m * frames + f] = feats[f * melb.n_mels + m];
            }
        }
        let ft = Tensor::from_array((vec![1usize, melb.n_mels, frames], t.into_boxed_slice())).unwrap();
        let lt = Tensor::from_array((vec![1usize], vec![frames as i64].into_boxed_slice())).unwrap();
        match self.sess.run(ort::inputs![ft, lt]) {
            Ok(out) => {
                let (_, logits) = out[0].try_extract_tensor::<f32>().unwrap();
                logits.iter().map(|l| 1.0 / (1.0 + (-l).exp())).collect()
            }
            Err(e) => {
                eprintln!("[vad] run err: {e}");
                vec![]
            }
        }
    }

    pub fn step_ms() -> f64 {
        40.0 // subsampling(4) * hop(160) / SR * 1000
    }
    pub fn win_samples(s: f32) -> usize {
        (s * SR as f32) as usize
    }
}
