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
import threading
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
    GTK4 marks FOCUSED on the *widget*, several levels under the app — the
    single-pass scan reaches depth 35 (SourceView nests deep)."""
    scans = scan_apps()
    fallback = None
    for m in scans:
        if m["focused_edit"] and m["name"]:
            return m["name"]
        if fallback is None and m["name"] and any(
                "FOCUSED" in f or "ACTIVE" in f for f in m["frames"]):
            fallback = m["name"]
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


def watch_file():
    base = os.environ.get("BIVOX_RUNTIME") or os.path.join(
        os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "bivox")
    return os.path.join(base, "focus.json")


def watch_state(max_age=90.0):
    """Raw watcher record {last_any, last_editable} filtered by freshness."""
    try:
        with open(watch_file()) as f:
            d = json.load(f)
    except Exception:
        return {}
    now = time.time()
    out = {}
    for k in ("last_any", "last_editable"):
        e = d.get(k) or {}
        if e.get("app") and now - e.get("ts", 0) <= max_age:
            out[k] = e
    # edit_cache has no ts of its own (it is app->bool, refreshed on focus
    # events); gate it on last_any freshness so a stale watcher never feeds
    # a decisive verdict
    if "last_any" in out:
        out["edit_cache"] = d.get("edit_cache") or {}
    return out


def watch_target(scans=None, max_age=90.0):
    """Resolve the injection target from live focus EVENTS.

    Returns (app_name, reason, decisive). Empty name + decisive=True means
    POSITIVE refusal (we KNOW where focus is and it is not injectable) — the
    caller must NOT fall through to state-scan heuristics, or the stickiness
    bug returns via the sole-editable path. decisive=False means the watcher
    has no fresh record at all (watcher dead / fresh boot / no events yet) →
    legacy fallback chain may run.

    v0.2.8 stickiness fix: the PREVIOUS focus (last_any) wins over the sticky
    last_editable. Moving from the editor to an app with no editable a11y
    tree (GNOME Terminal, Nautilus, Electron without a11y…) must NOT keep
    writing into the abandoned editor — data-safety: text never lands where
    nobody is looking."""
    st = watch_state(max_age)
    if not st:
        return "", "no fresh focus events", False
    la = st.get("last_any") or {}
    le = st.get("last_editable") or {}
    cache = st.get("edit_cache") or {}
    if la.get("app") and la["app"] in cache:
        # D-029 fast path: the watcher already knows whether this app exposes
        # an editable — decisive answer with ZERO tree walking
        if cache[la["app"]]:
            return la["app"], f"cached editable ({la.get('role')})", True
        if la["app"] == le.get("app"):
            return la["app"], "cached editable, same app", True
        return "", (f"focus is on {la['app']!r} ({la.get('role')}) which exposes "
                    f"no editable a11y tree (cached) — refusing to write into "
                    f"stale {le.get('app')!r}"), True
    ed = {m["name"] for m in (scans if scans is not None else scan_apps())
          if m["has_edit"]}
    if la.get("app"):
        # we know where the keyboard focus IS — every outcome is decisive
        if la["app"] in ed:
            return la["app"], f"focus event ({la.get('role')})", True
        if la["app"] == le.get("app"):
            # same app, transient non-edit widget (headerbar button etc.)
            return la["app"], "focus event on same app", True
        return "", (f"focus is on {la['app']!r} ({la.get('role')}) which exposes "
                    f"no editable a11y tree — refusing to write into stale "
                    f"{le.get('app')!r}"), True
    if le.get("app"):
        return le["app"], "sticky editable (no newer focus event)", True
    return "", "watcher record empty", False


def watch_loop():
    """Persistent focus-event logger (spawned by bivox-core at boot).
    Events fire on transitions even on stacks where STATE_FOCUSED is
    never exposed — this is the reliable focus channel on GNOME 50."""
    import gi
    from gi.repository import GLib
    path = watch_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    for stray in os.listdir(os.path.dirname(path)):
        if stray.startswith(os.path.basename(path) + ".") and stray.endswith(".tmp"):
            try: os.unlink(os.path.join(os.path.dirname(path), stray))
            except OSError: pass
    state = {"last_editable": None, "last_any": None, "edit_cache": {}}
    state_lock = threading.Lock()
    # async injectability cache: ONE background scan_apps per unseen app
    # (the scan is global — it fills the cache for every app at once), so
    # focus resolution needs no 0.7-1.7 s tree walk at decision time (D-029)
    scan_lock = threading.Lock()

    def refresh_cache():
        if not scan_lock.acquire(blocking=False):
            return  # a scan is already in flight; this event is covered by it
        try:
            scans = scan_apps()
            cache = {m["name"]: m["has_edit"] for m in scans}
        except Exception:
            cache = None
        finally:
            scan_lock.release()
        if cache is None:
            return
        with state_lock:
            stale = [k for k in cache if k not in state["edit_cache"]]
            if not stale:
                return
            state["edit_cache"].update(cache)
            # current focus may have learned its verdict
            la = state.get("last_any") or {}
            if la.get("app") and "editable" not in la and la["app"] in cache:
                state["last_any"] = {**la, "editable": cache[la["app"]]}
            tmp = f"{path}.{os.getpid()}.tmp"
            with open(tmp, "w") as f:
                json.dump(state, f)
            os.replace(tmp, path)

    def on_idle_refresh():
        refresh_cache()
        return False  # one-shot

    def cb(event):
        try:
            src = event.source
            app = src.getApplication()
            role = src.getRoleName()
            if not app or not app.name:
                return False
            with state_lock:
                known = app.name in state["edit_cache"]
            entry = {"app": app.name, "role": role, "ts": time.time()}
            if known:
                with state_lock:
                    entry["editable"] = state["edit_cache"][app.name]
            state["last_any"] = entry             # the CURRENT focus, any role
            if role in EDIT_ROLES_G:
                state["last_editable"] = entry    # sticky memory of last text target
            with state_lock:
                tmp = f"{path}.{os.getpid()}.tmp"
                with open(tmp, "w") as f:
                    json.dump(state, f)
                os.replace(tmp, path)
            if not known:
                # MAIN-LOOP scan (idle_add), never a second thread: pyatspi
                # tree walks collide with the event loop and hang the watcher
                GLib.idle_add(on_idle_refresh)
        except Exception:
            pass
        return False

    pyatspi.Registry.registerEventListener(cb, "focus")
    pyatspi.Registry.registerEventListener(cb, "object:state-changed:focused")
    print(f"[watch] logging focus events to {path}", flush=True)
    GLib.MainLoop().run()


EDIT_ROLES_G = ("text", "text box", "entry", "document text", "paragraph")


def shell_focus():
    """Compositor-authoritative focus: gnome-shell's own a11y tree marks the
    currently-focused window node (STATE_FOCUSED under 'Main stage'). GTK4
    clients on GNOME 50 often never expose STATE_FOCUSED themselves, but the
    shell always does. Returns (window_name, role, extras) or None."""
    desk = pyatspi.Registry.getDesktop(0)
    for app in desk:
        try:
            if (app.name or "") != "gnome-shell":
                continue
        except Exception:
            continue
        budget = [2000]

        def walk(acc, d=0):
            if budget[0] <= 0 or d > 8:
                return None
            budget[0] -= 1
            try:
                role = acc.getRoleName()
                ss = acc.getState()
            except Exception:
                return None
            if role in ("window", "frame", "dialog") and \
                    ss.contains(pyatspi.STATE_FOCUSED):
                info = {"name": "", "role": role, "depth": d}
                try:
                    info["name"] = acc.name or ""
                except Exception:
                    pass
                for q, key in (("queryAccessibleAttributes", "attrs"),):
                    try:
                        if hasattr(acc, q):
                            info[key] = getattr(acc, q)()
                    except Exception:
                        pass
                for attr, getter in (("desc", "queryDescription"), ("id", "queryComponent")):
                    try:
                        v = getattr(acc, getter)()
                        if attr == "id":
                            info["extents"] = v.getPosition(pyatspi.DESKTOP_COORDS)
                    except Exception:
                        pass
                # children names (dialogs carry titles as children labels)
                kids = []
                for i in range(min(acc.childCount, 6)):
                    try:
                        c = acc.getChildAtIndex(i)
                        kids.append((c.getRoleName(), (c.name or "")[:40]))
                    except Exception:
                        continue
                info["kids"] = kids
                return info
            for i in range(min(acc.childCount, 40)):
                try:
                    r = walk(acc.getChildAtIndex(i), d + 1)
                except Exception:
                    continue
                if r:
                    return r
            return None

        try:
            return walk(app)
        except Exception:
            return None
    return None


def scan_apps():
    """ONE pass over the a11y bus. Returns per-app info:
    {name, frames: [(role, states)], has_edit, focused_edit}.
    Depth 35 covers gnome-text-editor's deeply-nested SourceView."""
    desk = pyatspi.Registry.getDesktop(0)
    out = []
    for i in range(desk.childCount):
        try:
            app = desk.getChildAtIndex(i)
            aname = app.name or ""
        except Exception:
            continue
        if aname.lower() in ("gnome-shell", "mutter-x11-frames",
                             "bivox-capture", ""):
            # bivox-capture is OUR fallback window: it must never become an
            # injection target (its TextEdit IS editable — targeting it would
            # loop capture into itself on the next session)
            continue
        info = {"name": aname, "frames": [], "has_edit": False,
                "focused_edit": False}
        budget = [3000]

        def walk(acc, d=0):
            if budget[0] <= 0 or d > 35:
                return
            budget[0] -= 1
            try:
                role = acc.getRoleName()
                ss = acc.getState()
            except Exception:
                return
            if role in EDIT_ROLES_G:
                info["has_edit"] = True
                if ss.contains(pyatspi.STATE_FOCUSED):
                    info["focused_edit"] = True
            elif role in ("frame", "window", "dialog"):
                st = []
                if ss.contains(pyatspi.STATE_FOCUSED):
                    st.append("FOCUSED")
                if ss.contains(pyatspi.STATE_ACTIVE):
                    st.append("ACTIVE")
                if ss.contains(pyatspi.STATE_SHOWING):
                    st.append("showing")
                info["frames"].append(f"{role}[{','.join(st) or '-'}]")
            for j in range(acc.childCount):
                try:
                    walk(acc.getChildAtIndex(j), d + 1)
                except Exception:
                    continue

        try:
            walk(app)
        except Exception:
            pass
        out.append(info)
    return out


