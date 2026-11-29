#!/usr/bin/env python3
"""M3 selftest driver: open gnome-text-editor, mutate its buffer purely via
AT-SPI EditableText (also proves the *verified* input backend works), while
tools/atspi_recorder.py captures a real feed. Run WITH the recorder active.

python3 tools/m3_selftest.py
"""
from __future__ import annotations

import subprocess
import sys
import time

import gi
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi  # noqa: E402

import pyatspi  # noqa: E402


def find_editable(acc, depth=0):
    if depth > 25:
        return None
    try:
        if acc.getRoleName() in ("text", "text box", "entry", "document text",
                                 "paragraph", "text edit"):
            try:
                acc.queryEditableText()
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
        r = find_editable(acc.getChildAtIndex(i), depth + 1)
        if r:
            return r
    return None


def find_editor_app(tries=40):
    for _ in range(tries):
        desk = pyatspi.Registry.getDesktop(0)
        for i in range(desk.childCount):
            app = desk.getChildAtIndex(i)
            name = (app.name or "").lower().replace("-", " ")
            if "text editor" in name or "texteditor" in name or "gedit" in name:
                return app
        time.sleep(0.25)
    return None


def main():
    editor = None
    for cmd in (["gnome-text-editor", "--new-window"], ["gedit", "--new-window"]):
        try:
            editor = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL)
            print("launched", cmd[0])
            break
        except FileNotFoundError:
            continue
    if editor is None:
        print("no gnome-text-editor/gedit found")
        sys.exit(1)

    app = find_editor_app()
    if app is None:
        print("editor app not visible on a11y bus")
        sys.exit(1)
    acc = find_editable(app)
    if acc is None:
        print("no EditableText widget found in", app.name)
        sys.exit(1)
    print(f"widget: app={app.name!r} role={acc.getRoleName()!r}")

    try:
        acc.queryComponent().grabFocus(0)
    except Exception:
        pass
    time.sleep(0.5)
    et = acc.queryEditableText()
    txt = acc.queryText()

    def text():
        return txt.getText(0, -1)

    s1 = "Привет, мир! "
    s2 = "The quick brown fox "
    s3 = "jumps over."
    try:
        et.insertText(s1, 0, len(s1))
    except Exception:
        et.insertText(0, s1, len(s1))
    time.sleep(0.5)
    try:
        et.insertText(s2, len(text()), len(s2))
    except Exception:
        et.insertText(len(text()), s2, len(s2))
    time.sleep(0.5)
    # caret to end, then backspace-style delete of "fox " tail (8 chars)
    caret = len(text())
    et.setCaretOffset(caret)
    time.sleep(0.3)
    et.deleteText(caret - 4, caret)
    time.sleep(0.5)
    try:
        et.insertText(s3, len(text()), len(s3))
    except Exception:
        et.insertText(len(text()), s3, len(s3))
    time.sleep(0.5)
    final = text()
    print("final buffer:", repr(final))
    ok = ("Привет" in final and "quick brown" in final
          and final.count("fox ") == 0)
    print("selftest edits", "OK" if ok else "FAILED")
    # leave editor open a moment; caller kills it
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
