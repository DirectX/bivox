# Fix: premature endpoint after ~5 s of continuous speech (user-reported)

## Symptom
Live mic: overlay received text for ~5 s then cleared while the user kept
talking without noticeable pauses.

## Root cause
`_block()` ran GigaAM VAD on **isolated 160 ms fragments**. The VAD Conformer
is designed for long context ("independent 10-second windows" in its
docstring); on real-mic audio (room noise, level variance, breaths) per-fragment
speech probabilities are borderline around the 0.5 threshold and dip below it
for a few consecutive blocks. With `endpoint_ms=450` those transient dips were
read as end-of-speech -> `asr.final{reason:endpoint}` -> session ended -> overlay
cleared, despite continuous speech. Studio fixtures (clean, loud) never
triggered it, so M1/M2 suites stayed green while live use failed.

## Fix (worker)
- **Sliding-window VAD**: score the last `--vad-win-s` (default **2.0 s**) of
  audio each block, take the max over the final 4 frames — matches the
  model's long-context training regime.
- **Hysteresis**: enter voiced at `--vad-thresh` (0.5), stay voiced until below
  `--vad-thresh-lo` (0.35) — kills borderline flutter.
- **endpoint default 450 -> 600 ms** — more tolerant of natural micro-gaps.
- State (`vad_hist`, `voiced_now`) reset on `start()`.

## Verification
- M1 deterministic suite: **21/21** (endpoint fires correctly on real silence,
  misfire/stop/cancel unaffected).
- `scripts/mic_test.sh --list` now lists **input** devices only (was printing
  all, outputs first).

## Files
`asr/bivox_asr/worker.py`, `scripts/mic_test.sh`
