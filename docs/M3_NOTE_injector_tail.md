# Note (user-reported): injector exits slightly before last-sentence tail lands

## Diagnosis (two stacked causes, both plausible from the observed trace)
1. **Worker-side tail loss (primary):** endpoint fires 600 ms after last
   voiced block, but `feed()` only processes complete 160 ms blocks — leftover
   sub-block audio (≤159 ms, often the final syllable) sat in `self.buf` and
   `flush()` does not drain it; ASR had also never seen those samples.
2. **Injector-side exit race (secondary):** GTK4 a11y readback lags inserts
   (prefix-lag, proven in E2E: 31/49 lag records). On `asr.final` the injector
   patched and printed stats *immediately*; if the app process hadn't settled
   its a11y cache, the displayed buffer looked short by the suffix right at
   exit.

## Mitigations applied (2026-11-29, both verified)
- worker `finalize()`: drains remaining buffer into the decoder before flush
  (M1 suite: 21/21 still PASS).
- injector: after final, waits up to 1 s for readback to settle; prints
  `verified` or `MISMATCH got_len/want_len` (E2E: 8/8 PASS, "final == editor
  content (verified)").

## Status
Considered fixed pending long live sessions; if a MISMATCH tag ever prints,
file as real bug (tail truncation is exactly what the M3 replayer suite is
being built to reproduce deterministically).
