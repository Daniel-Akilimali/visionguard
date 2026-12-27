"""One-Euro filter: smooths jitter when still, stays responsive when moving."""
from __future__ import annotations

import math


class OneEuro:
    def __init__(self, min_cutoff: float = 1.0, beta: float = 0.02, d_cutoff: float = 1.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.reset()

    def reset(self) -> None:
        self._t: float | None = None
        self._x = self._dx = 0.0

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, x: float, t: float) -> float:
        # A long gap means the old state is unrelated to the new sample.
        if self._t is None or t - self._t > 1.0:
            self._t, self._x, self._dx = t, x, 0.0
            return x
        dt = max(t - self._t, 1e-3)
        a_d = self._alpha(self.d_cutoff, dt)
        self._dx += a_d * ((x - self._x) / dt - self._dx)
        a = self._alpha(self.min_cutoff + self.beta * abs(self._dx), dt)
        self._x += a * (x - self._x)
        self._t = t
        return self._x


class VectorSmoother:
    def __init__(self, n: int, smoothing: float, beta: float):
        # smoothing 0..1 maps to a cutoff of 6 Hz (responsive) .. 0.6 Hz (smooth)
        cutoff = 6.0 * (0.1 ** smoothing)
        self._filters = [OneEuro(cutoff, beta) for _ in range(n)]

    def __call__(self, values: tuple[float, ...], t: float) -> tuple[float, ...]:
        return tuple(f(v, t) for f, v in zip(self._filters, values))

    def reset(self) -> None:
        for f in self._filters:
            f.reset()
