# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

from fractions import Fraction


def count_unstable(coefficients):
    p = [Fraction(c) for c in coefficients]
    while p and p[0] == 0:
        p.pop(0)
    if not p:
        raise ValueError('zero polynomial')
    for k in range(1, 200):
        q = shift(p, Fraction(1, 10 ** 6 + 7919 * k))
        n = routh(q)
        if n is not None:
            return n
    raise ValueError('no result')


def shift(p, e):
    p = list(p)
    for i in range(1, len(p)):
        for j in range(1, len(p) - i + 1):
            p[j] += e * p[j - 1]
    return p


def routh(p):
    a, b = p[0::2], p[1::2]
    b = b + [Fraction(0)] * (len(a) - len(b))
    first = [a[0]]
    for _ in range(len(p) - 1):
        if b[0] == 0:
            return None
        first.append(b[0])
        a, b = b, [a[i + 1] - a[0] * b[i + 1] / b[0] for i in range(len(a) - 1)] + [Fraction(0)]
    return sum(x * y < 0 for x, y in zip(first, first[1:]))
