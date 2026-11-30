#!/usr/bin/env python3
"""M5 full-chain stress: core (config) + worker + auto-spawned patcher,
replaying mixed ru→en fixtures K times into gnome-text-editor.

Asserts per pass: endpoint commit appears AND editor buffer endswith the
committed tail (verified path end-to-end without manual injector).

python3 tools/stress_test.py [--passes 10] [--app gnome-text-editor]
Run with SYSTEM python3. Core must be stopped (this starts its own).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atspi_inject import find_app, find_editable  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "core/target/debug"


def commits():
    p = ROOT / "runs/commits.jsonl"
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--passes", type=int, default=10)
    ap.add_argument("--app", default="gnome-text-editor")
    a = ap.parse_args()

    subprocess.run([str(BIN / "bivox-ctl"), "quit"], capture_output=True)
    time.sleep(0.6)
    subprocess.run(["pkill", "-x", "gnome-text-edit"], capture_output=True)
    subprocess.run(["pkill", "-f", "[b]ivox_asr[.]worker"], capture_output=True)
    subprocess.run(["pkill", "-f", "[a]tspi_inject"], capture_output=True)
    time.sleep(0.5)
    (ROOT / "runs/commits.jsonl").unlink(missing_ok=True)
    for sock in Path(f"/run/user/{subprocess.os.getuid()}/bivox").glob("*.sock"):
        sock.unlink(missing_ok=True)

    subprocess.Popen(["setsid", "gnome-text-editor", "--new-window"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    app = None
    for _ in range(80):
        app = find_app(a.app)
        if app:
            break
        time.sleep(0.25)
    assert app and find_editable(app), "editor not ready on a11y bus"

    # config with autostart patcher
    cfg = ROOT / "config.toml"
    text = cfg.read_text().replace('autostart_patcher = ""',
                                   f'autostart_patcher = "{a.app}"')
    tmp = ROOT / "runs/stress_config.toml"
    tmp.write_text(text)

    core = subprocess.Popen(
        [str(BIN / "bivox-core"), "--config", str(tmp), "--worker-extra",
         "--wav", "samples/mixed_tail_silence.wav", "--speed", "1",
         "--auto-ctl", "--exit-after", "0.4", "--endpoint-ms", "2000"],
        cwd=ROOT, stdout=open(ROOT / "runs/stress_core.out", "w"),
        stderr=subprocess.STDOUT)
    time.sleep(12)

    results, fails = [], 0
    for k in range(a.passes):
        base = len(commits())
        ok = False
        for _ in range(240):  # up to 60s per pass (replay loop + reloads)
            time.sleep(0.25)
            cs = commits()
            if len(cs) > base:
                c = cs[-1]
                buf = ""
                acc = find_editable(find_app(a.app) or app)
                if acc:
                    try:
                        buf = acc.queryText().getText(0, -1)
                    except Exception:
                        pass
                ok = (c.get("reason") == "endpoint"
                      and len(c.get("text", "")) > 40
                      and c["text"][-30:] in buf)
                break
        results.append(ok)
        fails += (not ok)
        print(f"pass {k+1}/{a.passes}: {'ok' if ok else 'FAIL'}")

    subprocess.run([str(BIN / "bivox-ctl"), "quit"], capture_output=True)
    time.sleep(1)
    core.kill()
    subprocess.run(["pkill", "-f", "[a]tspi_inject"], capture_output=True)
    subprocess.run(["pkill", "-x", "gnome-text-edit"], capture_output=True)
    print(f"\n=== stress: {a.passes - fails}/{a.passes} passes OK ===")
    sys.exit(0 if fails == 0 else 1)


if __name__ == "__main__":
    main()
