#!/usr/bin/env python3
"""v0.2.8 regression: decisive-refusal in focus resolution (stickiness bug).

On nuc field-test, after dictating in gnome-text-editor and switching to
another app, text KEPT landing in the abandoned editor — because the sticky
`last_editable` watcher record survived and the sole-editable fallback
re-selected it. Fix: the CURRENT focus (last_any) is decisive; moving to an
app with no editable a11y tree refuses injection.

Synthetic watcher records + fake scan results — no live a11y bus needed.
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
runtime = tempfile.mkdtemp(prefix="bivox-refusal-")
os.environ["BIVOX_RUNTIME"] = runtime
import atspi_inject as ai  # noqa: E402

FAKE_SCANS = [
    {"name": "gnome-text-editor", "frames": ["frame[showing]"],
     "has_edit": True, "focused_edit": False},
    {"name": "org.gnome.Terminal", "frames": ["frame[showing]"],
     "has_edit": False, "focused_edit": False},
    {"name": "code", "frames": ["frame[showing]"],
     "has_edit": False, "focused_edit": False},
]
WF = ai.watch_file()
fails = 0


def write(last_any, last_editable, edit_cache=None):
    now = time.time()
    d = {}
    if last_any:
        d["last_any"] = {**last_any, "ts": now}
    if last_editable:
        d["last_editable"] = {**last_editable, "ts": now - 5}
    if edit_cache is not None:
        d["edit_cache"] = edit_cache
    with open(WF, "w") as f:
        json.dump(d, f)


def case(label, expect_name, expect_dec):
    global fails
    name, why, dec = ai.watch_target(scans=FAKE_SCANS)
    ok = name == expect_name and dec == expect_dec
    print(f"{'PASS' if ok else 'FAIL'}: {label} — name={name!r} decisive={dec}")
    if not ok:
        fails += 1
        print(f"  want name={expect_name!r} decisive={expect_dec}; got {why}")


# 1. the field bug: moved from editor to GNOME Terminal → REFUSE, decisively
write({"app": "org.gnome.Terminal", "role": "terminal"},
      {"app": "gnome-text-editor", "role": "text"})
case("move-to-terminal refuses (stickiness regression)", "", True)

# 2. moved to Electron app without editable tree → refuse
write({"app": "code", "role": "document web"},
      {"app": "gnome-text-editor", "role": "text"})
case("move-to-Electron refuses", "", True)

# 3. focus back on editor text → target editor
write({"app": "gnome-text-editor", "role": "text"},
      {"app": "gnome-text-editor", "role": "text"})
case("focus-editor targets editor", "gnome-text-editor", True)

# 4. transient focus on editor headerbar button → stays on editor
write({"app": "gnome-text-editor", "role": "push button"},
      {"app": "gnome-text-editor", "role": "text"})
case("editor-headerbar transient stays on editor", "gnome-text-editor", True)

# 5. no watcher file at all → non-decisive (boot case, fallback chain allowed)
try:
    os.remove(WF)
except FileNotFoundError:
    pass
case("no-events is non-decisive (fallback allowed)", "", False)

# 6. D-029 fast path: edit_cache present -> decisive verdict with NO scan.
# scans=None would force a live tree walk if the cache path were missed
# (this headless box has no a11y bus guarantee — a wrong path hangs/fails)
write({"app": "telegram-desktop", "role": "text box"},
      {"app": "gnome-text-editor", "role": "text"},
      edit_cache={"telegram-desktop": False, "gnome-text-editor": True})
name, why, dec = ai.watch_target(scans=None)
ok6 = name == "" and dec and "cached" in why
print(f"{'PASS' if ok6 else 'FAIL'}: edit_cache fast path (no scan) — "
      f"name={name!r} decisive={dec}")
if not ok6:
    fails += 1
    print(f"  got: {why}")
write({"app": "gnome-text-editor", "role": "text"},
      {"app": "gnome-text-editor", "role": "text"},
      edit_cache={"gnome-text-editor": True})
name, why, dec = ai.watch_target(scans=None)
ok7 = name == "gnome-text-editor" and dec
print(f"{'PASS' if ok7 else 'FAIL'}: edit_cache injectable fast path — {name!r}")
if not ok7:
    fails += 1

print(f"\n=== refusal test: {7 - fails}/7 PASS ===")
sys.exit(0 if fails == 0 else 1)
