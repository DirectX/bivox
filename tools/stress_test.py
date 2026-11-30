#!/usr/bin/env python3
"""M5 full-chain stress: core (config: autostart_patcher) + worker + auto-
spawned patcher, replaying the mixed ru→en fixture K passes into a fresh
gnome-text-editor document.

Hard assertions per pass:
  * core log shows 'patcher spawned'
  * new commit with reason=endpoint, len>40
  * editor buffer: unique MARKER line still first (nothing destroyed) AND
    commit tail present AFTER it (append anchor works)  => real injection
Run: SYSTEM python3. Kills any running bivox stack first.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atspi_inject import find_app, find_editable  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "core/target/debug"


def ctl(*args):
    return subprocess.run([str(BIN / "bivox-ctl"), *args],
                          capture_output=True, text=True)


def commits():
    p = ROOT / "runs/commits.jsonl"
    if not p.exists():
        return []
    out = []
    for l in p.read_text(errors="replace").splitlines():
        try:
            out.append(json.loads(l))
        except ValueError:
            pass
    return out


def read_buffer(app_spec):
    app = find_app(app_spec)
    if not app:
        return ""
    acc = find_editable(app)
    if not acc:
        return ""
    try:
        return acc.queryText().getText(0, -1)
    except Exception:
        return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--passes", type=int, default=8)
    ap.add_argument("--app", default="gnome-text-editor")
    a = ap.parse_args()

    # ---- stack reset
    ctl("quit")
    time.sleep(0.8)
    for pat in ("bivox-core",):
        subprocess.run(["pkill", "-x", pat], capture_output=True)
    subprocess.run(["pkill", "-f", "[b]ivox_asr[.]worker"], capture_output=True)
    subprocess.run(["pkill", "-f", "[a]tspi_inject"], capture_output=True)
    subprocess.run(["pkill", "-x", "gnome-text-edit"], capture_output=True)
    time.sleep(0.6)
    (ROOT / "runs/commits.jsonl").unlink(missing_ok=True)
    for sock in Path(f"/run/user/{__import__('os').getuid()}/bivox").glob("*.sock"):
        sock.unlink(missing_ok=True)

    # ---- fresh document with unique marker
    # wipe draft-restore state: editor otherwise reopens accumulated drafts
    subprocess.run(["rm", "-rf",
                    str(Path.home() / ".local/share/org.gnome.TextEditor/drafts")],
                   capture_output=True)
    marker = f"M5-STRESS-{int(time.time())}-MARKER\n"
    doc = Path("/tmp/bivox_stress_doc.txt")
    doc.write_text(marker)
    subprocess.Popen(["setsid", "gnome-text-editor", str(doc)],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    app = None
    for _ in range(80):
        app = find_app(a.app)
        if app and find_editable(app):
            break
        time.sleep(0.25)
    assert app and find_editable(app), "editor/editable not ready"

    # ---- config: force autostart_patcher = target app
    cfg = re.sub(r'autostart_patcher\s*=\s*"[^"]*"',
                 f'autostart_patcher = "{a.app}"',
                 (ROOT / "config.toml").read_text())
    if os.environ.get("BIVOX_RS_BACKEND"):
        cfg += "\n[core]\nworker_backend = \"rust\"\n"
    tmp = ROOT / "runs/stress_config.toml"
    tmp.write_text(cfg)
    assert f'"{a.app}"' in tmp.read_text(), "config rewrite failed"

    core = subprocess.Popen(
        [str(BIN / "bivox-core"), "--config", str(tmp), "--worker-extra",
         "--wav", "samples/mixed_tail_silence.wav", "--speed", "1",
         "--auto-ctl", "--exit-after", "0.4", "--endpoint-ms", "2000"],
        cwd=ROOT, stdout=open(ROOT / "runs/stress_core.out", "w"),
        stderr=subprocess.STDOUT)
    time.sleep(12)

    corelog = ROOT / "runs/stress_core.out"
    # ---- assert the patcher really spawned (product path under test)
    spawned = any("patcher spawned" in l for l in corelog.read_text().splitlines())
    for _ in range(30):
        if spawned:
            break
        time.sleep(0.5)
        spawned = "patcher spawned" in corelog.read_text()
    print(f"patcher spawn observed: {spawned}")
    assert spawned, "auto-patcher never spawned — wiring bug"

    fails = 0
    for k in range(a.passes):
        base = len(commits())
        ok = False
        for _ in range(200):  # ≤50 s per pass incl. worker reload
            time.sleep(0.25)
            cs = commits()
            if len(cs) > base:
                c = cs[-1]
                txt = c.get("text", "")
                buf = read_buffer(a.app)
                idx_marker = buf.find(marker.strip())
                idx_tail = buf.find(txt[-30:])
                # k-th pass => tail occurs exactly k times (grows by one:
                # append works; no doubling; earlier passes intact)
                tails = buf.count(txt[-30:])
                ok = (c.get("reason") == "endpoint"
                      and len(txt) > 40
                      and idx_marker == 0
                      and idx_tail > 0
                      and tails == k + 1)
                break
        print(f"pass {k + 1}/{a.passes}: {'ok' if ok else 'FAIL'}"
              + ("" if ok else f" (tails={tails} marker={idx_marker} tail={idx_tail})"))
        fails += (not ok)

    ctl("quit")
    time.sleep(1.2)
    if core.poll() is None:
        core.kill()
    for pat in ([BIN / "bivox-core"],):
        subprocess.run(["pkill", "-x", "bivox-core"], capture_output=True)
    subprocess.run(["pkill", "-f", "[a]tspi_inject"], capture_output=True)
    subprocess.run(["pkill", "-f", "[b]ivox_asr[.]worker"], capture_output=True)
    subprocess.run(["pkill", "-x", "gnome-text-edit"], capture_output=True)
    n = a.passes - fails
    print(f"\n=== stress: {n}/{a.passes} passes OK ===")
    sys.exit(0 if fails == 0 else 1)


if __name__ == "__main__":
    main()
