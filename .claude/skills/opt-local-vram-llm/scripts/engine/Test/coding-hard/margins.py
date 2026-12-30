# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

import math


def stability_margins(num, den, delay):
    def g(w):
        s = complex(0, w)
        n = d = 0
        for c in num:
            n = n * s + c
        for c in den:
            d = d * s + c
        t = -w * delay
        return n / d * complex(math.cos(t), math.sin(t))

    def zero(f, a, b):
        fa = f(a)
        for _ in range(100):
            m = math.sqrt(a * b)
            fm = f(m)
            if (fa < 0) == (fm < 0):
                a, fa = m, fm
            else:
                b = m
        return math.sqrt(a * b)

    size, turn = (lambda w: abs(g(w)) - 1), (lambda w: g(w).imag)
    grid = [10 ** (-4 + 8 * i / 40000) for i in range(40001)]
    values = [g(w) for w in grid]
    gains, phases = [], []
    for i in range(40000):
        a, b, u, v = grid[i], grid[i + 1], values[i], values[i + 1]
        if (abs(u) - 1 < 0) != (abs(v) - 1 < 0):
            z = g(zero(size, a, b))
            d = 180 + math.degrees(math.atan2(z.imag, z.real))
            phases.append(d - 360 if d > 180 else d)
        if (u.imag < 0) != (v.imag < 0) and u.real < 0 and v.real < 0:
            gains.append(1 / abs(g(zero(turn, a, b))))
    return (min(gains) if gains else None, min(phases) if phases else None)
