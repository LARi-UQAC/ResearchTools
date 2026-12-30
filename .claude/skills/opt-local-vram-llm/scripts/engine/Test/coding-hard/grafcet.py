# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

def run_grafcet(initial, transitions, inputs):
    active, before, out = set(initial), {}, []
    for now in inputs:
        edges = {k for k, v in now.items() if v and not before.get(k)}
        for turn in range(101):
            def true(c):
                if c == '':
                    return True
                if c[0] == '!':
                    return not now.get(c[1:])
                if c[0] == '^':
                    return turn == 0 and c[1:] in edges
                return bool(now.get(c))
            fired = [t for t in transitions if set(t[0]) <= active and true(t[1])]
            if not fired:
                break
            if turn == 100:
                raise ValueError('unstable')
            off = {s for t in fired for s in t[0]}
            on = {s for t in fired for s in t[2]}
            active = (active - off) | on
        before = now
        out.append(tuple(sorted(active)))
    return out
