#!/usr/bin/env python3
"""BiVox AT-SPI injector (D-003 "verified" backend, reference impl).

Subscribes to the worker bus (NDJSON, D-002) and live-patches the focused
editable widget of a target app using LCP diffs, with readback verification.

Anchor modes (safety first):
  --anchor clear  wipe buffer, own it fully        (tests only)
  --anchor end    dictate at END of existing text  (DEFAULT with --no-clear;
                  never touches pre-existing content — auto-session safe)
  --anchor start  prepend at buffer start (rare)

System python3 (NOT the conda env — pyatspi lives in the system GI stack).
Reused by tools/e2e_editor_test.py, tools/stress_test.py, bivox-core
(autostart_patcher).
"""
from __future__ import annotations

import argparse
import hashlib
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


def find_app(name_contains: str):
    if not name_contains:
        return None
    key = name_contains.lower().replace("-", " ")
    desk = pyatspi.Registry.getDesktop(0)
    for i in range(desk.childCount):
        try:
            a = desk.getChildAtIndex(i)
            n = (a.name or "").lower().replace("-", " ")
            if key in n:
                return a
        except Exception:
            continue
    return None


# ------------------------------------------------------- focused-app probe

def _active_query():
    """Poll AT-SPI states directly (focus events fire only on transitions).
    GTK4 marks FOCUSED on the *widget*, several levels under the app."""
    desk = pyatspi.Registry.getDesktop(0)
    EDIT_ROLES = ("text", "text box", "entry", "document text", "paragraph")
    fallback = None
    for i in range(desk.childCount):
        try:
            app = desk.getChildAtIndex(i)
            aname = app.name or ""
        except Exception:
            continue
        if aname.lower() in ("gnome-shell", "mutter-x11-frames", ""):
            continue
        budget = [250]

        def walk(acc, d=0):
            if budget[0] <= 0 or d > 9:
                return None
            budget[0] -= 1
            try:
                role = acc.getRoleName()
                ss = acc.getState()
            except Exception:
                return None
            if role in EDIT_ROLES and ss.contains(pyatspi.STATE_FOCUSED):
                return "edit"
            if role in ("frame", "window") and ss.contains(pyatspi.STATE_FOCUSED) \
                    and fallback is None:
                return "frame"
            for j in range(acc.childCount):
                try:
                    r = walk(acc.getChildAtIndex(j), d + 1)
                except Exception:
                    continue
                if r:
                    return r
            return None

        try:
            hit = walk(app)
        except Exception:
            hit = None
        if hit == "edit" and aname:
            return aname
        if hit == "frame" and aname and fallback is None:
            fallback = aname
    return fallback


def focused_app_name(timeout=0.5):
    """Best-effort: capture focus events briefly; prefer an editable source."""
    import gi
    from gi.repository import GLib

    got = {"name": None, "editable": False}

    def cb(event):
        try:
            src = event.source
            app = src.getApplication()
            role = src.getRoleName()
            editable = role in ("text", "text box", "entry", "document text",
                                "paragraph")
            if app and app.name and (not got["name"] or
                                     (editable and not got["editable"])):
                got["name"] = app.name
                got["editable"] = editable
        except Exception:
            pass
        return False

    loop = GLib.MainLoop()
    GLib.timeout_add(int(timeout * 1000), loop.quit)
    try:
        pyatspi.Registry.registerEventListener(cb, "focus")
        pyatspi.Registry.registerEventListener(cb, "object:state-changed:focused")
    except Exception:
        pass
    loop.run()
    return got["name"] or _active_query()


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
    """LCP-diff patcher with readback verification, drift resync, and an
    anchor offset: our model text lives at buffer[anchor : anchor+len(committed)]
    so foreign content outside the span is never edited (I2)."""

    def __init__(self, acc, anchor=0, clear=False, log=None):
        self.acc = acc
        self.et = acc.queryEditableText()
        self.txt = acc.queryText()
        self.log = log
        self.history = []
        self.t0 = time.monotonic()
        self.anchor = anchor
        self.committed = ""
        try:
            acc.queryComponent().grabFocus(0)
        except Exception:
            pass
        if clear:
            cur = self.current()
            if cur:
                self.et.deleteText(0, len(cur))
            self.anchor = 0

    def current(self) -> str:
        return self.txt.getText(0, -1)

    def our_span(self) -> str:
        return self.current()[self.anchor:self.anchor + len(self.committed)]

    def apply(self, new_text: str) -> dict:
        t0 = time.perf_counter()
        cur = self.committed
        drift = lag = False
        # reality check inside our span only
        actual = self.our_span()
        if actual != cur:
            if actual.startswith(cur) or cur.startswith(actual):
                lag = True  # GTK4 a11y cache truncation: trust longer read
                if len(actual) > len(cur):
                    cur = actual
            else:
                drift = True  # true external conflict within our span
                cur = actual
        n = 0
        m = min(len(cur), len(new_text))
        while n < m and cur[n] == new_text[n]:
            n += 1
        if len(cur) > n:
            self.et.deleteText(self.anchor + n, self.anchor + len(cur))
        tail = new_text[n:]
        if tail:
            self.et.insertText(self.anchor + n, tail, len(tail))
        lat = (time.perf_counter() - t0) * 1000
        # readback: GTK4 a11y cache lags inserts — settle briefly (prefix rule)
        read = self.current()[self.anchor:self.anchor + len(new_text)]
        tries = 0
        while read != new_text and new_text.startswith(read) and tries < 4:
            time.sleep(0.005)
            read = self.current()[self.anchor:self.anchor + len(new_text)]
            tries += 1
        ok = read == new_text
        if not ok and not drift:
            if new_text.startswith(read) or read.startswith(new_text):
                lag = True
            else:
                drift = True
        self.committed = new_text if ok else read
        rec = {"rel": round(time.monotonic() - self.t0, 3),
               "anchor": self.anchor, "len": len(new_text),
               "ins": len(tail), "del": max(0, len(cur) - n),
               "lat_ms": round(lat, 1), "drift": drift, "verify": ok,
               "lag": lag}
        self.history.append(rec)
        if self.log:
            self.log.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec


