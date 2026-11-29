"""BiVox M3: pure text-patching engine + AT-SPI widget emulator.

Framework-free, deterministic, replay/fuzz-testable. The real injector
(tools/atspi_inject.py) mirrors this logic; this module is its spec.

Invariants (asserted by m3_replay.py):
  I1 convergence   — absent external interference, widget.text == target
  I2 no corruption — user-inserted text is never deleted; ASR text never doubled
  I3 bounded ops   — one (del,ins) op pair per apply()
  I4 lag tolerance — prefix-lag readbacks never classified as true drift
  I5 drift policy  — non-prefix mismatch => adopt reality + downgrade flag
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Ops:
    del_from: int
    del_to: int
    insert: str

    @property
    def empty(self) -> bool:
        return self.del_from == self.del_to and not self.insert


def compute_ops(committed: str, target: str) -> Ops:
    """LCP diff: rewrite only the changed tail."""
    n = 0
    m = min(len(committed), len(target))
    while n < m and committed[n] == target[n]:
        n += 1
    return Ops(n, len(committed), target[n:])


@dataclass
class Emulator:
    """Fake EditableText with a deliberately lagging a11y readback cache
    (models GTK4 async a11y updates) and external mutation support."""
    text: str = ""
    caret: int = 0
    # cache lag: reads return text truncated by `lag_chars` for `lag_calls`
    lag_calls: int = 0
    lag_chars: int = 0

    # --- widget API (what AT-SPI EditableText gives us) -------------------
    def insert_text(self, pos: int, s: str) -> None:
        pos = max(0, min(pos, len(self.text)))
        self.text = self.text[:pos] + s + self.text[pos:]
        self.caret = pos + len(s)
        self._bump_lag(len(s))

    def delete_text(self, a: int, b: int) -> None:
        a, b = max(0, min(a, len(self.text))), max(0, min(b, len(self.text)))
        if a < b:
            self._bump_lag(b - a)
            self.text = self.text[:a] + self.text[b:]
            self.caret = max(0, min(self.caret, len(self.text)))

    def set_caret(self, pos: int) -> None:
        self.caret = max(0, min(pos, len(self.text)))

    def get_text(self) -> str:
        if self.lag_calls > 0:
            self.lag_calls -= 1
            return self.text[: max(0, len(self.text) - self.lag_chars)]
        return self.text

    def _bump_lag(self, n: int) -> None:
        # real GTK4: lag grows with insert size, clears quickly
        self.lag_calls = 1
        self.lag_chars = min(n, max(1, n // 2)) if n >= 6 else 0

    # --- external world ---------------------------------------------------
    def user_insert(self, pos: int, s: str) -> None:
        self.insert_text(pos, s)

    def user_move_caret(self, pos: int) -> None:
        self.set_caret(pos)


@dataclass
class ApplyReport:
    ok: bool = False
    lag: bool = False      # readback prefix-lag (benign)
    drift: bool = False    # true desync (external conflict)
    ops: Ops | None = None


@dataclass
class PatcherCore:
    """Verified-backend patcher state machine (single source of truth).

    Policy (learned in M3):
      * readback is settled first (GTK4 a11y cache lags inserts by ~1 read);
      * `committed` is OUR model; the widget may hold extra user text. Ops are
        anchored to the model, so user appends after our tail are never
        deleted (they shift right as we insert at model positions);
      * a non-prefix mismatch = true external conflict -> downgrade + freeze
        live ops (M4 will finish via clipboard-replace of our own span).
    """
    widget: Emulator
    committed: str = ""
    frozen: bool = False             # stop live patching after true drift
    downgrade: bool = False          # -> clipboard-final policy (M4)
    lag_hits: int = 0                # readbacks that were mid-settle
    history: list[ApplyReport] = field(default_factory=list)

    def _read_stable(self) -> str:
        a = self.widget.get_text()
        b = self.widget.get_text()
        if a != b:
            self.lag_hits += 1
        if (b.startswith(a) or a.startswith(b)):
            return max(a, b, key=len)  # cache settled: take the longer read
        return b

    def apply(self, target: str) -> ApplyReport:
        rep = ApplyReport()
        if self.frozen:
            rep.lag = True  # no-op
            return rep
        actual = self._read_stable()
        if actual == self.committed:
            base = self.committed
        elif self.committed.startswith(actual):
            rep.lag = True          # pure cache truncation: trust model
            base = self.committed
        elif actual.startswith(self.committed):
            rep.lag = True          # user appended beyond our tail: keep it
            base = self.committed   # ops anchored to model; suffix survives
        else:
            rep.drift = True        # true conflict (mid-insert / rewrite)
            self.downgrade = self.frozen = True
            self.committed = actual
            self.history.append(rep)
            return rep
        ops = compute_ops(base, target)
        if not ops.empty:
            self.widget.delete_text(ops.del_from, ops.del_to)
            if ops.insert:
                self.widget.insert_text(ops.del_from, ops.insert)
        read = self._read_stable()
        rep.ok = read == target or (target in read and read.startswith(target))
        if not rep.ok and (read.startswith(target) or target.startswith(read)):
            rep.lag = True          # still settling; model keeps target
        self.committed = target
        self.history.append(rep)
        return rep
