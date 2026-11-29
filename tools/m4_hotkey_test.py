#!/usr/bin/env python3
"""M4 hotkey chain test: uinput Right-Alt -> bivox-hotkey (evdev) -> core FSM.

Runs with SYSTEM python3 (needs python3-evdev). Assumes /dev/uinput + input
group uaccess are applied (done) and runs bivox-hotkey via `sg input`.
Scenarios:
  1 press -> session starts; release (no speech) -> stop/misfire -> idle
  2 press, press-again (auto re-press) -> commit-now stop -> idle
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import evdev
from evdev import InputDevice, UInput, ecodes as e

ROOT = Path(__file__).resolve().parents[1]
CTL = str(ROOT / "core/target/debug/bivox-ctl")
HK_BIN = str(ROOT / "core/target/debug/bivox-hotkey")
HK_LOG = ROOT / "runs/hotkey.log"  # truncated on daemon start below

ok: list[bool] = []


def check(cond, name, detail=""):
    ok.append(bool(cond))
    print(f"{'PASS' if cond else 'FAIL'}: {name} {detail}")


def st() -> str:
    out = subprocess.run([CTL, "status"], capture_output=True, text=True).stdout
    import json
    try:
        return json.loads(out)["state"]["state"]
    except Exception:
        return f"?{out[:40]}"


def wait_state(want: set[str], timeout: float) -> str:
    t0 = time.monotonic()
    last = ""
    while time.monotonic() - t0 < timeout:
        last = st()
        if last in want:
            return last
        time.sleep(0.2)
    return last


def main():
    # core must be up (mic worker fine: no speech -> misfire path)
    r = subprocess.run([CTL, "status"], capture_output=True, text=True)
    check("bus_alive" in r.stdout, "core + worker bus alive",
          "start core first: setsid core/target/debug/bivox-core ...")
    if "bus_alive" not in r.stdout:
        sys.exit(1)

    subprocess.run(["pkill", "-x", "bivox-hotkey"], capture_output=True)
    time.sleep(0.3)
    # session-state reset: ensure idle before scenarios
    subprocess.run([CTL, "cancel"], capture_output=True)
    wait_state({"idle", "worker down"}, 5)
    # inherit groups from this (sg input) process; own session so pkill targets
    hk = subprocess.Popen([HK_BIN], cwd=ROOT,
                          stdout=open(HK_LOG, "w"), stderr=subprocess.STDOUT,
                          start_new_session=True)
    time.sleep(1.5)
    log = HK_LOG.read_text() if HK_LOG.exists() else ""
    check("watching /dev/input/event" in log, "hotkey daemon watches event nodes")

    ui = UInput({e.EV_KEY: [e.KEY_RIGHTALT]}, name="bivox-test-kbd")
    # discover the event node via polling (udev race), then wait for the
    # hotkey daemon's 2s rescan to pick it up
    dev = None
    t0 = time.monotonic()
    while dev is None and time.monotonic() - t0 < 8:
        for path in evdev.list_devices():
            try:
                d = InputDevice(path)
            except OSError:
                continue
            if d.name == "bivox-test-kbd":
                dev = d
                break
        if dev is None:
            time.sleep(0.3)
    check(dev is not None, "uinput test keyboard visible as event device",
          dev.path if dev else "not found")
    if dev is None:
        sys.exit(1)
    # wait until the daemon's reader thread actually opened our node
    marker = f"reader started on {dev.path}"
    t0 = time.monotonic()
    while time.monotonic() - t0 < 15:
        if marker in HK_LOG.read_text():
            break
        time.sleep(0.2)
    opened = marker in HK_LOG.read_text()
    check(opened, "daemon opened test device node",
          f'waiting for "{marker}"')
    if not opened:
        print("--- daemon log ---")
        print(HK_LOG.read_text()[-800:])

    def press():
        ui.write(e.EV_KEY, e.KEY_RIGHTALT, 1)
        ui.syn()

    def release():
        ui.write(e.EV_KEY, e.KEY_RIGHTALT, 0)
        ui.syn()

    # ---- scenario 1: press -> release (no speech) -> idle
    press(); time.sleep(0.6)
    s = wait_state({"listening", "speaking", "committed"}, 3)
    check(s in ("listening", "speaking"), "S1 press -> session started", f"state={s}")
    release(); time.sleep(0.4)
    s2 = wait_state({"idle", "committed"}, 6)
    check(s2 in ("idle", "committed"), "S1 release -> stop/misfire ends session",
          f"state={s2}")
    if s2 == "committed":
        wait_state({"idle"}, 6)

    # ---- scenario 2: active session (ctl start) + hotkey press = commit-now
    subprocess.run([CTL, "start", "auto"], capture_output=True)
    time.sleep(0.4)
    s = wait_state({"listening", "speaking"}, 3)
    check(s in ("listening", "speaking"), "S2 session active via ctl", f"state={s}")
    press(); time.sleep(0.5); release(); time.sleep(0.3)
    s3 = wait_state({"idle", "committed"}, 6)
    check(s3 in ("idle", "committed"), "S2 hotkey press commits/cancels session",
          f"state={s3}")
    if s3 == "committed":
        wait_state({"idle"}, 6)

    # daemon actually saw our synthetic key events
    log = HK_LOG.read_text()
    check("hotkey_down" in log and "hotkey_up" in log,
          "hotkey daemon relayed down+up from uinput device")

    subprocess.run(["pkill", "-x", "bivox-hotkey"], capture_output=True)
    ui.close()
    n = sum(ok)
    print(f"\n=== M4 hotkey test: {n}/{len(ok)} PASS ===")
    sys.exit(0 if n == len(ok) else 1)


if __name__ == "__main__":
    main()
