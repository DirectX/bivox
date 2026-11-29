"""bivox-ctl: watch/print the bus, drive sessions.

  python -m bivox_asr.ctl watch
  python -m bivox_asr.ctl start|stop|cancel
  python -m bivox_asr.ctl status
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time

from . import protocol as P


async def read_loop(sock, stats):
    reader, writer = await asyncio.open_unix_connection(str(sock))
    partial_at = stats.setdefault("partial_ts", [])
    last_state = None
    try:
        while True:
            line = await reader.readline()
            if not line:
                print("\n[bus closed]")
                break
            msg = P.parse(line)
            if not msg:
                continue
            t = msg["t"]
            if t == "sys.status":
                st = msg.get("state")
                if st != last_state:
                    print(f"\n● {st}" + (" [boot]" if msg.get("boot") else ""))
                    last_state = st
                if msg.get("pong"):
                    print(f"  pong: {msg}")
            elif t == "asr.partial":
                partial_at.append(msg["ts"])
                txt = msg["text"]
                if len(txt) > 90:
                    txt = "…" + txt[-89:]
                sys.stdout.write(f"\r\033[2K▍ {txt}")
                sys.stdout.flush()
            elif t == "asr.final":
                print(f"\r\033[2K✔ final [{msg.get('reason')}] {msg.get('text','')!r}")
            elif t == "vad.speech" and msg.get("active"):
                sys.stdout.write("·")
                sys.stdout.flush()
    finally:
        writer.close()


def report(stats, t0):
    pts = sorted(stats.get("partial_ts", []))
    gaps = [b - a for a, b in zip(pts, pts[1:])]
    print(f"\n--- stats: partials={len(pts)}"
          + (f" cadence={len(gaps)/(pts[-1]-pts[0]):.1f}Hz"
             f" gap_p95={sorted(gaps)[int(0.95*len(gaps))]*1000:.0f}ms"
             if len(gaps) > 3 else "")
          + f" watch_s={time.monotonic()-t0:.1f}")


async def send(op: str):
    reader, writer = await asyncio.open_unix_connection(str(P.sock_path()))
    if op == "status":
        writer.write(P.line(P.m("sys.ping")))
    else:
        writer.write(P.line(P.m("ctl.session", op=op)))
    await writer.drain()
    if op == "status":
        line = await asyncio.wait_for(reader.readline(), timeout=2)
        print(line.decode().strip())
    await asyncio.sleep(0.05)
    writer.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("watch", "start", "stop", "cancel", "status"))
    a = ap.parse_args()
    if a.cmd == "watch":
        stats, t0 = {}, time.monotonic()
        try:
            asyncio.run(read_loop(P.sock_path(), stats))
        except KeyboardInterrupt:
            pass
        finally:
            report(stats, t0)
    else:
        asyncio.run(send(a.cmd))


if __name__ == "__main__":
    main()
