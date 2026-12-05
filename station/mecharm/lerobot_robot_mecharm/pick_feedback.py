"""Timestamped evidence at a measured seal edge and after basket release."""
import math
from numbers import Real


def finite(value):
    return isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)


def verified_seal(samples, seal_time_s, sample_period_s):
    """Samples end at the first positive vacuum edge, in one acquisition clock."""
    if not finite(seal_time_s) or not finite(sample_period_s) or not 0 < sample_period_s <= .020:
        return False
    start = previous = None
    max_gap = 1.5 * sample_period_s
    if not isinstance(samples, (list, tuple)):
        return False
    for row in samples:
        if not isinstance(row, dict):
            return False
        t = row.get("time_s")
        if not finite(t) or t > seal_time_s or previous is not None and t <= previous:
            return False
        loaded = (row.get("pump_on") is True
                  and all(finite(row.get(k)) for k in ("force_n", "segments", "span_mm", "gap_mm"))
                  and row["force_n"] > 0 and row["segments"] in range(2, 17)
                  and row["span_mm"] >= 3 and row["gap_mm"] <= 0)
        if not loaded:
            start = None
        elif start is None or t - previous > max_gap:
            start = t
        previous = t
    return (start is not None and seal_time_s - previous <= max_gap
            and previous - start >= .1 - 1e-9)


class BasketEvidence:
    """Observe the selected fruit continuously from release through withdrawal.

    The producer tracks the same fruit in the registered red basket. Any loss of
    containment after entry invalidates this delivery, including during pick two.
    """
    def __init__(self, release_time_s, sample_period_s):
        if not finite(release_time_s) or not finite(sample_period_s) or not 0 < sample_period_s <= .1:
            raise ValueError("Basket evidence needs a timed release and a measured observation cadence")
        self.release = release_time_s
        self.max_gap = 1.5 * sample_period_s
        self.last = self.quiet_since = None
        self.entered = self.invalid = self.withdrawn = False

    def observe(self, t, *, inside_red, settled, detached, withdrawal_mm):
        previous = self.release if self.last is None else self.last
        if (not finite(t) or t < self.release or self.last is not None and t <= self.last
                or t - previous > self.max_gap or not finite(withdrawal_mm)
                or any(type(v) is not bool for v in (inside_red, settled, detached))):
            self.invalid = True
            return
        self.last = t
        if self.entered and not inside_red:
            self.invalid = True
        self.entered |= inside_red
        if not detached:
            self.invalid = True
        self.withdrawn |= withdrawal_mm >= 20
        if inside_red and detached and settled:
            if self.quiet_since is None:
                self.quiet_since = t
        else:
            self.quiet_since = None

    def confirmed(self, now):
        return (not self.invalid and self.withdrawn and self.quiet_since is not None
                and finite(now) and 0 <= now - self.last <= self.max_gap
                and self.last - self.quiet_since >= 1. - 1e-9)
