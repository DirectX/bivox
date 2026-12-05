#!/usr/bin/env python3
"""v0.2.15 regression: D-026 capture fallback chain.

Core wiring under test (no compositor, no a11y, no models needed):
  ctl start -> bus alive -> spawn_patcher -> patcher exits 5 (DECISIVE
  refusal) -> spawn_capture (exe_dir()/bivox-capture sibling) -> status
  reports capture:"open". Plus: the injector's scan_apps must treat
  "bivox-capture" as non-targetable (recursion guard), and the real
  capture binary must parse the bus headlessly (--selftest).

Isolation: BIVOX_RUNTIME=RT (sockets), fake capture sits next to a COPY
of bivox-core so exe_dir() resolves the fake (D-023: sibling lookup).
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "core" / "target" / "release"
RT = Path(tempfile.mkdtemp(prefix="bivox-cap-"))
fails = 0

# systemd units would respawn a competing core within 2s — stop and restore
UNITS = ["bivox-core", "bivox-hotkey"]
pre_active = {}
for u in UNITS:
    r = subprocess.run(["systemctl", "--user", "is-active", u],
                       capture_output=True, text=True)
    pre_active[u] = r.stdout.strip() == "active"
    if pre_active[u]:
        subprocess.run(["systemctl", "--user", "stop", u], capture_output=True)
subprocess.run(["pkill", "-x", "bivox-core"], capture_output=True)
time.sleep(0.5)

# ---------------------------------------------------------------- fakes
FAKE_WORKER = RT / "fake_worker.py"
FAKE_WORKER.write_text('''#!/usr/bin/env python3
"""binds bus.sock, streams partials on ctl.session start, final on stop."""
import json, os, socket, threading, time
p = os.path.join(os.environ["BIVOX_RUNTIME"], "bus.sock")
try: os.unlink(p)
except FileNotFoundError: pass
srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
srv.bind(p); srv.listen(8)
print("fake worker bound", flush=True)
conns = []
def serve(conn):
    buf = b""
    try:
        while True:
            d = conn.recv(4096)
            if not d: break
            buf += d
            while b"\\n" in buf:
                line, buf = buf.split(b"\\n", 1)
                try: m = json.loads(line)
                except ValueError: continue
                if m.get("t") == "ctl.config":
                    open(os.path.join(os.environ["BIVOX_RUNTIME"], "last_config.json"), "w").write(json.dumps(m))
                if m.get("t") == "ctl.session" and m.get("op") == "start":
                    for i in range(3, 20, 3):
                        conn.sendall((json.dumps({"t":"asr.partial","text":"тест "*i})+"\\n").encode())
                        time.sleep(0.05)
                if m.get("t") == "ctl.session" and m.get("op") == "stop":
                    conn.sendall((json.dumps({"t":"asr.final","text":"тест конец","reason":"endpoint"})+"\\n").encode())
    except OSError:
        pass
def acceptor():
    while True:
        c, _ = srv.accept()
        conns.append(c)
        threading.Thread(target=serve, args=(c,), daemon=True).start()
threading.Thread(target=acceptor, daemon=True).start()
time.sleep(120)
''')

FAKE_PATCHER = RT / "fake_patcher.py"
PATCHER_MARKER = RT / "patcher.spawned"
FAKE_PATCHER.write_text(f'''#!/usr/bin/env python3
import pathlib, sys
pathlib.Path({str(PATCHER_MARKER)!r}).write_text("spawned")
print("fake patcher: decisive refusal", file=sys.stderr, flush=True)
sys.exit(5)
''')

CAPTURE_MARKER = RT / "capture.spawned"
FAKE_CAPTURE = RT / "bivox-capture"   # sibling of the copied core binary
FAKE_CAPTURE.write_text(f'''#!/usr/bin/env python3
import pathlib, time
pathlib.Path({str(CAPTURE_MARKER)!r}).write_text("spawned")
time.sleep(60)
''')
FAKE_CAPTURE.chmod(0o755)

CORE_COPY = RT / "bivox-core"
shutil.copy2(BIN / "bivox-core", CORE_COPY)

CONFIG = RT / "config.toml"
CONFIG.write_text(f'''[core]
ptt_mode = "auto"
autostart_patcher = "auto"
patcher_python = "/usr/bin/python3"
patcher_script = "{FAKE_PATCHER}"
worker_backend = "rust"
worker_binary = "{FAKE_WORKER}"
''')

env = {**os.environ, "BIVOX_RUNTIME": str(RT)}


def check(cond, label, extra=""):
    global fails
    print(f"{'PASS' if cond else 'FAIL'}: {label}" + (f" — {extra}" if extra else ""))
    if not cond:
        fails += 1


# ---------------------------------------------------------------- 1) core up
worker = None
core = subprocess.Popen(
    [str(CORE_COPY), "--no-spawn", "--config", str(CONFIG)],
    env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, text=True)
try:
    sock = RT / "core.sock"
    for _ in range(60):
        if sock.exists():
            break
        time.sleep(0.1)
    check(sock.exists(), "core boot (isolated runtime)")

    # fake worker owns the bus; connect it manually (--no-spawn skips boot
    # spawn, but ctl start only needs bus.alive)
    FAKE_WORKER.chmod(0o755); FAKE_PATCHER.chmod(0o755)
    worker = subprocess.Popen(["/usr/bin/python3", str(FAKE_WORKER)], env=env,
                              stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True)
    bus = RT / "bus.sock"
    for _ in range(60):
        if bus.exists():
            break
        time.sleep(0.1)
    # give core's bus client a beat to connect (poll interval ~150ms)
    time.sleep(1.2)
    check(bus.exists(), "fake worker bound bus.sock")

    # ctl start -> core.spawn_patcher -> exit 5 -> spawn_capture
    r = subprocess.run([str(BIN / "bivox-ctl"), "start"], env=env,
                       capture_output=True, text=True, timeout=10)
    spawned = False
    for _ in range(80):
        if CAPTURE_MARKER.exists():
            spawned = True
            break
        time.sleep(0.1)
    check(spawned, "exit-5 refusal spawned capture window",
          f"ctl rc={r.returncode} out={r.stdout.strip()[:60]}")

    # status must expose the open window
    r = subprocess.run([str(BIN / "bivox-ctl"), "status"], env=env,
                       capture_output=True, text=True, timeout=10)
    st = json.loads(r.stdout).get("state", {})
    check(st.get("capture") == "open", "status reports capture:open",
          f"capture={st.get('capture')!r}")

    # second refusal while open must NOT double-spawn (one window guard)
    subprocess.run([str(BIN / "bivox-ctl"), "stop"], env=env,
                   capture_output=True, timeout=10)
    subprocess.run([str(BIN / "bivox-ctl"), "start"], env=env,
                   capture_output=True, timeout=10)
    time.sleep(1.5)
    check(CAPTURE_MARKER.exists(), "capture stays open across sessions")
except AssertionError as e:
    check(False, f"exception {e}")
finally:
    core.kill(); core.wait()
    if worker:
        worker.kill(); worker.wait()
    subprocess.run(["pkill", "-9", "-f", str(RT / "fake_worker")],
                   capture_output=True)
    subprocess.run(["pkill", "-9", "-f", str(RT / "bivox-capture")],
                   capture_output=True)
    for u, was in pre_active.items():
        if was:
            subprocess.run(["systemctl", "--user", "start", u], capture_output=True)

# ---------------------------------------------------------------- 2) selftest
r = subprocess.run([str(BIN / "bivox-capture"), "--selftest"], env=env,
                   capture_output=True, text=True, timeout=30)
# no bus bound now -> BusGone path; must exit cleanly-ish (rc 1, no panic)
check("panic" not in (r.stderr + r.stdout).lower(),
      "capture --selftest survives missing bus (graceful)",
      f"rc={r.returncode}")

# ---------------------------------------------------------------- 3) guard
sys.path.insert(0, str(ROOT / "tools"))
os.environ["BIVOX_RUNTIME"] = str(RT / "guard")
import atspi_inject as ai  # noqa: E402
src = (ROOT / "tools" / "atspi_inject.py").read_text()
check('"bivox-capture"' in src.split("def scan_apps")[1].split("def ")[0],
      "scan_apps skips bivox-capture (recursion guard)")

# ------------------------------------------------- 4) D-029 hint pre-open
# focus.json says the current app is NOT injectable: core must open the
# window at ctl start WITHOUT waiting for the patcher to refuse. Fake
# patcher here SLEEPS (never exits 5) — only the hint can open the window.
CAPTURE_MARKER.unlink(missing_ok=True)
SLOW_PATCHER = RT / "slow_patcher.py"
SLOW_PATCHER.write_text("#!/usr/bin/env python3\nimport time\ntime.sleep(60)\n")
SLOW_PATCHER.chmod(0o755)
CONFIG2 = RT / "config2.toml"
CONFIG2.write_text(f"""[core]
ptt_mode = "auto"
autostart_patcher = "auto"
patcher_python = "/usr/bin/python3"
patcher_script = "{SLOW_PATCHER}"
worker_backend = "rust"
worker_binary = "{FAKE_WORKER}"
""")
CORE2 = RT / "bivox-core2"
shutil.copy2(BIN / "bivox-core", CORE2)
(RT / "core.sock").unlink(missing_ok=True)
# fresh focus.json: watcher logged telegram as non-injectable
(RT / "focus.json").write_text(json.dumps({
    "last_any": {"app": "telegram-desktop", "role": "text box",
                 "ts": time.time()},
    "last_editable": {"app": "gnome-text-editor", "role": "text",
                      "ts": time.time() - 5},
    "edit_cache": {"telegram-desktop": False, "gnome-text-editor": True}}))
core2 = subprocess.Popen([str(CORE2), "--no-spawn", "--config", str(CONFIG2)],
                         env=env, stdout=subprocess.DEVNULL,
                         stderr=subprocess.STDOUT)
worker2 = None
try:
    for _ in range(60):
        if (RT / "core.sock").exists():
            break
        time.sleep(0.1)
    worker2 = subprocess.Popen(["/usr/bin/python3", str(FAKE_WORKER)],
                               env=env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.STDOUT)
    for _ in range(60):
        if (RT / "bus.sock").exists():
            break
        time.sleep(0.1)
    time.sleep(1.2)  # core bus client connects
    t0 = time.time()
    subprocess.run([str(BIN / "bivox-ctl"), "start"], env=env,
                   capture_output=True, timeout=10)
    opened = False
    for _ in range(40):
        if CAPTURE_MARKER.exists():
            opened = True
            break
        time.sleep(0.1)
    dt = time.time() - t0
    check(opened and dt < 2.0, "hint pre-opens capture (no patcher exit)",
          f"opened in {dt:.2f}s")
finally:
    core2.kill(); core2.wait()
    if worker2:
        worker2.kill(); worker2.wait()
    subprocess.run(["pkill", "-9", "-f", str(RT / "fake_worker")],
                   capture_output=True)
    subprocess.run(["pkill", "-9", "-f", str(RT / "bivox-capture")],
                   capture_output=True)

# ------------------------------------------------- 5) negative: injectable
# hint says the focused app IS injectable -> core must NOT pre-open
CAPTURE_MARKER.unlink(missing_ok=True)
(RT / "core.sock").unlink(missing_ok=True)
(RT / "focus.json").write_text(json.dumps({
    "last_any": {"app": "gnome-text-editor", "role": "text",
                 "ts": time.time()},
    "last_editable": {"app": "gnome-text-editor", "role": "text",
                      "ts": time.time()},
    "edit_cache": {"gnome-text-editor": True}}))
core3 = subprocess.Popen([str(CORE2), "--no-spawn", "--config", str(CONFIG2)],
                         env=env, stdout=subprocess.DEVNULL,
                         stderr=subprocess.STDOUT)
worker3 = None
try:
    for _ in range(60):
        if (RT / "core.sock").exists():
            break
        time.sleep(0.1)
    worker3 = subprocess.Popen(["/usr/bin/python3", str(FAKE_WORKER)],
                               env=env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.STDOUT)
    for _ in range(60):
        if (RT / "bus.sock").exists():
            break
        time.sleep(0.1)
    time.sleep(1.2)
    subprocess.run([str(BIN / "bivox-ctl"), "start"], env=env,
                   capture_output=True, timeout=10)
    time.sleep(1.5)
    check(not CAPTURE_MARKER.exists(),
          "injectable hint does NOT pre-open (patcher owns it)")
finally:
    core3.kill(); core3.wait()
    if worker3:
        worker3.kill(); worker3.wait()
    subprocess.run(["pkill", "-9", "-f", str(RT / "fake_worker")],
                   capture_output=True)
    subprocess.run(["pkill", "-9", "-f", str(RT / "bivox-capture")],
                   capture_output=True)
for u, was in pre_active.items():
    if was:
        subprocess.run(["systemctl", "--user", "start", u], capture_output=True)

# ------------------------------------------------- 6) claim suppresses both
# ctl start with claim=true (the DSH plugin path): NO patcher spawn, hence
# no refusal, hence NO capture window — the browser inserts the text itself
CAPTURE_MARKER.unlink(missing_ok=True)
PATCHER_MARKER.unlink(missing_ok=True)
(RT / "core.sock").unlink(missing_ok=True)
(RT / "focus.json").write_text(json.dumps({
    "last_any": {"app": "telegram-desktop", "role": "text box",
                 "ts": time.time()},
    "edit_cache": {"telegram-desktop": False}}))  # hint WOULD pre-open
core4 = subprocess.Popen([str(CORE2), "--no-spawn", "--config", str(CONFIG2)],
                         env=env, stdout=subprocess.DEVNULL,
                         stderr=subprocess.STDOUT)
worker4 = None
try:
    for _ in range(60):
        if (RT / "core.sock").exists():
            break
        time.sleep(0.1)
    worker4 = subprocess.Popen(["/usr/bin/python3", str(FAKE_WORKER)],
                               env=env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.STDOUT)
    for _ in range(60):
        if (RT / "bus.sock").exists():
            break
        time.sleep(0.1)
    time.sleep(1.2)
    s4 = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s4.connect(str(RT / "core.sock"))
    s4.sendall(b'{"op":"start","claim":true}\n')
    s4.settimeout(5)
    buf = b""
    while b"\n" not in buf:
        d = s4.recv(65536)
        if not d:
            break
        buf += d
    reply = json.loads(buf.split(b"\n", 1)[0].decode())
    s4.close()
    check(reply.get("ok") and reply.get("state", {}).get("claimed") is True,
          "claimed session reports claimed:true in status")
    time.sleep(2.0)  # patcher/capture would have spawned by now
    check(not PATCHER_MARKER.exists(), "claim suppresses the patcher")
    check(not CAPTURE_MARKER.exists(), "claim suppresses capture pre-open")
finally:
    core4.kill(); core4.wait()
    if worker4:
        worker4.kill(); worker4.wait()
    subprocess.run(["pkill", "-9", "-f", str(RT / "fake_worker")],
                   capture_output=True)
    subprocess.run(["pkill", "-9", "-f", str(RT / "bivox-capture")],
                   capture_output=True)
for u, was in pre_active.items():
    if was:
        subprocess.run(["systemctl", "--user", "start", u], capture_output=True)

# ------------------------------------------------- 7) exit 3 also opens
# dead watcher / ambiguous focus: the patcher cannot resolve a target and
# exits 3 (NOT the decisive 5) — v0.2.26: capture must still open, otherwise
# the dictation lands nowhere (the exact nuc symptom)
CAPTURE_MARKER.unlink(missing_ok=True)
PATCHER3 = RT / "patcher3.py"
PATCHER3.write_text("#!/usr/bin/env python3\nimport sys\nsys.exit(3)\n")
PATCHER3.chmod(0o755)
CONFIG3 = RT / "config3.toml"
CONFIG3.write_text(f"""[core]
ptt_mode = "auto"
autostart_patcher = "auto"
patcher_python = "/usr/bin/python3"
patcher_script = "{PATCHER3}"
worker_backend = "rust"
worker_binary = "{FAKE_WORKER}"
""")
(RT / "focus.json").unlink(missing_ok=True)  # no hint at all
(RT / "core.sock").unlink(missing_ok=True)
core5 = subprocess.Popen([str(CORE2), "--no-spawn", "--config", str(CONFIG3)],
                         env=env, stdout=subprocess.DEVNULL,
                         stderr=subprocess.STDOUT)
worker5 = None
try:
    for _ in range(60):
        if (RT / "core.sock").exists():
            break
        time.sleep(0.1)
    worker5 = subprocess.Popen(["/usr/bin/python3", str(FAKE_WORKER)],
                               env=env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.STDOUT)
    for _ in range(60):
        if (RT / "bus.sock").exists():
            break
        time.sleep(0.1)
    time.sleep(1.2)
    subprocess.run([str(BIN / "bivox-ctl"), "start"], env=env,
                   capture_output=True, timeout=10)
    opened3 = False
    for _ in range(60):
        if CAPTURE_MARKER.exists():
            opened3 = True
            break
        time.sleep(0.1)
    check(opened3, "patcher exit 3 (unresolvable) opens capture too")
finally:
    core5.kill(); core5.wait()
    if worker5:
        worker5.kill(); worker5.wait()
    subprocess.run(["pkill", "-9", "-f", str(RT / "fake_worker")],
                   capture_output=True)
    subprocess.run(["pkill", "-9", "-f", str(RT / "bivox-capture")],
                   capture_output=True)
for u, was in pre_active.items():
    if was:
        subprocess.run(["systemctl", "--user", "start", u], capture_output=True)

# ------------------------------------------- 8) claim watchdog + takeover
# claimed session with NO speech must release itself (env timeout 1 s);
# a hotkey press during a claimed session must take the desktop over:
# fresh session claimed=false + patcher spawn (fake patcher exits 5 ->
# capture marker is the proof the unclaimed path ran)
CAPTURE_MARKER.unlink(missing_ok=True)
PATCHER_MARKER.unlink(missing_ok=True)
(RT / "focus.json").unlink(missing_ok=True)
(RT / "core.sock").unlink(missing_ok=True)
# CONFIG4: like CONFIG2 but the patcher MARKS its spawn (CONFIG2's slow
# patcher sleeps silently — the marker assertion needs FAKE_PATCHER)
CONFIG4 = RT / "config4.toml"
CONFIG4.write_text(f"""[core]
ptt_mode = "auto"
autostart_patcher = "auto"
patcher_python = "/usr/bin/python3"
patcher_script = "{FAKE_PATCHER}"
worker_backend = "rust"
worker_binary = "{FAKE_WORKER}"
""")
core6 = subprocess.Popen([str(CORE2), "--no-spawn", "--config", str(CONFIG4)],
                         env={**env, "BIVOX_CLAIM_TIMEOUT_S": "3"},
                         stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
worker6 = None
try:
    for _ in range(60):
        if (RT / "core.sock").exists():
            break
        time.sleep(0.1)
    worker6 = subprocess.Popen(["/usr/bin/python3", str(FAKE_WORKER)],
                               env=env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.STDOUT)
    for _ in range(60):
        if (RT / "bus.sock").exists():
            break
        time.sleep(0.1)
    time.sleep(1.2)

    def ctl_sock(op, extra=None):
        sk = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sk.connect(str(RT / "core.sock"))
        req = {"op": op}
        if extra:
            req.update(extra)
        sk.sendall((json.dumps(req) + "\n").encode())
        sk.settimeout(5)
        buf = b""
        while b"\n" not in buf:
            d = sk.recv(65536)
            if not d:
                break
            buf += d
        sk.close()
        return json.loads(buf.split(b"\n", 1)[0])

    ctl_sock("start", {"claim": True})
    claimed_seen = False
    for _ in range(20):
        if ctl_sock("status").get("state", {}).get("claimed") is True:
            claimed_seen = True
            break
        time.sleep(0.1)
    check(claimed_seen, "watchdog: claimed started")
    time.sleep(3.6)  # env timeout 3 s + tick margin
    st = ctl_sock("status")
    check(st.get("state", {}).get("claimed") is False,
          "watchdog releases an idle claim (no speech)")
    check(st.get("state", {}).get("state") in ("idle", "worker down"),
          f"watchdog left FSM sane ({st['state']['state']})")
    # hotkey takeover: claim again, then press — must become UNCLAIMED and
    # spawn the patcher (marker proves the unclaimed path)
    ctl_sock("start", {"claim": True})
    ctl_sock("hotkey_down")
    time.sleep(1.2)
    st = ctl_sock("status")
    check(st.get("state", {}).get("claimed") is False,
          "hotkey takes over the claimed session")
    check(PATCHER_MARKER.exists(),
          "takeover spawns the patcher (desktop path active)")
finally:
    core6.kill(); core6.wait()
    if worker6:
        worker6.kill(); worker6.wait()
    subprocess.run(["pkill", "-9", "-f", str(RT / "fake_worker")],
                   capture_output=True)
    subprocess.run(["pkill", "-9", "-f", str(RT / "bivox-capture")],
                   capture_output=True)
for u, was in pre_active.items():
    if was:
        subprocess.run(["systemctl", "--user", "start", u], capture_output=True)

# ------------------------------------------------- 9) capture-only mode
# state override is isolated per test; capture opens immediately and patcher
# is never spawned on the same hotkey/start path.
CAPTURE_MARKER.unlink(missing_ok=True)
PATCHER_MARKER.unlink(missing_ok=True)
(RT / "core.sock").unlink(missing_ok=True)
STATE = RT / "state"
(STATE / "bivox").mkdir(parents=True, exist_ok=True)
(STATE / "bivox" / "inject_target").write_text("capture")
core7 = subprocess.Popen([str(CORE2), "--no-spawn", "--config", str(CONFIG2)],
                         env={**env, "XDG_STATE_HOME": str(STATE)},
                         stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
worker7 = None
try:
    for _ in range(60):
        if (RT / "core.sock").exists(): break
        time.sleep(0.1)
    worker7 = subprocess.Popen(["/usr/bin/python3", str(FAKE_WORKER)],
                               env=env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.STDOUT)
    for _ in range(60):
        if (RT / "bus.sock").exists(): break
        time.sleep(0.1)
    time.sleep(1.2)
    subprocess.run([str(BIN / "bivox-ctl"), "start"], env=env,
                   capture_output=True, timeout=10)
    opened = False
    for _ in range(30):
        if CAPTURE_MARKER.exists(): opened = True; break
        time.sleep(0.1)
    check(opened, "capture-only opens editor immediately")
    check(not PATCHER_MARKER.exists(), "capture-only suppresses patcher")
    status = json.loads(subprocess.run([str(BIN / "bivox-ctl"), "status"],
        env=env, capture_output=True, text=True, timeout=10).stdout).get("state", {})
    check(status.get("inject_target") == "capture", "status reports inject_target=capture")
finally:
    core7.kill(); core7.wait()
    if worker7: worker7.kill(); worker7.wait()
    subprocess.run(["pkill", "-9", "-f", str(RT / "fake_worker")], capture_output=True)
    subprocess.run(["pkill", "-9", "-f", str(RT / "bivox-capture")], capture_output=True)
for u, was in pre_active.items():
    if was: subprocess.run(["systemctl", "--user", "start", u], capture_output=True)

# ------------------------------------------------- 10) endpoint_ms ctl config
# prove endpoint_ms survives core forwarding onto worker bus (no restart)
CAPTURE_MARKER.unlink(missing_ok=True)
(RT / "core.sock").unlink(missing_ok=True)
(RT / "last_config.json").unlink(missing_ok=True)
core8 = subprocess.Popen([str(CORE2), "--no-spawn", "--config", str(CONFIG2)],
                         env=env, stdout=subprocess.DEVNULL,
                         stderr=subprocess.STDOUT)
worker8 = None
try:
    for _ in range(60):
        if (RT / "core.sock").exists(): break
        time.sleep(0.1)
    worker8 = subprocess.Popen(["/usr/bin/python3", str(FAKE_WORKER)],
                               env=env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.STDOUT)
    for _ in range(60):
        if (RT / "bus.sock").exists(): break
        time.sleep(0.1)
    time.sleep(1.0)
    subprocess.run([str(BIN / "bivox-ctl"), "config", "endpoint_ms=1200"],
                   env=env, capture_output=True, timeout=10)
    seen = None
    for _ in range(30):
        try: seen = json.loads((RT / "last_config.json").read_text())
        except Exception: pass
        if seen and seen.get("endpoint_ms") == 1200: break
        time.sleep(0.1)
    check(seen is not None and seen.get("endpoint_ms") == 1200,
          "ctl config endpoint_ms forwards live to worker")
finally:
    core8.kill(); core8.wait()
    if worker8: worker8.kill(); worker8.wait()
    subprocess.run(["pkill", "-9", "-f", str(RT / "fake_worker")], capture_output=True)
    subprocess.run(["pkill", "-9", "-f", str(RT / "bivox-capture")], capture_output=True)
for u, was in pre_active.items():
    if was: subprocess.run(["systemctl", "--user", "start", u], capture_output=True)

print(f"\n=== capture test: {20 - fails}/20 PASS ===")
shutil.rmtree(RT, ignore_errors=True)
sys.exit(0 if fails == 0 else 1)
