#!/usr/bin/env python3
"""M2 checks: Rust core <> python worker <> ctl end-to-end.

Scenarios:
  G  live demo: core + looped fixture worker; assert commits.jsonl grows with
     endpoint-reason entries containing both ru and en words
  H  no-spawn mode: ctl start with no worker -> state worker down
  I  kill -9 worker -> core marks down AND respawns it (supervisor)
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "core/target/debug"
# isolate the test runtime: the systemd bivox-core.service respawns within 2s
# and would race this test for the shared /run/user/UID/bivox sockets
RT = Path("/tmp/bivox-m2-runtime")
# sockets isolated in RT; core (no --config) logs/commits to <repo>/runs
RUNS = ROOT / "runs"
ENV = dict(os.environ, BIVOX_RUNTIME=str(RT), BIVOX_SOCK=str(RT / "bus.sock"))
RT.mkdir(parents=True, exist_ok=True)
results: list[tuple[bool, str]] = []
LOG = (RUNS / "m2_core.log").open("w")


def check(ok: bool, name: str, detail=""):
    results.append((bool(ok), f"{name}{(' — ' + detail) if detail else ''}"))
    print(f"{'PASS' if ok else 'FAIL'}: {name} {detail}")


def dev_python() -> str:
    """worker.python from the dev config.toml — D-023: nothing but the
    config file may carry machine-specific paths, tests included."""
    for line in (ROOT / "config.toml").read_text().splitlines():
        k, _, v = line.partition("=")
        if k.strip() == "python":
            return v.split("#")[0].strip().strip('"')
    return "/usr/bin/python3"


DEV_PY = dev_python()


def ctl(op: str, mode=None, timeout=3.0) -> dict:
    args = [str(BIN / "bivox-ctl"), op] + ([mode] if mode else [])
    out = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                         env=ENV)
    return json.loads(out.stdout.strip() or "{}")


def wait_state(want: str, timeout: float, every=0.2) -> dict:
    t0 = time.monotonic()
    last = {}
    while time.monotonic() - t0 < timeout:
        last = ctl("status")
        if last.get("state", {}).get("state") == want:
            return last
        time.sleep(every)
    return last


def kill_all():
    # systemd bivox-core.service respawns within 2s and races the test core
    # for sockets/workers (silent flake source) — stop units for the test
    # window; main() restores them in its final finally block
    subprocess.run(["systemctl", "--user", "stop",
                    "bivox-core", "bivox-hotkey"], capture_output=True)
    subprocess.run(["pkill", "-x", "bivox-core"], capture_output=True)
    subprocess.run(["pkill", "-f", "[b]ivox_asr.worker"], capture_output=True)
    subprocess.run(["pkill", "-f", "[a]sr-worke"], capture_output=True)
    time.sleep(0.4)


def commits() -> list[dict]:
    p = RUNS / "commits.jsonl"
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def main():
    RT.mkdir(parents=True, exist_ok=True)
    RUNS.mkdir(exist_ok=True)
    kill_all()
    (RUNS / "commits.jsonl").unlink(missing_ok=True)

    # ---------------- G: demo loop, live text + endpoint commits -----------
    core = subprocess.Popen([str(BIN / "bivox-core"), "--python", DEV_PY, "--worker-extra",
                             "--wav", "samples/mixed_tail_silence.wav",
                             "--speed", "1", "--auto-ctl", "--exit-after", "12", "--endpoint-ms", "2000"],
                            cwd=ROOT, stdout=LOG, stderr=subprocess.STDOUT,
                            env=ENV)
    try:
        # first endpoint commit at ~ (19/2 + 0.5 + model load ~8) / 1.5 slack
        # collect commits: endpointing may split long audio at natural pauses
        cs, union = [], ""
        for _ in range(200):  # up to ~100s (model load ~9s + replay ~20s)
            time.sleep(0.5)
            cs = commits()
            union = " ".join(c.get("text", "") for c in cs)
            if "Quilter" in union:
                break
        check(bool(cs), "G: commits appeared in runs/commits.jsonl",
              f"{len(cs)} commits")
        if cs:
            check(any(c.get("reason") == "endpoint" for c in cs),
                  "G: endpoint-reason commit present",
                  str([c.get("reason") for c in cs]))
            check(any(c >= "\u0410" and c <= "\u044f" for c in union) and
                  "Quilter" in union, "G: ru+en text committed across session",
                  repr(union[:70]))
        st = wait_state("idle", 14)
        # wire labels: idle/listening/transcribing/committed — accept any
        # post-session cycle state (looped fixture re-arms instantly; catching
        # bare "idle" was a timing lottery)
        check(st.get("state", {}).get("state") in
              ("idle", "listening", "transcribing", "committed", "speaking"),
              "G: FSM cycling (state=%s)" % st.get("state", {}).get("state"))
        check(st.get("state", {}).get("bus_alive") is True, "G: bus alive")

        # manual toggle from ctl mid-noise (should not crash; worker is busy in auto loop)
        r = ctl("toggle", "hold")
        time.sleep(1.0)
        r2 = ctl("cancel")
        check(r2.get("ok"), "G: ctl toggle/cancel accepted")

        # ---------------- I: kill -9 worker -> down + respawn --------------
        wp = subprocess.run(["pgrep", "-f", "bivox_asr[.]worker|asr-worke"],
                            capture_output=True, text=True)
        if not wp.stdout.strip():
            check(False, "I: worker was running before kill test",
                  "worker missing — check runs/worker.out + m2_core.log")
            raise SystemExit(1)
        wpid = int(wp.stdout.split()[0])
        os.kill(wpid, signal.SIGKILL)
        st = wait_state("worker down", 5)
        check(st.get("state", {}).get("state") == "worker down",
              "I: kill -9 worker -> state=worker down")
        st = wait_state("idle", 25)
        check(st.get("state", {}).get("state") != "worker down",
              "I: supervisor respawned worker (state=%s)" % st.get("state", {}).get("state"),
              f"restarts={st.get('state', {}).get('worker_restarts')}")
    finally:
        core.send_signal(signal.SIGINT)
        try:
            core.wait(timeout=5)
        except subprocess.TimeoutExpired:
            core.kill()
        kill_all()

    # ---------------- H: no-spawn, no worker ------------------------------
    core = subprocess.Popen([str(BIN / "bivox-core"), "--python", DEV_PY, "--no-spawn"],
                            cwd=ROOT, stdout=LOG, stderr=subprocess.STDOUT,
            env=ENV)
    try:
        time.sleep(1.5)
        ctl("start", "auto")
        st = ctl("status")
        check(st.get("state", {}).get("state") == "worker down",
              "H: ctl start with no worker -> worker down")
    finally:
        core.send_signal(signal.SIGINT)
        try:
            core.wait(timeout=5)
        except subprocess.TimeoutExpired:
            core.kill()
        kill_all()
        restore_services()

    n = sum(1 for ok, _ in results if ok)
    print(f"\n=== M2 check: {n}/{len(results)} PASS ===")
    for ok, r in results:
        if not ok:
            print("  FAILED:", r)
    sys.exit(0 if n == len(results) else 1)


def restore_services():
    subprocess.run(["systemctl", "--user", "restart",
                    "bivox-core", "bivox-hotkey"], capture_output=True)


if __name__ == "__main__":
    main()