def apps_with_editables(scans=None):
    scans = scans if scans is not None else scan_apps()
    return [m["name"] for m in scans if m["has_edit"]]


def focus_map(scans=None):
    scans = scans if scans is not None else scan_apps()
    lines = []
    for m in scans:
        fr = " ".join(m["frames"]) or "(no frames)"
        lines.append(f"  {m['name']!r}: {fr} edit={m['has_edit']}")
    return "\n".join(lines)


def find_editable(acc, depth=0, maxd=35):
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
        self.byte_cut = False   # widget treats nChars as a BYTE budget (Writer)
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

    def _span(self, target_len: int) -> str:
        return self.current()[self.anchor:self.anchor + target_len]

    def apply(self, new_text: str, budget_s: float = 0.12) -> dict:
        """LCP-diff patch + VERIFIED REPAIR.

        Widgets lie in two directions: GTK4 caches lag (prefix reads), and
        LibreOffice's AT-SPI bridge truncates inserts by interpreting nChars as
        a BYTE budget (cut mid-character -> U+FFFD in the buffer). Both are
        handled WITHOUT per-app heuristics: we always send spec-correct char
        lengths, then repair the shortfall geometrically — each iteration
        re-inserts the missing tail, quirky widgets land ~half the remainder,
        so convergence takes <10 steps inside the budget. External conflicts
        (non-prefix reads) still freeze per drift policy."""
        t0 = time.perf_counter()
        cur = self.committed
        drift = lag = False
        repaired = 0
        # reality check inside our span only
        actual = self.our_span()
        if actual != cur:
            # U+FFFD tail = byte-cut artifact: treat as truncation at boundary
            stripped = actual.rstrip("\ufffd")
            if actual != stripped:
                self.et.deleteText(self.anchor + len(stripped),
                                   self.anchor + len(actual))
                actual = stripped
                cur = cur[:len(stripped)] if cur.startswith(stripped) else stripped
            if actual.startswith(cur) or cur.startswith(actual):
                lag = True  # cache truncation: trust longer read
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

        def ins(k: int) -> None:
            """Insert new_text[k:] with the widget's proven budget unit."""
            rem = new_text[k:]
            budget = len(rem.encode()) if self.byte_cut else len(rem)
            self.et.insertText(self.anchor + k, rem, budget)

        def clean_read() -> str:
            """Span read with U+FFFD cut-artifact stripped (and removed
            from the buffer — it is OUR text, never user content)."""
            read = self._span(len(new_text))
            r = read.rstrip("\ufffd")
            if r != read:
                self.et.deleteText(self.anchor + len(r), self.anchor + len(read))
                return self._span(len(new_text))
            return read

        if tail:
            ins(n)
        # ---- verified repair loop (adaptive budget) ----
        deadline = t0 + budget_s
        last = None
        ok = False
        read = clean_read()
        # byte-cut detection: sent len(tail) CHARS as budget; if the landed
        # portion's BYTES nearly equal that budget, the widget spent bytes
        if tail and read != new_text and new_text.startswith(read):
            landed = read[n:]
            if len(landed) < len(tail) and 0 <= len(tail) - len(landed.encode()) < 4:
                self.byte_cut = True
        while True:
            if read == new_text:
                ok = True
                break
            if not new_text.startswith(read):
                if not drift:
                    drift = True
                break
            if read == last:
                # stable short prefix across two polls -> dropped tail
                if time.perf_counter() >= deadline:
                    break
                ins(len(read))
                repaired += 1
                last = None
                read = clean_read()
                continue
            if time.perf_counter() >= deadline:
                break
            last = read
            time.sleep(0.01)
            read = clean_read()
        lat = (time.perf_counter() - t0) * 1000
        if not ok and not drift:
            lag = True
        self.committed = new_text if ok else self._span(len(new_text))
        rec = {"rel": round(time.monotonic() - self.t0, 3),
               "anchor": self.anchor, "len": len(new_text),
               "ins": len(tail), "del": max(0, len(cur) - n),
               "lat_ms": round(lat, 1), "drift": drift, "verify": ok,
               "lag": lag, "repaired": repaired}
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

    # resolve target app: poll focus for up to a_wait seconds (the editor may
    # gain keyboard focus shortly after the session starts), then fall back to
    # the SINGLE app exposing an editable text widget (safe: anchor=end appends)
    if app_spec == "auto":
        name, why, decisive = watch_target()
        if name:
            print(f"[inject] auto: watcher target {name!r} — {why}", flush=True)
        elif decisive:
            # DECISIVE refusal (D-026): we KNOW where focus is and the app has
            # no editable a11y tree (Terminal, Electron without a11y, …).
            # Exit 5 tells core to open the universal capture window instead
            # of failing vaguely — dictation is never lost, just rerouted.
            print(f"[inject] REFUSE: {why} — capture fallback (exit 5)",
                  file=sys.stderr, flush=True)
            return 5
        else:
            print(f"[inject] auto: no injection target — {why}", file=sys.stderr,
                  flush=True)
        scans = None
        deadline = time.time() + min(a_wait, 6.0)
        tries = 0
        while (not name and not decisive
               and time.time() < deadline and tries < 2):
            tries += 1
            name = focused_app_name()  # brief event capture + one state scan
            if name:
                break
            scans = scan_apps()
            cands = [m["name"] for m in scans if m["has_edit"]]
            if len(cands) == 1:
                name = cands[0]
                print(f"[inject] auto: focus empty — sole editable app {name!r}",
                      flush=True)
                break
            time.sleep(0.3)
        if not name:
            scans = scans if scans is not None else scan_apps()
            cands = [m["name"] for m in scans if m["has_edit"]]
            print(f"[inject] auto: focused app = '' — ambiguous editable set "
                  f"{cands}; focus map:\n{focus_map(scans)}\n"
                  f"  -> guaranteed fix: pin the target in config.toml: "
                  f"autostart_patcher = \"gnome-text-editor\" (resolves by "
                  f"app name, no focus detection). Focus watcher: "
                  f"{watch_file()} (fresh events make 'auto' work everywhere)",
                  file=sys.stderr, flush=True)
        print(f"[inject] auto: focused app = {name!r}", flush=True)
        app_spec = name or app_spec
    app = None
    for _ in range(int(max(a_wait, 0.5) * 10)):
        app = find_app(app_spec) if app_spec != "auto" else None
        if app:
            break
        time.sleep(0.1)
    if app is None:
        print(f"app {app_spec!r} not on a11y bus after {a_wait:.0f}s — is it RUNNING? "
              f"(open it first; this test suite closes it on cleanup)\n"
              f"apps currently on the bus: {visible_apps()}\n"
              f"focus map:\n{focus_map()}", file=sys.stderr)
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
            r = p.apply(want, budget_s=1.5)  # repair loop drives convergence
            span = p.our_span()
            tag = ("verified" if span == want else
                   f"repaired={r['repaired']} " if r["verify"] else
                   f"MISMATCH span={len(span)} want={len(want)}")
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
    ap.add_argument("--watch", action="store_true",
                    help="persistent focus-event logger (spawned by core)")
    ap.add_argument("--probe", action="store_true",
                    help="print a11y scan summary and exit (diagnostics)")
    ap.add_argument("--wait-sec", type=float, default=30.0,
                    help="wait for the target app to appear on the a11y bus")
    a = ap.parse_args()
    anchor = a.anchor
    sock = a.sock or os.path.join(
        os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "bivox", "bus.sock")
    if a.watch:
        watch_loop()
        return 0
    if a.probe:
        scans = scan_apps()
        print(f"== injector probe ({len(scans)} apps) ==")
        for m in scans:
            fr = " ".join(m["frames"]) or "(no frames)"
            flag = "EDIT" if m["has_edit"] else "    "
            foc = " FOCUSED-EDIT" if m["focused_edit"] else ""
            print(f"  {flag} {m['name']!r}: {fr}{foc}")
        cands = [m["name"] for m in scans if m["has_edit"]]
        print(f"editable apps: {cands}")
        auto = _active_query() or (cands[0] if len(cands) == 1 else "AMBIGUOUS")
        print(f"resolved auto target: {auto}")
        print(f"shell focus: {shell_focus()}")
        print(f"watcher file @ {watch_file()}: {json.dumps(watch_state(), ensure_ascii=False)}")
        tn, tw, dec = watch_target(scans)
        print(f"watcher target: {tn or '(none)'} — {tw} (decisive={dec})")
        return 0
    sys.exit(run(sock, a.app, anchor, a.log, a.wait_sec))


if __name__ == "__main__":
    main()
