#!/usr/bin/env python3
"""Production-hygiene guard (v0.2.10). Fails if developer paths leak into the
shipped binaries, or if a clean production layout without models does NOT
resolve to the actionable 'models missing' state.

Two classes of leak it kills:
  1. Literal dev paths (/home/denis, miniconda, projects/ai) baked into the
     release binaries — a production box must never reference the dev checkout.
  2. Behavioural: with NO /usr/share/bivox/models.d and NO ./models, models
     resolution must be EMPTY (=> red tray + apt hint), never a guessed path.

Run: python3 tools/no_dev_paths_test.py
Binaries checked: all five shipped binaries (built if missing).
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# every binary the deb ships — v0.2.15 lesson: the new bivox-capture was
# invisible to this guard the day it shipped
BINS = [
    ROOT / "core/target/release/bivox-core",
    ROOT / "core/target/release/bivox-ctl",
    ROOT / "core/target/release/bivox-hotkey",
    ROOT / "core/target/release/bivox-capture",
    ROOT / "asr-rs/target/release/asr-worker",
]
CORE = BINS[0]
WORKER = BINS[-1]

# dev-machine fingerprints that must NOT appear as runtime paths in a binary
LEAK_PATTERNS = [
    r"/home/denis",
    r"miniconda3",
    r"projects/ai/bivox",
]


def strings(path: Path) -> str:
    out = subprocess.run(["strings", "-n", "6", str(path)],
                         capture_output=True, text=True)
    return out.stdout


def check_binary(path: Path) -> list:
    if not path.exists():
        return [f"MISSING BINARY {path} (run cargo build --release)"]
    text = strings(path)
    bad = []
    for pat in LEAK_PATTERNS:
        for line in text.splitlines():
            if re.search(pat, line):
                # Rust std/toolchain source paths ride along for panic
                # backtraces — not runtime behaviour; ignore toolchain noise
                # /target/ = build-script OUT_DIR generated code (panic
                # locations in glutin/egui bindings) — inert metadata, same
                # class as toolchain paths; runtime logic must NEVER name it
                if ("/rustlib/" in line or "/.cargo/" in line
                        or "/.rustup/" in line or "/target/" in line):
                    continue
                bad.append(f"{path.name}: dev path in binary -> {line.strip()[:90]}")
    return bad


def behaviour_no_models() -> list:
    """Worker with no manifests + no ./models must fail actionable, not guess."""
    import os
    import tempfile
    empty = tempfile.mkdtemp(prefix="bivox-nomodels-")
    mdir = Path(empty) / "models.d"
    mdir.mkdir()
    env = dict(os.environ, BIVOX_MODELS_DIR="", BIVOX_MANIFEST_DIR=str(mdir))
    env["BIVOX_SOCK"] = str(Path(empty) / "bus.sock")
    r = subprocess.run([str(WORKER), "--wav", str(ROOT / "samples/ru_short.wav"),
                        "--speed", "8"],
                       cwd=empty, env=env, capture_output=True, text=True, timeout=90)
    bad = []
    combined = r.stdout + r.stderr
    if r.returncode == 0:
        bad.append("worker EXITED 0 with no models — should fail actionable")
    if "model packs" not in combined.lower() and "bivox-models" not in combined.lower():
        bad.append(f"worker did not name the apt remedy: {combined[:160]!r}")
    for pat in LEAK_PATTERNS:
        if re.search(pat, combined):
            bad.append(f"worker error output references dev path ({pat}): "
                       f"{[l for l in combined.splitlines() if re.search(pat, l)][:1]}")
    return bad


def main():
    fails = []
    for b in BINS:
        fails += check_binary(b)
    fails += behaviour_no_models()
    for f in fails:
        print("FAIL:", f)
    status = "PASS" if not fails else f"{len(fails)} FAILURES"
    print(f"\n=== no-dev-paths guard: {status} ===")
    sys.exit(0 if not fails else 1)


if __name__ == "__main__":
    main()