# -------------------------------------------------------------------- bus

def run(sock, app_spec, anchor, logpath, a_wait=30.0):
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

    # resolve target app
    if app_spec == "auto":
        name = focused_app_name()
        if not name:
            # fallback: first app with an editable widget other than ourselves
            name = ""
        print(f"[inject] auto: focused app = {name!r}", flush=True)
        app_spec = name or app_spec
    app = None
    for _ in range(int(a_wait * 10)):
        app = find_app(app_spec) if app_spec != "auto" else None
        if app:
            break
        time.sleep(0.1)
        if app_spec == "auto":
            break
    if app is None:
        print(f"app {app_spec!r} not on a11y bus after {a_wait:.0f}s — is it RUNNING? "
              f"(open it first; this test suite closes it on cleanup)\n"
              f"apps currently on the bus: {visible_apps()}", file=sys.stderr)
        return 3
    acc = find_editable(app)
    if acc is None:
        print(f"no EditableText in {app.name!r}", file=sys.stderr)
        return 4

    log = open(logpath, "w") if logpath else None
    try:
        base = acc.queryText().getText(0, -1)
    except Exception:
        base = ""
    if anchor == "clear":
        p = Patcher(acc, anchor=0, clear=True, log=log)
    else:  # end
        p = Patcher(acc, anchor=len(base), log=log)
    print(f"injecting into app={app.name!r} role={acc.getRoleName()!r} "
          f"anchor={anchor}@{p.anchor} sock={sock}", flush=True)

    def target_for(full: str) -> str:
        # model = dictated text only; the anchor positions it in the buffer.
        # ("start"/prepend kept simple: same model at pos 0 is NOT safe with
        #  shifting offsets — unsupported, use "end" or "clear".)
        return full

    n_patch = drifts = 0
    for line in f:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        t = m.get("t")
        if t == "asr.partial":
            full = m["text"]
            r = p.apply(target_for(full))
            n_patch += 1
            if r["drift"]:
                drifts += 1
            print(f"\r\033[2K▍ {full[-60:]}", end="", flush=True)
        elif t == "asr.final":
            full = m.get("text", "") or p.committed
            want = target_for(full)
            p.apply(want)
            # span-scoped verification: our anchored span must equal the
            # committed text; foreign content outside it is irrelevant.
            deadline = time.time() + 1.0
            span = p.our_span()
            ours = full
            while span != ours and time.time() < deadline:
                time.sleep(0.05)
                span = p.our_span()
            tag = "verified" if span == ours else \
                f"MISMATCH span={len(span)} want={len(ours)}"
            lat = sorted(h["lat_ms"] for h in p.history)
            p95 = lat[max(0, int(len(lat) * 0.95) - 1)] if lat else 0
            print(f"\n✔ final [{m.get('reason')}] patches={n_patch} "
                  f"drifts={drifts} lat_p95={p95:.0f}ms {tag}")
            break
    if log:
        log.close()
    s.close()
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", default="gnome-text-editor",
                    help="app name substring, or 'auto' = current focused app")
    ap.add_argument("--sock", default=None)
    ap.add_argument("--anchor", choices=("clear", "end"), default="end",
                    help="end (default): dictate AFTER existing text (safe); "
                         "clear: wipe buffer first (tests)")
    ap.add_argument("--log", default=None)
    ap.add_argument("--wait-sec", type=float, default=30.0,
                    help="wait for the target app to appear on the a11y bus")
    a = ap.parse_args()
    anchor = a.anchor
    sock = a.sock or os.path.join(
        os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "bivox", "bus.sock")
    sys.exit(run(sock, a.app, anchor, a.log, a.wait_sec))


if __name__ == "__main__":
    main()
