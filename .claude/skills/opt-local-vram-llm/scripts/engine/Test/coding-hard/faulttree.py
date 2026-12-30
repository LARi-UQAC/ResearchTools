# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

from itertools import combinations, product


def analyse(gates, probabilities, top):
    memo = {}

    def least(sets):
        out = []
        for s in sorted(set(sets), key=len):
            if not any(o <= s for o in out):
                out.append(s)
        return out

    def cuts(name):
        if name in probabilities:
            return [frozenset([name])]
        if name not in memo:
            kind, inputs = gates[name]
            k = len(inputs) if kind == 'and' else 1 if kind == 'or' else kind
            found = []
            for group in combinations([cuts(i) for i in inputs], k):
                part = [frozenset()]
                for options in group:
                    part = least([a | b for a in part for b in options])
                found += part
            memo[name] = least(found)
        return memo[name]

    result = cuts(top)
    events = sorted(set().union(*result))
    total = 0.0
    for state in product((False, True), repeat=len(events)):
        failed = {e for e, s in zip(events, state) if s}
        if any(c <= failed for c in result):
            p = 1.0
            for e in events:
                p *= probabilities[e] if e in failed else 1 - probabilities[e]
            total += p
    return sorted((tuple(sorted(c)) for c in result), key=lambda c: (len(c), c)), total
