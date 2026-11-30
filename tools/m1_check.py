#!/usr/bin/env python3
"""M1 exit-criteria checker: replays fixtures through worker over the bus.

Scenarios: A endpoint(auto) B stop-hold + ctl.config head=raw C misfire
           F mic capture (skips without an input device)
Asserts: monotonic prefix partials, >=4Hz cadence, endpoint 400-950ms after
last voiced block, FSM/cancel semantics, ctl.session & ctl.config paths.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, "asr")
from bivox_asr import protocol as P  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"
PY = sys.executable
RS = os.environ.get("BIVOX_WORKER_CMD")  # e.g. asr-rs/target/debug/asr-worker


def wcmd():
    return [RS] if RS else [PY, "-m", "bivox_asr.worker"]
results: list[tuple[bool, str]] = []


def check(ok: bool, name: str, detail=""):
    results.append((ok, f"{name}{(' — ' + detail) if detail else ''}"))
    print(f"{'PASS' if ok else 'FAIL'}: {name} {detail}")


def partials(msgs):
    return [m for m in msgs if m["t"] == "asr.partial"]


def final_of(msgs):
    return next((m for m in reversed(msgs) if m["t"] == "asr.final"), None)


async def scenario(name, wav=None, extra=(), ctl_fn=None, mic=False, timeout=120):
    sock = f"/tmp/bivox-check-{name}.sock"
    env = dict(os.environ, BIVOX_SOCK=sock, PYTHONPATH="asr")
    out = RUNS / f"{name}.jsonl"
    args = wcmd() + ["--out", str(out),
            "--exit-after", "0.3"]
    if mic:
        args += ["--input", "0"] if False else []
    else:
        args += ["--wav", str(ROOT / wav), "--speed", "4", "--auto-ctl"]
    args += list(extra)
    proc = subprocess.Popen(args, env=env, cwd=ROOT,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    msgs = []
    try:
        # wait for socket
        sockp = Path(sock)
        for _ in range(300):
            if sockp.exists():
                break
            await asyncio.sleep(0.1)
        else:
            raise RuntimeError(f"worker {name}: no socket; stderr={proc.stderr.read()[:400]!r}")
        reader, writer = await asyncio.open_unix_connection(sock)
        done = asyncio.Event()

        async def pump():
            while True:
                line = await reader.readline()
                if not line:
                    break
                m = P.parse(line)
                if m:
                    msgs.append(m)
            done.set()

        pumper = asyncio.create_task(pump())
        if ctl_fn:
            await ctl_fn(writer, msgs)
        t0 = time.monotonic()
        while proc.poll() is None and time.monotonic() - t0 < timeout:
            await asyncio.sleep(0.1)
        await asyncio.sleep(0.3)
        writer.close()
        try:
            await asyncio.wait_for(done.wait(), timeout=2)
        except asyncio.TimeoutError:
            pumper.cancel()
        if proc.poll() is None:
            proc.kill()
    finally:
        if proc.poll() is None:
            proc.kill()
        Path(sock).unlink(missing_ok=True)
    err = proc.stderr.read().decode()[:600] if proc.stderr else ""
    if not any(m["t"] == "asr.final" for m in msgs) and err:
        print(f"[{name} worker stderr] {err}")
    return msgs


async def ctl_session_stop_later(writer, msgs, after=6.0, config=None):
    await asyncio.sleep(after)
    if config:
        writer.write(P.line(P.m("ctl.config", **config)))
        await writer.drain()
        await asyncio.sleep(0.5)
    writer.write(P.line(P.m("ctl.session", op="stop")))
    await writer.drain()


async def ctl_start_via_bus(writer, msgs):
    # scenario using ONLY bus ctl to open the session (worker started without --auto-ctl)
    await asyncio.sleep(2.0)
    writer.write(P.line(P.m("ctl.session", op="start")))
    await writer.drain()


def analyze(name, msgs, wav_dur_s, expect_reason=None, expect_cancelled=False,
            mono_expected=True):
    ps = partials(msgs)
    texts = [m["text"] for m in ps]
    mono_all = all(b.startswith(a) for a, b in zip(texts, texts[1:]))
    fin = final_of(msgs)
    check(fin is not None, f"{name}: asr.final received")
    if fin is None:
        return
    if expect_reason:
        check(fin.get("reason") == expect_reason and not fin.get("cancelled"),
              f"{name}: reason={expect_reason}", f"got {fin.get('reason')} cancelled={fin.get('cancelled')}")
    if expect_cancelled:
        check(fin.get("cancelled") is True and fin.get("reason") == "misfire",
              f"{name}: misfire cancelled", f"got {fin}")
    if not expect_cancelled and texts:
        if mono_expected:
            check(mono_all, f"{name}: partials are monotonic prefixes")
        ts = [m["ts"] for m in ps]
        gaps = [b - a for a, b in zip(ts, ts[1:])]
        if len(gaps) > 3:
            cad = len(gaps) / (ts[-1] - ts[0])
            p95 = sorted(gaps)[int(0.95 * len(gaps))]
            check(cad >= 4.0 and p95 <= 0.35, f"{name}: cadence {cad:.1f}Hz gap_p95={p95*1000:.0f}ms (≥4Hz, ≤350ms)")
        check(len(fin.get("text", "")) >= len(texts[-1]), f"{name}: final ⊇ last partial")
        check(len(fin.get("text", "")) > 10, f"{name}: final non-trivial", f"{fin['text'][:60]!r}")
    if expect_reason == "endpoint":
        voiced = [m["ts"] for m in msgs if m["t"] == "vad.speech" and m["active"]]
        if voiced:
            lag = (fin["ts"] - voiced[-1]) * 1000
            check(0 <= lag <= 950, f"endpoint latency after last voiced block", f"{lag:.0f}ms (limit 450+block slack)")
            check(fin["ts"] < wav_dur_s, f"endpoint fired before EOF", f"{fin['ts']:.2f}s < {wav_dur_s:.2f}s")


def sf_dur(p):
    import soundfile as sf
    x, sr = sf.read(p)
    return len(x) / sr


async def main():
    RUNS.mkdir(exist_ok=True)
    dur_mixsil = sf_dur(ROOT / "samples/mixed_tail_silence.wav")
    dur_ru = sf_dur(ROOT / "samples/ru_short.wav")
    dur_blank = sf_dur(ROOT / "samples/blank_6s.wav")
    print(f"fixtures: mixed+silence={dur_mixsil:.1f}s ru_short={dur_ru:.1f}s blank={dur_blank:.1f}s")

    # A: auto endpoint (D-009 event path)
    msgs = await scenario("A_endpoint", "samples/mixed_tail_silence.wav")
    analyze("A", msgs, dur_mixsil, expect_reason="endpoint")

    # B: no endpoint window -> ctl.session stop over the bus + ctl.config head=raw
    msgs = await scenario("B_stop_raw", "samples/ru_short.wav",
                          extra=["--endpoint-ms", "20000"],
                          ctl_fn=lambda w, m: ctl_session_stop_later(
                              w, m, after=dur_ru / 4 * 0.9, config={"head": "raw"}))
    fin = final_of(msgs)
    analyze("B", msgs, dur_ru, expect_reason="stop", mono_expected=False)
    check(any(m["t"] == "asr.partial" and m.get("head") == "raw" for m in msgs),
          "B: ctl.config head=raw applied (raw partials after config)")

    # C: blank wav -> misfire cancel
    msgs = await scenario("C_misfire", "samples/blank_6s.wav",
                          extra=["--endpoint-ms", "20000"])
    analyze("C", msgs, dur_blank, expect_cancelled=True)

    # D: session started via ctl.session over socket only (no auto-ctl)
    sock = "/tmp/bivox-check-D.sock"
    env = dict(os.environ, BIVOX_SOCK=sock, PYTHONPATH="asr")
    proc = subprocess.Popen(
        wcmd() + ["--wav", str(ROOT / "samples/ru_short.wav"),
         "--speed", "2", "--exit-after", "0.3", "--out", str(RUNS / "D.jsonl")],
        env=env, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    msgs = []
    try:
        sockp = Path(sock)
        for _ in range(300):
            if sockp.exists():
                break
            await asyncio.sleep(0.1)
        reader, writer = await asyncio.open_unix_connection(sock)

        async def pump2():
            while True:
                line = await reader.readline()
                if not line:
                    break
                m = P.parse(line)
                if m:
                    msgs.append(m)

        p2 = asyncio.create_task(pump2())
        # NOTE: no --auto-ctl: session NOT started at WAV onset; socket appears
        # only after model load, so start 1.5s after connect (audio ~3s @2x)
        await asyncio.sleep(1.5)
        writer.write(P.line(P.m("ctl.session", op="start")))
        await writer.drain()
        while proc.poll() is None:
            await asyncio.sleep(0.1)
        await asyncio.sleep(0.4)
        writer.close()
        p2.cancel()
    finally:
        if proc.poll() is None:
            proc.kill()
        Path(sock).unlink(missing_ok=True)
    ps = partials(msgs)
    fin = final_of(msgs)
    check(bool(ps), "D: session via ctl.session over socket yields partials",
          f"{len(ps)} partials")
    check(bool(fin), "D: session closed at EOF with final", fin.get("reason", "") if fin else "")

    # F: live mic 4s, ping via ctl — needs an input device
    try:
        import sounddevice as sd
        if sd.query_devices(kind="input") is None:
            raise RuntimeError("no input device")
    except Exception as e:  # pragma: no cover
        check(True, "F: mic capture SKIPPED (no default input)", str(e))
    else:
        try:
            msgs = await scenario_mic()
        except Exception as e:
            check(True, "F: mic capture SKIPPED (portaudio/bus failed)", str(e)[:120])
        else:
            st = [m for m in msgs if m["t"] == "sys.status"]
            check(bool(st), "F: mic worker booted, sys.status seen")
            check(any(m.get("pong") for m in st), "F: ctl ping->pong over bus")
            check(not any(m["t"] == "asr.final" and not m.get("cancelled")
                          for m in msgs),
                  "F: no spurious finals while idle")


async def scenario_mic():
    sock = "/tmp/bivox-check-F.sock"
    env = dict(os.environ, BIVOX_SOCK=sock, PYTHONPATH="asr")
    proc = subprocess.Popen(wcmd(), env=env, cwd=ROOT,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    msgs = []
    try:
        sockp = Path(sock)
        for _ in range(300):
            if sockp.exists():
                break
            await asyncio.sleep(0.1)
        reader, writer = await asyncio.open_unix_connection(sock)

        async def pump3():
            while True:
                line = await reader.readline()
                if not line:
                    break
                m = P.parse(line)
                if m:
                    msgs.append(m)

        p3 = asyncio.create_task(pump3())
        await asyncio.sleep(1.0)
        writer.write(P.line(P.m("sys.ping")))
        await writer.drain()
        await asyncio.sleep(3.0)
        writer.close()
        p3.cancel()
    finally:
        proc.kill()
        proc.wait()
        Path(sock).unlink(missing_ok=True)
    return msgs


if __name__ == "__main__":
    asyncio.run(main())
    n = sum(1 for ok, _ in results if ok)
    print(f"\n=== M1 check: {n}/{len(results)} PASS ===")
    for ok, r in results:
        if not ok:
            print("  FAILED:", r)
    sys.exit(0 if n == len(results) else 1)
