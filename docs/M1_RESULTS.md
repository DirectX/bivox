# BiVox M1 results — 2026-11-29 12:49:42

Deterministic check suite: `PYTHONPATH=asr python tools/m1_check.py`
(workers under `--speed 4` replay + live-mic probe; fixtures in `samples/`).

## Verdict: 21/21 PASS

| Area | Result |
| --- | --- |
| Bus (NDJSON unix socket) | publish/subscribe, ctl.session via socket, ctl.config head switch, ping/pong — all pass |
| Partial cadence | **11.8–12.7 Hz**, gap p95 **164 ms** (exit req ≥4 Hz) — worker feeds 160 ms blocks under 320 ms future-context |
| Partial stability | **monotonic-prefix invariant holds** (cumulative deltas) — foundation for §5 patching |
| D-009 auto endpoint | `asr.final{reason:endpoint}` **501 ms** after last voiced block (limit 450+slack), before EOF |
| Hold-mode stop | `ctl.session stop` → flush tail → `asr.final{reason:stop}` |
| Misfire | speechless session → `cancelled, reason:misfire` |
| ctl.config | `head: raw` applied mid-session (partials flip to raw head) |
| Live mic | PortAudio(default/PipeWire) capture boots; idle → no spurious finals; ping/pong over bus |

## Evidence (finals)

- A mixed ru→en: ``
- B ru (stop path): ``

## Findings / notes

- `GigaAMStreaming.transcribe_partial` returns **per-packet delta pieces**
  (README prints them with `end=""`); worker accumulates → bus carries
  cumulative text. Patch design unaffected (prefix-stable by construction).
- Streaming e2e differs from offline on 2 tokens here (`Ничьих,` comma,
  `надеждой` vs `надежды`) — greedy streaming vs offline beam. Keeping
  streaming-consistent text by default is *better for the patcher* (final
  never rewrites displayed text); an optional `rescore=true` offline pass
  over the session audio is a documented M5 polish (offline RTF 0.012 makes
  it nearly free).
- Session start/stop semantics verified for both auto (D-009) and hold;
  mode policy itself lives in core (M2/M4).

## Artifacts

- `asr/bivox_asr/{protocol,worker,ctl}.py` — worker + bivox-ctl
- `tools/m1_check.py` — exit-criteria suite (CI-able, no real mic needed except probe F)
- `runs/*.jsonl` — raw message logs (gitignored)
- fixtures: `samples/{mixed_tail_silence,blank_6s}.wav`
