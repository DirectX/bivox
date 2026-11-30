# M6.1 — Rust `asr-worker` spec (ONNX/ort, CPU-first)

Source of truth: `models/onnx/golden/inventory.json` (graph signatures),
`vendor/GigaAM/gigaam/{streaming,decoding,onnx_utils,preprocess}.py`
(semantics), parity gate G2 proven **70/70 packets identical** torch↔onnx.

## Runtime topology

```
mic 16k mono f32 ─▶ ring wave
  ├─▶ VAD path: every 2 s window (sliding) → vad.onnx → probs → endpoint (D-009/D-011)
  └─▶ ASR path per session (sid):
        packet = 160 ms (2560 samples) — bus cadence unchanged
        mel    = frontend (rustfft) — see §Frontend
        EncoderStreamState.pending ← mel frames
        take_ready: size = subsampling(4) × chunk(ctx/frame_shift)
                   ctx320 → chunk 8 → 32 mel frames per step (=320 ms)
        if ready ≥ size (or final):
            frontend = stream_frontend(mel[batch,64,32], lengths, front_0..3)
                       → pre_encoded [N,frames,768], valid, next_front_0..3
            encoder  = stream_step(features[1,N,768] transposed→ [1,768,N],
                       valid, context_frames[1], position[1], cache_valid[1],
                       cache_0..53) → encoded [1,768,k], out_lengths,
                       next_position, next_cache_valid, next_cache_0..53
            decode_frames: greedy RNNT (§Decode) per head e2e/raw
            publish delta pieces (tokens → text via pieces table §Tokenizer)
            bus: asr.partial on change (cumulative), vad.speech per block
        flush(): transcribe_partial(empty, final=true)
```

Graph files (`models/onnx/streaming/`, prefix `v4_rnnt_dynamic_`):
`stream_frontend` (3.2 MB, 4 states), `stream_step` (948 MB, 54 caches+pos),
`e2e_decoder`/`e2e_joint`/`raw_*` (4.6/2.7 MB each), `advance` (full-context
only — NOT used in streaming; RNNTDecoding drives decoder/joint directly).
VAD: `vad/vad.onnx` [batch,64,frames]→logits [batch,steps]; sigmoid→probs;
step 160ms×2/4 = **40 ms**; golden: `vadprobs_*.npy`.

## Frontend (gate G1: max|Δ|<1e-4 vs `features_ru_short.npy`)

torchaudio MelSpectrogram parity, params: sr 16000, n_fft=win=320, hop=160,
**center=False**, hann (periodic), power=2, n_mels=64, htk mel, f_min=0,
f_max=8000, **mel_norm=None** (filterbank NOT normalized), then
`log(clamp(x,1e-9,1e9))`.
Frames: `count = (len-320)/160 + 1` (streaming `_features()` keeps partial
wave across packets exactly like Python: frames computed from accumulated
wave; leftover `wave[frames*hop:]` retained).
Mel filter: 8001→64, htk formula (970*log(1+z/2595)), triangular overlap
into rfft magnitudes^2. Filterbank dumped as golden `mel_filters.npy` (shape [161, 64] = n_freq×n_mels,
applied as power_spec @ fb) + `window_hann320.npy` — bit-for-bit; repro test
showed max|Δ|=0.0 vs `features_ru_short.npy`. Rust may load tables OR rebuild
from htk formula; table load is the parity-safe choice.

## Decode (greedy RNNT with joint window — mirror `RNNTDecoding.decode`)

state: previous token (blank=1024 init None), LSTM h/c [1,B,320]×2, prediction
[1,1,320], frame_offset, token list, published string.
per encoder-step (k frames): window=8 (joint supports dynamic frames):
```
while active:
  prediction missing → decoder.run(blank-or-last, h, c) → dec, h', c'
  frames = clamp(pos+[0..8), T-1); features = enc[frames] [n,8,768]
  joint.run(features^T, pred^T) → [n,8,1,1025] argmax
  first non-blank in row within (limit-pos):
     none → pos += count; repeat=0
     delta → pos += delta; emit token; repeat++; prev=token;
             h,c = prediction_hidden; prediction=None
     repeats ≥ 10 → pos+=1, repeat=0
```
max_symbols_per_step=10; blank_id=1024; on token emit re-predict next iter.
Text = SP-decode(tokens) of **all** tokens (published = decode(full); delta =
text[len(published):], trailing U+FFFD stripped on partials — as Python).

## Tokenizer

pieces tables dumped (`tokenizer_e2e.json`, 1024 pieces, **0 byte-escapes**,
unk='<unk>', no bos/eos): decode(tokens) = join(pieces)[▁→space] with SP
whitespace rules: Python sp.Model.DecodeIDs — Rust: since no byte tokens,
`pieces.join("").replace("▁", " ").strip()` ≈ identical except leading-space;
verify against `parity_pieces.json` (G2). Keep spm .model loading as fallback
if mismatch found.

## Session/state management

- All states f32; init zeros of manifest shapes (streaming.json).
- `position`, `cache_valid` i64 [1]; reset per new session (sid) — mirrors
  `reset_state()`.
- io: `ort` Session with intra_op threads 8 (CPU); CUDA EP probe only if
  built with `--features cuda` (off for v0.2.0 per D-016).
- VAD model 8.1 MB loads at boot; ASR graphs lazily per session start? No —
  load stream_step once at boot (mmap, ~1 GB RSS); boot-to-armed < 3 s goal.

## Bus & config

Same NDJSON protocol (D-002): sys.status{model:"v4_rnnt-onnx"}, ctl.config
ctx_ms (re-inits chunk size only; context_frames input), head, session ops.
`--wav/--speed/--auto-ctl` flags kept for test parity (m1_check drives the
Rust worker unchanged).

## Parity gates

G1 frontend vectors; G2 packet-by-packet vs parity_pieces.json (exact
string); G3 cadence ≥4 Hz CPU; G4 m1_check 21/21 against rust worker with
`BIVOX_WORKER=core/target/release/asr-worker` (supervisor spawn flag
`worker.backend = "rust"`).

## Crate layout

`asr-rs/`: main.rs (loop/flags/bus client reusing bivox lib? no — standalone:
tiny ndjson writer), mel.rs, frontend.rs (sp piece table), graphs.rs (session
mgmt + states), rnnt.rs, vad.rs, endpoint.rs (reuse constants). Deps: ort,
ort-device? no. rustfft, cpal (portaudio backend) or rodio+noise; use cpal.
serde/serde_json for bus.

## Bench (ort 2.0.0-rc.10, CPU, 32-core Ryzen, 2026-11-30)
- load full streaming set (4 sessions): **2.5 s** → boot-to-armed <3 s feasible
- stream_step (encoder, ctx 320, 8 frames): **44.7 ms** per 320 ms audio → RTF 0.14
- e2e decoder 0.07 ms; joint 0.12 ms per call (window=8)
- API notes: `Session::builder()?.with_intra_threads(n)?.commit_from_file()`;
  inputs `ort::inputs![...]` (no `.into()` on Tensor), dynamic lists via
  `Vec<(String, Value)>`; `Value` NOT Clone — extract tensor and rebuild;
  shapes: `&Shape` → `.to_vec()`; session fields `inputs/outputs` (not methods).
- VAD probs: `sigmoid(logits)`, step = hop(160)×subsampling(4) = 640 samples = 40 ms.
