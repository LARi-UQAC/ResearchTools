# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

import math


def segment_distance(p1, q1, p2, q2):
    def dot(a, b):
        return sum(x * y for x, y in zip(a, b))

    def sub(a, b):
        return [x - y for x, y in zip(a, b)]

    def clamp(x):
        return min(1.0, max(0.0, x))

    u, v, r = sub(q1, p1), sub(q2, p2), sub(p1, p2)
    a, e, f, c = dot(u, u), dot(v, v), dot(v, r), dot(u, r)
    if a == 0 and e == 0:
        return math.sqrt(dot(r, r))
    if a == 0:
        s, t = 0.0, clamp(f / e)
    elif e == 0:
        s, t = clamp(-c / a), 0.0
    else:
        b = dot(u, v)
        n = a * e - b * b
        s = clamp((b * f - c * e) / n) if n > 1e-12 * a * e else 0.0
        t = (b * s + f) / e
        if t < 0:
            t, s = 0.0, clamp(-c / a)
        elif t > 1:
            t, s = 1.0, clamp((b - c) / a)
    w = [r[i] + s * u[i] - t * v[i] for i in range(3)]
    return math.sqrt(dot(w, w))
