"""Deterministic statistics for trend prediction (FIXORA phase 8). Plain least squares, no learned model."""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Fit:
    n: int
    slope: float  # units per x-unit (minutes)
    intercept: float
    r2: float  # share of the variance the straight line explains (0 for a perfectly flat series)
    se_slope: float  # standard error of the slope
    t: float  # slope / se_slope

    def at(self, x: float) -> float:
        return self.intercept + self.slope * x


def linear_fit(xs: list[float], ys: list[float]) -> Fit | None:
    """Ordinary least squares y = a + b·x. None when fewer than 3 points or all x are equal."""
    n = len(xs)
    if n < 3 or n != len(ys):
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    intercept = my - slope * mx
    ss_tot = sum((y - my) ** 2 for y in ys)
    sse = sum((y - (intercept + slope * x)) ** 2 for x, y in zip(xs, ys))
    r2 = max(0.0, 1 - sse / ss_tot) if ss_tot > 0 else 0.0
    se = math.sqrt(sse / (n - 2) / sxx)
    t = slope / se if se > 0 else (math.inf if slope > 0 else -math.inf if slope < 0 else 0.0)
    return Fit(n, slope, intercept, r2, se, t)


def percentile(values: list[float], q: float) -> float:
    """Nearest-rank percentile (q in 0..100) of a non-empty list."""
    s = sorted(values)
    return s[max(0, math.ceil(q / 100 * len(s)) - 1)]
