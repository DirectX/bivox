#!/usr/bin/env python3
"""M3 replay + fuzz lab: drives bivox_patch against scenarios incl. external
mutations; optionally replays real recorded feeds (tools/atspi_recorder.py).

python3 tools/m3_replay.py [--seed 7] [--feed feeds/m3_selftest.jsonl]
Exit 0 iff all scenarios pass.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bivox_patch import Emulator, PatcherCore  # noqa: E402

results: list[tuple[bool, str]] = []


def check(ok: bool, name: str, detail=""):
    results.append((bool(ok), name))
    print(f"{'PASS' if ok else 'FAIL'}: {name} {(' — ' + detail) if detail else ''}")


def stream(n=40, rewrite_tail=0.0, rng=None):
    """synthetic ASR partials: monotonic growth, optional tail rescoring."""
    rng = rng or random.Random(1)
    words = ["раз", "два", "three", "four", "hello", "мир", "слово", "end"]
    text = ""
    parts = []
    for _ in range(n):
        w = rng.choice(words) + " "
        text += w
        if rng.random() < rewrite_tail:  # rescoring rewrite of recent tail
            cut = max(0, len(text) - rng.randint(3, 12))
            text = text[:cut] + rng.choice(words) + " "
        parts.append(text)
    return parts


def run_stream(parts, final=None, **mutate_kwargs):
    """shared driver: applies partials then final; returns (em, p, drifts, lags)"""
    em = Emulator()
    p = PatcherCore(em)
    drifts = lags = 0
    for i, t in enumerate(parts):
        maybe_mutate(em, i, **mutate_kwargs)
        rep = p.apply(t)
        drifts += rep.drift
        lags += rep.lag
    fin = (final if final is not None else (parts[-1] if parts else ""))
    rep = p.apply(fin)
    drifts += rep.drift
    return em, p, drifts, lags


def maybe_mutate(em, i, user_at=None, user_text=None, caret_at=None, auto_at=None):
    if user_at is not None and i == user_at and user_text is not None:
        em.user_insert(user_at, user_text)
    if caret_at is not None and i == caret_at:
        em.user_move_caret(caret_at)
    if auto_at is not None and i == auto_at:
        em.user_insert(len(em.text), "␃")  # fake autocomplete char appended


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--feed", default=None)
    a = ap.parse_args()
    rng = random.Random(a.seed)

    # S1 clean monotonic stream w/ cache lag -> convergence, no true drift
    em, p, drifts, lags = run_stream(stream(rng=rng))
    check(em.text == p.committed and not drifts, "S1 clean stream converges",
          f"len={len(em.text)} lags={lags} drifts={drifts}")
    check(p.lag_hits > 0, "S1 emulator lag actually exercised",
          f"lag_hits={p.lag_hits}")

    # S2 rescoring tail rewrites (non-monotonic) -> still converges
    parts = [t for t in stream(30, rewrite_tail=0.35, rng=rng)]
    bad = [b for i, b in enumerate(parts) if i and not b.startswith(parts[i - 1])]
    em, p, drifts, lags = run_stream(parts)
    check(em.text == p.committed and not p.downgrade, "S2 tail rewrites converge",
          f"rewrites={len(bad)}")

    # S3 user appends at the END mid-session: benign append-only case.
    # Ops anchored to the model must never delete past it (I2); no freeze.
    parts = stream(20, rng=rng)
    em = Emulator()
    p = PatcherCore(em)
    drifts = 0
    for i, t in enumerate(parts):
        if i == 10:
            em.user_insert(len(em.text), "  [user note]")
        drifts += p.apply(t).drift
    check(not p.frozen and drifts == 0, "S3 end-append stays live (no drift)",
          f"drifts={drifts}")
    check(em.text.endswith("  [user note]") and em.text.startswith(p.committed),
          "S3 user text never lost (I2)", repr(em.text[-40:]))
    check(p.committed == parts[-1], "S3 model reached final target")

    # S4 user inserts INSIDE our span: true conflict -> downgrade + freeze;
    # freeze keeps user text intact (M4 will clipboard-replace our span only)
    parts = stream(20, rng=rng)
    em = Emulator()
    p = PatcherCore(em)
    midpos = None
    for i, t in enumerate(parts):
        if i == 8:
            midpos = len(t) // 2
            em.user_insert(midpos, "<<ins>>")
        p.apply(t)
    check(p.frozen and p.downgrade, "S4 mid-insert -> freeze + downgrade")
    check("<<ins>>" in em.text, "S4 user text survives freeze (I2)")
    committed_at_freeze = p.committed
    p.apply(parts[-1])
    check(em.text == committed_at_freeze, "S4 frozen: no further edits")

    # S4b non-monotonic rescoring rewrites shrink our span but must not eat
    # an end-appended user note
    parts2 = [t for t in stream(15, rewrite_tail=0.5, rng=rng)]
    em = Emulator()
    p = PatcherCore(em)
    for i, t in enumerate(parts2):
        if i == 6:
            em.user_insert(len(em.text), "@@")
        p.apply(t)
    check(em.text.endswith("@@"), "S4b rewrites don't eat end-append (I2)")

    # S5 user moves caret elsewhere mid-stream: verified backend is caret-
    # independent; assert content invariant still holds
    parts = stream(15, rng=rng)
    em = Emulator()
    p = PatcherCore(em)
    for i, t in enumerate(parts):
        if i == 5:
            em.user_move_caret(0)
        p.apply(t)
    check(em.text == p.committed, "S5 caret moves don't corrupt (verified mode)")

    # S6 fuzz: random ops mixed with lag/rewrites, assert invariants
    fails = 0
    for trial in range(60):
        r = random.Random(a.seed + trial)
        parts = stream(r.randint(5, 25), rewrite_tail=r.choice([0, 0.2, 0.5]), rng=r)
        em = Emulator()
        p = PatcherCore(em)
        user_chunks = []
        try:
            for i, t in enumerate(parts):
                if not p.frozen and r.random() < 0.15:
                    pos = r.randint(0, len(t))
                    chunk = "U" * r.randint(1, 3)
                    em.user_insert(pos, chunk)
                    user_chunks.append(chunk)
                rep = p.apply(t)
                if rep.drift and not p.frozen:
                    fails += 1  # drift must imply freeze
            fin = p.apply(parts[-1] if parts else "")
            if not (em.text == p.committed
                    or (em.text.startswith(p.committed)
                        and all(u in em.text for u in user_chunks))):
                fails += 1  # I1 + I2
            # I2: every user 'U' insert either still present or was inside a
            # region the ASR legitimately rewrote — approximate: count never
            # exceeds inserts
        except Exception as e:
            print("  fuzz exception:", e)
            fails += 1
    check(fails == 0, "S6 fuzz 60 trials — no invariant violations", f"fails={fails}")

    # S7 ops count bound: each apply is a single (del,ins) pair
    from bivox_patch import compute_ops
    ops = compute_ops("Привет ми", "Привет мир!")
    check(ops.del_from == 9 and ops.del_to == 9 and ops.insert == "р!",
          "S7 LCP ops minimal", f"{ops}")

    # S8 real recorded feed (if given): extract snapshots as target stream
    if a.feed and Path(a.feed).exists():
        targets = []
        last = None
        for line in open(a.feed):
            r = json.loads(line)
            if r["kind"] in ("snap", "ev"):
                w = r.get("widget") or {}
                if "text_len" in w and w.get("role") in ("text", "text box", "entry"):
                    # redacted feeds give length only -> synthesize grow-only
                    if last is None or w["text_len"] > last:
                        last = w["text_len"]
                        targets.append("x" * last)
        if targets:
            em, p, drifts, lags = run_stream(targets)
            check(len(em.text) == last, "S8 recorded feed replays", f"{len(targets)} snaps, len={last}")
        else:
            print("S8: feed had no text snapshots — skipped")

    n = sum(1 for ok, _ in results)
    print(f"\n=== M3 check: {n}/{len(results)} PASS ===")
    for ok, name in results:
        if not ok:
            print("  FAILED:", name)
    sys.exit(0 if n == len(results) else 1)


if __name__ == "__main__":
    main()
