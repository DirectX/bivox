#!/usr/bin/env python3
"""BiVox M3: AT-SPI focus/text-event recorder -> JSONL feed.

Read-only observation of the a11y bus (no injection). One JSON object per line:
  meta   — session start
  focus  — focused widget identity (app, role, name)
  ev     — raw a11y event (type, indices) + widget snapshot after event
  snap   — 50 ms cadence snapshot of the tracked widget
Text is REDACTED by default (sha256 prefix + length) — feeds/ is gitignored,
but redaction keeps recorded sessions shareable. --full stores raw text.

Run: python3 tools/atspi_recorder.py --duration 120 [--full] [--out feeds/x.jsonl]
Needs: system python3 + python3-pyatspi (sudo apt install python3-pyatspi).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time

import gi
gi.require_version("Atspi", "2.0")
from gi.repository import GLib  # noqa: E402

import pyatspi  # noqa: E402

T0 = time.monotonic()
OUT = None
FULL = False
TRACK = {"acc": None, "app": None, "last_snap": 0.0,
         "last_focus_missing": True}
SNAP_MS = 0.05
COUNTS = {"ev": 0, "snap": 0, "focus": 0}


def redact(text: str):
    if FULL:
        return {"text": text}
    return {"text_sha": hashlib.sha256(text.encode()).hexdigest()[:12],
            "text_len": len(text)}


def widget_snapshot(acc):
    d = {}
    try:
        d["role"] = acc.getRoleName()
    except Exception:
        return None
    try:
        d["app"] = acc.getApplication().name
    except Exception:
        pass
    try:
        d["name"] = (acc.name or "")[:60]
    except Exception:
        pass
    try:
        t = acc.queryText()
        s = t.getText(0, -1)
        d.update(redact(s))
    except Exception:
        pass
    try:
        d["caret"] = acc.queryEditableText().getCaretOffset()
    except Exception:
        try:
            d["caret"] = acc.queryText().getCaretOffset()
        except Exception:
            pass
    try:
        sels = acc.queryText().getSelections()
        if sels:
            d["sel"] = [[s.startOffset, s.endOffset] for s in sels][:3]
    except Exception:
        pass
    return d


def emit(kind: str, **kw):
    rec = {"kind": kind, "ts": round(time.time(), 4),
           "rel": round(time.monotonic() - T0, 4), "seq": sum(COUNTS.values())}
    rec.update(kw)
    OUT.write(json.dumps(rec, ensure_ascii=False) + "\n")
    OUT.flush()


def safe(fn, *a):
    try:
        return fn(*a)
    except Exception:
        return None


def ident_or(snap):
    return {k: snap.get(k) for k in ("role", "app", "name") if snap}


def on_event(event):
    COUNTS["ev"] += 1
    et = event.type
    acc = event.source
    snap = safe(widget_snapshot, acc) if acc else None
    ev = {"type": et}
    for attr in ("index1", "index2"):
        v = getattr(event, attr, None)
        if v is not None:
            ev[attr] = v
    try:
        v = event.any
        if isinstance(v, str):
            ev["data"] = redact(v) if not FULL else v
    except Exception:
        pass
    if et.startswith("focus") or et.endswith(":focused"):
        if acc and snap and snap.get("role") in ("text", "text box", "entry",
                                                 "document text", "paragraph"):
            TRACK["acc"] = acc
            COUNTS["focus"] += 1
            COUNTS["ev"] -= 1
            emit("focus", widget=ident_or(snap))
            return False
    if et.startswith("object:text-changed") and acc is not None:
        TRACK["acc"] = acc
        if TRACK["last_focus_missing"]:
            COUNTS["focus"] += 1
            TRACK["last_focus_missing"] = False
            emit("focus", widget=ident_or(snap))
    emit("ev", ev=ev, widget=snap)
    return False


def on_tick():
    now = time.monotonic()
    acc = TRACK["acc"]
    if acc is None or now - TRACK["last_snap"] < SNAP_MS:
        return True
    TRACK["last_snap"] = now
    snap = safe(widget_snapshot, acc)
    if snap:
        COUNTS["snap"] += 1
        emit("snap", **{"widget": snap})
    return True


def main():
    global OUT, FULL
    import signal as _sig
    _sig.signal(_sig.SIGTERM, lambda *_: sys.exit(0))
    ap = argparse.ArgumentParser()
    ap.add_argument("--duration", type=float, default=0, help="seconds, 0=until SIGINT")
    ap.add_argument("--out", default=None)
    ap.add_argument("--full", action="store_true", help="store raw text (privacy!)")
    a = ap.parse_args()
    FULL = a.full
    out_path = a.out or f"/tmp/bivox-feed-{int(time.time())}.jsonl"
    OUT = open(out_path, "w")

    desktop = pyatspi.Registry.getDesktop(0)
    apps = []
    try:
        for i in range(desktop.childCount):
            apps.append(desktop.getChildAtIndex(i).name or "?")
    except Exception:
        pass
    emit("meta", tool="atspi_recorder", full=FULL, apps=apps[:40])
    print(f"recording to {out_path} (redact={not FULL})")

    for etype in ("focus", "object:text-changed:insert", "object:text-changed:delete",
                  "object:state-changed:focused", "object:selection-changed"):
        try:
            pyatspi.Registry.registerEventListener(on_event, etype)
        except Exception as e:
            print("listener failed", etype, e, file=sys.stderr)

    GLib.timeout_add(int(SNAP_MS * 1000), on_tick)
    loop = GLib.MainLoop()
    if a.duration > 0:
        GLib.timeout_add(int(a.duration * 1000), lambda: (loop.quit(), False)[1])
    try:
        loop.run()
    except KeyboardInterrupt:
        pass
    OUT.flush()
    print(f"done: {COUNTS} -> {out_path}")


if __name__ == "__main__":
    main()
