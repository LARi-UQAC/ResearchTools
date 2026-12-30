# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

import math


def synchronize(moves):
    if any(v <= 0 or a <= 0 for _, v, a in moves):
        raise ValueError('limits must be positive')
    total = 0.0
    for d, v, a in moves:
        d = abs(d)
        total = max(total, 2 * math.sqrt(d / a) if d <= v * v / a else d / v + v / a)
    out = []
    for d, v, a in moves:
        root = math.sqrt(max(0.0, (a * total) ** 2 - 4 * a * abs(d)))
        s = 2 * abs(d) / (total + root / a) if d else 0.0
        out.append((s / a, math.copysign(s, d) if d else 0.0))
    return total, out
