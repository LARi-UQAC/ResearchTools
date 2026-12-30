# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

from functools import lru_cache
def full_match(pattern, text):
    items = []; i = 0
    while i < len(pattern):
        if pattern[i] == '\\': a = ('c', pattern[i + 1]); i += 2
        elif pattern[i] == '.': a = ('.',); i += 1
        elif pattern[i] == '[':
            j = i + 1; neg = pattern[j] == '^'; j += neg; s = set()
            while pattern[j] != ']':
                if pattern[j + 1] == '-' and pattern[j + 2] != ']': s |= {chr(k) for k in range(ord(pattern[j]), ord(pattern[j + 2]) + 1)}; j += 3
                else: s.add(pattern[j]); j += 1
            a = ('s', neg, frozenset(s)); i = j + 1
        else: a = ('c', pattern[i]); i += 1
        q = ''
        if i < len(pattern) and pattern[i] in '*+?': q = pattern[i]; i += 1
        items.append((a, q))
    def ok(a, c): return a[0] == '.' or (a[0] == 'c' and a[1] == c) or (a[0] == 's' and (c in a[2]) != a[1])
    @lru_cache(None)
    def m(p, t):
        if p == len(items): return t == len(text)
        a, q = items[p]; hit = t < len(text) and ok(a, text[t])
        if q == '': return hit and m(p + 1, t + 1)
        if q == '?': return m(p + 1, t) or (hit and m(p + 1, t + 1))
        if q == '+': return hit and (m(p + 1, t + 1) or m(p, t + 1))
        return m(p + 1, t) or (hit and m(p, t + 1))
    return m(0, 0)
