# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

import math


def solve_arm(l1, l2, x, y, limits, current):
    d = math.hypot(x, y)
    if d > l1 + l2 + 1e-9 or d < abs(l1 - l2) - 1e-9:
        return None
    c = max(-1.0, min(1.0, (d * d - l1 * l1 - l2 * l2) / (2 * l1 * l2)))
    best = None
    for b in (math.acos(c), -math.acos(c)):
        a = math.atan2(y, x) - math.atan2(l2 * math.sin(b), l1 + l2 * math.cos(b))
        for i in turns(a, limits[0]):
            for j in turns(b, limits[1]):
                cost = max(abs(i - current[0]), abs(j - current[1]))
                if best is None or cost < best[0]:
                    best = (cost, i, j)
    return best and best[1:]


def turns(angle, limit):
    k = math.ceil((limit[0] - angle) / (2 * math.pi) - 1e-12)
    while angle + 2 * math.pi * k <= limit[1] + 1e-9:
        yield angle + 2 * math.pi * k
        k += 1
