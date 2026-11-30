//! Log-mel frontend, torchaudio-parity (gate G1).
//! params: sr16k n_fft=win=320 hop=160 center=false, hann(periodic),
//! power=2, 64 mels htk 0..8000, norm=None. Filterbank + window are LOADED
//! from golden files (bit-identical tables), not recomputed.

use rustfft::num_complex::Complex;
type C32 = Complex<f32>;
use rustfft::FftPlanner;
use std::sync::Arc;

pub struct Mel {
    pub win: Vec<f32>,          // 320
    pub fb: Vec<f32>,           // [161 x 64] row-major (freq, mel)
    pub n_freq: usize,          // 161
    pub n_mels: usize,          // 64
    fft: Arc<dyn rustfft::Fft<f32> + Send + Sync>,
}

pub const N_FFT: usize = 320;
pub const HOP: usize = 160;
pub const WIN: usize = 320;

impl Mel {
    pub fn load(golden_dir: &str) -> std::io::Result<Mel> {
        let w = std::fs::read(format!("{golden_dir}/window_hann320.f32"))?;
        let b = std::fs::read(format!("{golden_dir}/mel_filters.f32"))?;
        let win: Vec<f32> = w.chunks_exact(4).map(|c| f32::from_le_bytes(c.try_into().unwrap())).collect();
        let fb: Vec<f32> = b.chunks_exact(4).map(|c| f32::from_le_bytes(c.try_into().unwrap())).collect();
        assert_eq!(win.len(), WIN);
        assert_eq!(fb.len(), 161 * 64);
        let mut planner = FftPlanner::new();
        let fft = planner.plan_fft_forward(N_FFT);
        Ok(Mel { win, fb, n_freq: 161, n_mels: 64, fft })
    }

    /// frames from samples, non-causal chunk count (matches _features():
    /// frames = (len - n_fft) / hop + 1)
    pub fn frames(len: usize) -> usize {
        if len < N_FFT { 0 } else { (len - N_FFT) / HOP + 1 }
    }

    /// mel spectrogram of `x` (at least frames*hop + WIN samples consumed),
    /// out: [frames x n_mels] row-major, log(clamp(p,1e-9,1e9))
    pub fn process(&self, x: &[f32], frames: usize, out: &mut [f32]) {
        let mut buf = vec![C32::new(0f32, 0f32); N_FFT];
        for f in 0..frames {
            let off = f * HOP;
            for i in 0..WIN {
                buf[i] = C32::new(x[off + i] * self.win[i], 0.0);
            }
            for i in WIN..N_FFT {
                buf[i] = C32::new(0.0, 0.0);
            }
            self.fft.process(&mut buf);
            // power spectrum (rfft bins 0..161), f64 accumulation pre-log:
            // f32 summation noise is amplified in log domain near silence
            let row = &mut out[f * self.n_mels..(f + 1) * self.n_mels];
            let mut acc = [0f64; 64];
            for k in 0..self.n_freq {
                let p = buf[k].norm_sqr().max(0.0) as f64;
                if p <= 0.0 {
                    continue;
                }
                for m in 0..self.n_mels {
                    let w = self.fb[k * self.n_mels + m];
                    if w != 0.0 {
                        acc[m] += p * w as f64; // linear power @ filterbank
                    }
                }
            }
            for m in 0..self.n_mels {
                row[m] = (acc[m].max(0.0) as f32).clamp(1e-9, 1e9).ln(); // SpecScaler
            }
        }
    }
}
