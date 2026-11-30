#!/usr/bin/env python3
"""G2 gate: Rust asr-worker streaming text parity vs Python reference dumps.

python3 tools/m6_g2_check.py [fixture ...]   (default: all three)
Rust worker runs with --speed 8 --auto-ctl; finals compared normalized.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "asr-rs/target/debug/asr-worker"
REF = json.load(open(ROOT / "models/onnx/golden/stream_refs.json"))
FIX = {
    "ru_short": "samples/ru_short.wav",
    "en_1": "samples/en_1.wav",
    "mixed": "samples/mixed_ru_en.wav",
}
norm = lambda t: " ".join(t.split())


def run(key):
    if key not in FIX:
        print(f"unknown fixture {key}")
        return None
    sock = f"/tmp/bivox-g2-{key}.sock"
    out = f"/tmp/g2_{key}.jsonl"
    env = dict(os.environ, BIVOX_SOCK=sock)
    r = subprocess.run(
        [str(BIN), "--wav", FIX[key], "--speed", "8", "--auto-ctl",
         "--endpoint-ms", "2000", "--exit-after", "0.2", "--out", out],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=240)
    rows = [json.loads(l) for l in open(out)] if Path(out).exists() else []
    fin = [m for m in rows if m["t"] == "asr.final"]
    part = [m for m in rows if m["t"] == "asr.partial"]
    Path(sock).unlink(missing_ok=True)
    return fin, part, r


def main():
    keys = sys.argv[1:] or list(FIX)
    fails = 0
    for key in keys:
        got = run(key)
        if not got:
            fails += 1
            continue
        fin, part, r = got
        want = norm(REF[key]["full"])
        have = norm(fin[0]["text"]) if fin else ""
        mono = all(b["text"].startswith(a["text"]) for a, b in zip(part, part[1:]))
        ok = have == want and mono and len(part) >= 5
        print(f"{key}: {'PASS' if ok else 'FAIL'} "
              f"(partials={len(part)} mono={mono} len {len(have)}/{len(want)})")
        if not ok:
            fails += 1
            print("  want:", repr(want[-70:]))
            print("  have:", repr(have[-70:]))
    print(f"\n=== G2: {len(keys) - fails}/{len(keys)} fixtures PASS ===")
    sys.exit(0 if fails == 0 else 1)


if __name__ == "__main__":
    main()
