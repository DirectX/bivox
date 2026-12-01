"""BiVox M1 worker: (mic | wav) -> GigaAM VAD + v4_rnnt streaming -> NDJSON bus.

Session/event semantics (README §4.1, D-009):
  ctl.session start -> reset stream, state=listening
  while active: vad.speech per block; asr.partial when text grows
  VAD silence >= endpoint_ms (with speech history) -> asr.final{reason:endpoint}, state=ended
  ctl.session stop  -> flush tail -> asr.final{reason:stop} (or cancelled{misfire})
  ctl.session cancel-> asr.final{cancelled:true,reason:cancel}

Run: python -m bivox_asr.worker [--wav F --speed 1 --auto-ctl --out f.jsonl]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import queue
import sys
import time
import uuid
from pathlib import Path

import numpy as np
import soundfile as sf
import torch

import gigaam

from . import protocol as P

SR = 16000


class BusServer:
    def __init__(self, path, on_ctl=None):
        self.path = path
        self.writers = set()
        self.on_ctl = on_ctl or (lambda msg: None)
        self.log = None  # optional jsonl sink

    async def start(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            self.path.unlink()
        self.server = await asyncio.start_unix_server(self._conn, path=str(self.path))
        os.chmod(self.path, 0o600)

    async def _conn(self, reader, writer):
        self.writers.add(writer)
        try:
            while True:
                data = await reader.readline()
                if not data:
                    break
                msg = P.parse(data)
                if msg:
                    self.on_ctl(msg)
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            self.writers.discard(writer)
            writer.close()

    def publish(self, obj: dict):
        if self.log:
            self.log.write(json.dumps(obj, ensure_ascii=False) + "\n")
        raw = P.line(obj)
        for w in list(self.writers):
            try:
                w.write(raw)
            except Exception:
                self.writers.discard(w)

    async def stop(self):
        self.server.close()
        if self.path.exists():
            self.path.unlink()


def ts(now0: float) -> float:
    return round(time.monotonic() - now0, 3)


class Worker:
    def __init__(self, a):
        self.a = a
        dev = "cpu" if a.cpu else a.device
        print(f"loading v4_rnnt(streaming ctx={a.ctx}ms) on {dev} …", flush=True)
        self.asr = gigaam.load_model(
            "v4_rnnt", streaming=True, future_context_ms=a.ctx, device=dev
        )
        print("loading vad …", flush=True)
        self.vad = gigaam.load_model("vad", device=dev)
        self.head = "e2e"
        self.now0 = time.monotonic()
        self.state = "idle"
        self.sid = None
        self.buf = np.zeros(0, dtype="float32")
        self.vad_hist = np.zeros(0, dtype="float32")
        self.vad_win = int(self.a.vad_win_s * SR)
        self.voiced_now = False
        self.last_text = ""
        self.had_speech = False
        self.last_voiced = 0.0
        self.t_start = 0.0
        self.n_partial = 0
        self.device = dev

    # ---- session FSM -------------------------------------------------
    def start(self):
        self.asr.reset_state()
        self.buf = np.zeros(0, dtype="float32")
        self.vad_hist = np.zeros(0, dtype="float32")
        self.voiced_now = False
        self.sid = uuid.uuid4().hex[:8]
        self.state = "listening"
        self.last_text = ""
        self.had_speech = False
        self.n_partial = 0
        self.t_start = time.monotonic()
        self.status()

    def finalize(self, reason: str):
        # drain any sub-block remainder so its words reach the decoder
        if len(self.buf) >= int(0.02 * SR):
            try:
                part = self.asr.transcribe_partial(
                    torch.from_numpy(np.ascontiguousarray(self.buf)))
                piece = part[self.head].text
                if piece:
                    self.last_text += piece
            except Exception:
                pass
            self.buf = np.zeros(0, dtype="float32")
        tail = self.asr.flush()[self.head].text or ""
        text = self.last_text + tail
        self.pub(P.m("asr.final", sid=self.sid, ts=ts(self.now0), text=text,
                     reason=reason, n_partial=self.n_partial))
        self.state = "ended"
        self.status()

    def cancel(self, reason="cancel"):
        try:
            self.asr.flush()
        except Exception:
            pass
        self.pub(P.m("asr.final", sid=self.sid, ts=ts(self.now0), text="",
                     cancelled=True, reason=reason))
        self.state = "ended"
        self.status()

    def stop(self):
        if self.state in ("listening", "speaking"):
            if self.had_speech:
                self.finalize("stop")
            else:
                self.cancel("misfire")

    def status(self, extra=None):
        msg = P.m("sys.status", state=self.state, ready=True, device=self.device,
                  model="v4_rnnt", ctx_ms=self.asr.future_context_ms,
                  vad_thresh=self.a.vad_thresh, endpoint_ms=self.a.endpoint_ms,
                  pid=os.getpid(), ts=ts(self.now0))
        if extra:
            msg.update(extra)
        self.pub(msg)

    def ctl(self, msg: dict):
        t = msg.get("t")
        if t == "ctl.session":
            op = msg.get("op")
            {"start": self.start, "stop": self.stop, "cancel": self.cancel}.get(op, lambda: None)()
        elif t == "ctl.config":
            if (v := msg.get("ctx_ms")) is not None:
                self.asr.set_future_context_ms(int(v))
            if (v := msg.get("head")) in ("e2e", "raw"):
                self.head = v
            self.status(extra={"updated": True})
        elif t == "sys.ping":
            self.status(extra={"pong": True})

    # ---- audio path ---------------------------------------------------
    def feed(self, pcm: np.ndarray):
        """pcm float32 mono 16k, any length; processes VAD-sized blocks."""
        self.buf = np.concatenate([self.buf, pcm])
        step = int(self.a.vad_block_ms / 1000 * SR)
        while len(self.buf) >= step:
            blk, self.buf = self.buf[:step], self.buf[step:]
            self._block(blk)

    def _block(self, blk: np.ndarray):
        now = time.monotonic()
        # sliding-window VAD: model was trained on long contexts; per-block
        # probs on 160 ms fragments are borderline for real mic audio and
        # caused premature endpoints. Use last 2 s, take the tail frames.
        self.vad_hist = np.concatenate([self.vad_hist, blk])[-self.vad_win:]
        probs = self.vad.speech_probs(
            torch.from_numpy(np.ascontiguousarray(self.vad_hist))
        )
        probs = np.asarray(probs.cpu() if hasattr(probs, "cpu") else probs).ravel()
        tail = probs[-4:] if probs.size else np.array([0.0])
        p = float(tail.max())
        # hysteresis: easier to stay voiced than to become voiced
        thresh = self.a.vad_thresh if not self.voiced_now else self.a.vad_thresh_lo
        voiced = p > thresh
        if self.state not in ("listening", "speaking"):
            return
        self.pub(P.m("vad.speech", sid=self.sid, ts=ts(self.now0),
                     active=voiced, prob=round(p, 3)))
        if voiced:
            self.voiced_now = True
            self.last_voiced = now
            if not self.had_speech:
                self.had_speech = True
                self.state = "speaking"
                self.status()
        elif self.had_speech and (now - self.last_voiced) >= self.a.endpoint_ms / 1000:
            self.finalize("endpoint")
            return
        part = self.asr.transcribe_partial(
            torch.from_numpy(np.ascontiguousarray(blk))
        )
        piece = part[self.head].text
        if piece:
            self.last_text += piece  # per-packet deltas; cumulative is monotone
            self.n_partial += 1
            self.pub(P.m("asr.partial", sid=self.sid, ts=ts(self.now0),
                         text=self.last_text, head=self.head, final=False))

    # ---- sources ------------------------------------------------------
    def pub(self, msg):
        raise RuntimeError("bus not attached")

    async def run_mic(self, stop: asyncio.Event):
        import sounddevice as sd

        q: queue.Queue = queue.Queue()

        def cb(indata, frames, t, status):  # PortAudio thread
            q.put(indata[:, 0].copy())

        with sd.InputStream(samplerate=SR, channels=1, dtype="float32",
                            blocksize=int(0.02 * SR), device=self.a.input,
                            callback=cb):
            self.status(extra={"source": "mic"})
            while not stop.is_set():
                drained = []
                while not q.empty():
                    drained.append(q.get_nowait())
                if drained:
                    self.feed(np.concatenate(drained))
                await asyncio.sleep(0.01)

    async def run_wav(self, stop: asyncio.Event):
        x, sr = sf.read(self.a.wav, dtype="float32", always_2d=True)
        x = x.mean(axis=1)
        if sr != SR:
            raise SystemExit(f"wav must be {SR} Hz, got {sr}")
        step = int(self.a.vad_block_ms / 1000 * SR)
        dur = len(x) / SR
        if self.a.auto_ctl:
            await asyncio.sleep(0.3 / self.a.speed)
            self.start()
        clock0 = time.monotonic()
        i = 0
        while i < len(x) and not stop.is_set():
            target = clock0 + (i / SR) / self.a.speed
            await asyncio.sleep(max(0.0, target - time.monotonic()))
            self.feed(x[i:i + step])
            i += step
        if self.state in ("listening", "speaking"):
            self.stop()
        self.status(extra={"source": "wav", "replay_done": True, "dur_s": round(dur, 2)})


async def amain(a):
    Path(a.out).parent.mkdir(parents=True, exist_ok=True) if a.out else None
    log = open(a.out, "w") if a.out else None
    bus = BusServer(P.sock_path(), on_ctl=None)
    w = Worker(a)
    w.pub = lambda msg: (bus.publish(msg), (log.flush() if log else None))
    bus.on_ctl = w.ctl
    await bus.start()
    w.status(extra={"boot": True})
    stop = asyncio.Event()
    if a.wav:
        await w.run_wav(stop)
        await asyncio.sleep(0.2)
        if a.exit_after:
            await asyncio.sleep(a.exit_after)
    else:
        try:
            await w.run_mic(stop)
        except KeyboardInterrupt:
            pass
        except Exception as e:
            print(f"mic failed: {type(e).__name__}: {e}", file=sys.stderr)
    await bus.stop()
    if log:
        log.close()


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--wav", help="replay file (16k mono wav), simulated clock")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--auto-ctl", action="store_true",
                    help="with --wav: auto start session at 0.3s, stop at EOF")
    ap.add_argument("--exit-after", type=float, default=0.0,
                    help="with --wav: exit N seconds after replay done")
    ap.add_argument("--device", default="cuda:0")
    ap.add_argument("--cpu", action="store_true")
    ap.add_argument("--ctx", type=int, default=320, choices=(160, 320, 640))
    ap.add_argument("--vad-block-ms", type=int, default=160)
    ap.add_argument("--vad-thresh", type=float, default=0.5)
    ap.add_argument("--vad-thresh-lo", type=float, default=0.35,
                    help="hysteresis low threshold to stay voiced")
    ap.add_argument("--vad-win-s", type=float, default=2.0,
                    help="sliding VAD context window seconds")
    ap.add_argument("--endpoint-ms", type=int, default=600)
    ap.add_argument("--input", default=None, help="PortAudio input device index")
    ap.add_argument("--models", default=None,
                    help="ONNX dir (rust worker); ignored — torch loads from HF cache")
    ap.add_argument("--out", help="jsonl log of all published messages")
    asyncio.run(amain(ap.parse_args()))


if __name__ == "__main__":
    main()
