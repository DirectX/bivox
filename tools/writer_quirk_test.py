#!/usr/bin/env python3
"""v0.2.14 regression: verified repair loop vs LibreOffice byte-cut widget.

Field+lab facts (measured on real Writer): its AT-SPI insertText treats nChars
as a BYTE budget (101 chars landed exactly 57 chars = 101 bytes), cutting
mid-character (U+FFFD in the buffer); POSITIONS stay char-based. GTK4 widgets
follow the spec. Patcher.apply must converge on BOTH without per-app heuristics:
spec-correct char lengths + geometric tail-repair inside the budget.

Fake widget here reproduces the byte-cut semantics; no live soffice needed.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atspi_inject as ai  # noqa: E402

RU = ("У Лукоморья дуб зелёный, златая цепь на дубе том, и днём, и ночью "
      "кот учёный Всё ходит по цепи кругом")


class FakeText:
    def __init__(self, w):
        self.w = w

    def getText(self, a, b):
        t = self.w.text
        if b < 0:
            return t[max(0, a):]
        return t[a:b]


class FakeEditable:
    def __init__(self, w):
        self.w = w

    def insertText(self, pos, s, n_chars):
        # Writer quirk: n_chars is a BYTE budget; cut mid-sequence -> U+FFFD
        budget = s.encode()[:n_chars]
        landed = budget.decode("utf-8", errors="replace")
        self.w.text = self.w.text[:pos] + landed + self.w.text[pos:]

    def deleteText(self, a, b):
        self.w.text = self.w.text[:a] + self.w.text[b:]


class FakeAcc:
    def __init__(self):
        self.text = ""

    def queryText(self):
        return FakeText(self)

    def queryEditableText(self):
        return FakeEditable(self)

    def queryComponent(self):
        raise RuntimeError("no component")  # Patcher tolerates

    def getRoleName(self):
        return "paragraph"


fails = 0


def case(label, acc, want, budget=1.5):
    global fails
    p = ai.Patcher(acc, anchor=0)
    t0 = time.perf_counter()
    r = p.apply(want, budget_s=budget)
    span = p.our_span()
    ok = span == want
    fffd = "\ufffd" in acc.text
    el = time.perf_counter() - t0
    status = "PASS" if (ok and not fffd and r["verify"]) else "FAIL"
    if status == "FAIL":
        fails += 1
    print(f"{status}: {label} — landed {len(span)}/{len(want)} verify={r['verify']} "
          f"repaired={r['repaired']} fffd={'YES' if fffd else 'no'} "
          f"{el*1000:.0f}ms")
    if not ok:
        print("   tail:", repr(span[-20:]))


# 1. byte-quirk widget, cyrillic-heavy text (the field case)
case("writer byte-cut converges", FakeAcc(), RU)

# 2. pure ASCII (byte==char): must land in ONE insert, no repair churn
acc2 = FakeAcc()
p2 = ai.Patcher(acc2, anchor=0)
r2 = p2.apply("hello world dictation", budget_s=1.5)
ok2 = acc2.text == "hello world dictation" and r2["repaired"] == 0
print(f"{'PASS' if ok2 else 'FAIL'}: ascii single-insert "
      f"(repaired={r2['repaired']})")
if not ok2:
    fails += 1

# 3. incremental partials then final (streaming pattern on quirk widget)
acc3 = FakeAcc()
p3 = ai.Patcher(acc3, anchor=0)
words = RU.split(" ")
grown = ""
for w in words[:8]:
    grown = (grown + " " + w).strip()
    p3.apply(grown, budget_s=0.12)   # partials: small budget, may lag
r3 = p3.apply(RU, budget_s=1.5)      # final: full repair
ok3 = p3.our_span() == RU
print(f"{'PASS' if ok3 else 'FAIL'}: streaming partials -> final converges "
      f"(verify={r3['verify']} repaired={r3['repaired']})")
if not ok3:
    fails += 1
    print("   tail:", repr(p3.our_span()[-20:]))

# 4. anchor>0 (append after existing user text) on quirk widget
acc4 = FakeAcc()
acc4.text = "Заметка пользователя. "
p4 = ai.Patcher(acc4, anchor=len(acc4.text))
r4 = p4.apply(RU, budget_s=1.5)
ok4 = acc4.text == "Заметка пользователя. " + RU and p4.our_span() == RU
print(f"{'PASS' if ok4 else 'FAIL'}: anchored append byte-cut repair")
if not ok4:
    fails += 1
    print("   buffer:", repr(acc4.text[-30:]))

print(f"\n=== writer-quirk test: {4 - fails}/4 PASS ===")
sys.exit(0 if fails == 0 else 1)
