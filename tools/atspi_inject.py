#!/usr/bin/env python3
"""BiVox AT-SPI injector (D-003 "verified" backend, reference impl).

Subscribes to the worker bus (NDJSON, D-002) and live-patches the focused
editable widget of a target app using LCP diffs, with readback verification.

  python3 tools/atspi_inject.py --app gnome-text-editor [--sock PATH]
          [--no-clear] [--exit-on-final] [--log patches.jsonl]

System python3 (needs python3-pyatspi). NOT the conda env — pyatspi is not
installed there on purpose (it needs the system GI stack):
    /usr/bin/python3 tools/atspi_inject.py ...
Reused by tools/e2e_editor_test.py.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import pyatspi


# ------------------------------------------------------------- widget find

def visible_apps():
    desk = pyatspi.Registry.getDesktop(0)
    out = []
    for i in range(desk.childCount):
        try:
            out.append(desk.getChildAtIndex(i).name or "?")
        except Exception:
            pass
    return out


import threading

_FOCUS = {"app": None, "lock": threading.Lock()}


def _focus_probe(sec=1.0):
    """Grab focused application name via a short focus-event probe."""
    import gi
    from gi.repository import GLib

    def cb(event):
        try:
            app = event.source.getApplication()
            with _FOCUS["lock"]:
                _FOCUS["app"] = app.name
        except Exception:
            pass
        return False

    loop = GLib.MainLoop()
    GLib.timeout_add(int(sec * 1000), loop.quit)
    try:
        pyatspi.Registry.registerEventListener(cb, "focus")
    except Exception:
        pass
    # grabFocus-less fallback: also poll state-changed:focused
    loop.run()
    with _FOCUS["lock"]:
        return _FOCUS["app"]


def resolve_app(spec: str):
    if spec != "auto":
        return find_app(spec)
    name = _focus_probe() or ""
    print(f"[inject] focused app resolved: {name!r}", flush=True)
    return find_app(name) if name else None


def find_app(name_contains: str):
    desk = pyatspi.Registry.getDesktop(0)
    for i in range(desk.childCount):
        try:
            a = desk.getChildAtIndex(i)
            n = (a.name or "").lower().replace("-", " ")
            if name_contains.lower().replace("-", " ") in n:
                return a
        except Exception:
            continue
    return None


def find_editable(acc, depth=0, maxd=25):
    if depth > maxd:
        return None
    try:
        if acc.getRoleName() in ("text", "text box", "entry", "document text",
                                 "paragraph", "text edit"):
            try:
                if acc.queryEditableText():
                    return acc
            except Exception:
                pass
    except Exception:
        return None
    try:
        n = acc.childCount
    except Exception:
        return None
    for i in range(n):
        try:
            r = find_editable(acc.getChildAtIndex(i), depth + 1, maxd)
        except Exception:
            continue
        if r:
            return r
    return None


# ---------------------------------------------------------------- patcher

class Patcher:
    """LCP-diff patcher with readback verification + drift resync."""

    def __init__(self, acc, clear=True, log=None):
        self.acc = acc
        self.et = acc.queryEditableText()
        self.txt = acc.queryText()
        self.log = log
        self.history = []       # (rel_ts, new_len, latency_ms, drift)
        self.t0 = time.monotonic()
        self.committed = ""
        try:
            acc.queryComponent().grabFocus(0)
        except Exception:
            pass
        if clear:
            cur = self.current()
            if cur:
                self.et.deleteText(0, len(cur))
            self.committed = ""

    def current(self) -> str:
        return self.txt.getText(0, -1)

    def apply(self, new_text: str) -> dict:
        t0 = time.perf_counter()
        cur = self.committed
        drift = lag = False
        # reality check: cache lag (prefix relation) vs true desync
        actual = self.current()
        if actual != cur:
            if actual.startswith(cur) or cur.startswith(actual):
                lag = True
            else:
                drift = True
            cur = actual
        n = 0
        m = min(len(cur), len(new_text))
        while n < m and cur[n] == new_text[n]:
            n += 1
        if len(cur) > n:
            self.et.deleteText(n, len(cur))
        tail = new_text[n:]
        if tail:
            self.et.insertText(n, tail, len(tail))
        lat = (time.perf_counter() - t0) * 1000
        read = self.current()
        # GTK4 a11y readback is eventually consistent: if read is a prefix of
        # expected, the cache simply lags — retry briefly before judging.
        lag_retries = 0
        while read != new_text and new_text.startswith(read) and lag_retries < 4:
            time.sleep(0.005)
            read = self.current()
            lag_retries += 1
        ok = read == new_text
        if not ok:  # mismatch: lag if prefix relation, else true desync
            if new_text.startswith(read) or read.startswith(new_text):
                lag = True
            else:
                drift = True
            self.committed = read
        else:
            self.committed = read
        rec = {"rel": round(time.monotonic() - self.t0, 3), "len": len(new_text),
               "ins": len(tail), "del": max(0, len(cur) - n),
               "lat_ms": round(lat, 1), "drift": drift, "verify": ok,
               "lag": lag}
        if not ok and len(self.history) < 6:
            rec["dbg"] = {"exp": new_text[:40], "got": read[:40],
                          "exp_len": len(new_text), "got_len": len(read)}
        self.history.append(rec)
        if self.log:
            self.log.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec


# -------------------------------------------------------------------- bus

def run(sock, app_name, clear, exit_on_final, logpath, a_wait=30.0):
    import socket

    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    for _ in range(200):
        try:
            s.connect(sock)
            break
        except OSError:
            time.sleep(0.1)
    else:
        print(f"cannot connect bus {sock}\n"
              f"  -> worker is not running: start 'scripts/mic_test.sh' first "
              f"(it spawns core+worker; core must stay alive)", file=sys.stderr)
        return 2
    f = s.makefile("r")

    app = None
    for _ in range(int(a_wait * 10)):
        app = resolve_app(app_name)
        if app:
            break
        if app_name != "auto":
            time.sleep(0.1)
        else:
            break  # auto: one resolution attempt is enough
    if app is None:
        print(f"app {app_name!r} not on a11y bus after {a_wait:.0f}s — is it RUNNING? "
              f"(open it first; this test suite closes it on cleanup)\n"
              f"apps currently on the bus: {visible_apps()}", file=sys.stderr)
        return 3
    acc = find_editable(app)
    if acc is None:
        print(f"no EditableText in {app.name!r}", file=sys.stderr)
        return 4
    log = open(logpath, "w") if logpath else None
    p = Patcher(acc, clear=clear, log=log)
    print(f"injecting into app={app.name!r} role={acc.getRoleName()!r} "
          f"sock={sock}", flush=True)

    n_patch = 0
    for line in f:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        t = m.get("t")
        if t == "asr.partial":
            r = p.apply(m["text"])
            n_patch += 1
            print(f"\r\033[2K▍ {m['text'][-60:]}", end="", flush=True)
        elif t == "asr.final":
            want = m.get("text", "") or p.committed
            p.apply(want)
            # GTK4 a11y readback lags inserts; settle briefly before exit so
            # the user sees the verified tail (and we log a real mismatch).
            deadline = time.time() + 1.0
            got = p.current()
            while got != want and time.time() < deadline:
                time.sleep(0.05)
                got = p.current()
            tag = "verified" if got == want else \
                f"MISMATCH got_len={len(got)} want_len={len(want)}"
            lat = sorted(h["lat_ms"] for h in p.history)
            p95 = lat[max(0, int(len(lat) * 0.95) - 1)] if lat else 0
            print(f"\n✔ final [{m.get('reason')}] patches={n_patch} "
                  f"drifts={sum(1 for h in p.history if h['drift'])} "
                  f"lat_p95={p95:.0f}ms {tag}")
            break
    if log:
        log.close()
    s.close()
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", default="gnome-text-editor")
    ap.add_argument("--sock", default=None)
    ap.add_argument("--no-clear", action="store_true")
    ap.add_argument("--exit-on-final", action="store_true", default=True)
    ap.add_argument("--log", default=None)
    ap.add_argument("--wait-sec", type=float, default=30.0,
                    help="wait for the target app to appear on the a11y bus")
    a = ap.parse_args()
    sock = a.sock or os.path.join(
        os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "bivox", "bus.sock")
    sys.exit(run(sock, a.app, not a.no_clear, a.exit_on_final, a.log, a.wait_sec))


if __name__ == "__main__":
    main()
