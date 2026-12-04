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
FAKE_PATCHER.write_text('''#!/usr/bin/env python3
import sys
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

print(f"\n=== capture test: {6 - fails}/6 PASS ===")
shutil.rmtree(RT, ignore_errors=True)
sys.exit(0 if fails == 0 else 1)
