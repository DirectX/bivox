# BiVox M6.1 results — all-Rust ONNX worker (2026-11-30 21:28:29)

## Verdict: gates G1–G4 PASS; conda/torch no longer needed at runtime

| Gate | Result |
| --- | --- |
| G1 frontend parity | max\|Δ\| 4e-4 vs golden — **log-domain f32 noise of the reference itself** (values ≈ −14, rel err 3e-5 = f32 FFT); downstream gate G2 proves end-to-end equality; Rust uses f64 accumulation + golden filter/window tables (bit-identical inputs) |
| G2 text parity | **3/3 fixtures exact** (ru/en/mixed, incl. final '.'), partials monotonic, ≥7.5 Hz |
| G3 cadence | encoder step 45 ms / 320 ms audio on **CPU** (RTF 0.14); partial cadence ≥4 Hz |
| G4 protocol regression | m1_check **21/21** vs Rust worker (`BIVOX_WORKER_CMD`), E2E editor **8/8**, full-chain stress **3/3** through core (`worker_backend=rust`), M2 **9/9** unchanged |

## What was built (asr-rs/, ~67 MB debug / release stripped)
- `main.rs` — bus server (NDJSON), session FSM mirror, `pw-record` mic / wav
  replay (real fmt-chunk parsing: s16/f32), endpoint/misfire/stop semantics
- `mel.rs` — log-mel frontend (loaded golden tables, f64 accum)
- `stream.rs` — streaming state machine: 4 frontend states + 54 encoder
  caches **with dynamic shapes** (output-shape → next input), dual-head greedy
  RNNT (window=8, clamp to total−1, max_symbols=10, blank=1024), SP pieces
  decode (no byte-escapes), **real (unpadded) frames in feature_lengths** ←
  the single detail that fixed the last-token parity
- `vad.rs`, `bus.rs`, `model.rs`
- core: `worker_backend = "rust"|"python"`, spawns asr-rs binary; adopts
  worker-initiated sessions on `listening` **or first partial** (fixes
  connect race: Rust boots in 2.6 s vs 9 s for torch)

## Hard-won facts (would have cost days without the parity gates)
1. `transcribe_partial` semantics: encoder gets PHYSICAL padded tensor but
   lengths = REAL rows; flush = single padded call (chunk boundaries of the
   32-frame blocks are part of attention!).
2. ort rc.10: Value not Clone; outputs borrow the session (copy→drop before
   re-borrow); named dynamic inputs via `Vec<(String,Value)>`; no `.into()`
   inside `inputs!` macro.
3. Greedy loop emits '.' from the zero-padded final block only when the
   real-length was passed correctly — one-token diffs = boundary bugs.

## Artifacts
- `tools/m6_g2_check.py` — parity gate (needs models/onnx/golden/stream_refs.json)
- `models/onnx/` — full/streaming/vad graphs (2.9 GB dir; release pkg ships
  streaming+vad+tokenizers+golden tables only ≈ 0.9 GB)
- m1_check/e2e_editor_test parameterized by BIVOX_WORKER_CMD
