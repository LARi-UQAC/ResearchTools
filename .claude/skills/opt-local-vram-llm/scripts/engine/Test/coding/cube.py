# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

def apply_moves(state, moves):
    N = 3
    # position and normal of each sticker, faces U R F D L B
    st = []
    for f in range(6):
        for r in range(3):
            for c in range(3):
                x, y = c - 1, 1 - r
                p = {0: (x, 1, -y), 1: (1, y, -x), 2: (x, y, 1), 3: (x, -1, y), 4: (-1, y, x), 5: (-x, y, -1)}[f]
                n = {0: (0, 1, 0), 1: (1, 0, 0), 2: (0, 0, 1), 3: (0, -1, 0), 4: (-1, 0, 0), 5: (0, 0, -1)}[f]
                st.append((p, n))
    idx = {s: i for i, s in enumerate(st)}
    rot = {'x': lambda v: (v[0], v[2], -v[1]), 'y': lambda v: (-v[2], v[1], v[0]), 'z': lambda v: (v[1], -v[0], v[2])}
    face = {'R': ('x', 0, 1, 1), 'L': ('x', 0, -1, 3), 'U': ('y', 1, 1, 1), 'D': ('y', 1, -1, 3), 'F': ('z', 2, 1, 1), 'B': ('z', 2, -1, 3)}
    s = list(state)
    for m in moves.split():
        ax, i, side, k = face[m[0]]
        k = k * (3 if m[1:] == "'" else 2 if m[1:] == '2' else 1) % 4
        for _ in range(k):
            t = s[:]
            for j, (p, n) in enumerate(st):
                if p[i] == side:
                    t[idx[(rot[ax](p), rot[ax](n))]] = s[j]
            s = t
    return ''.join(s)
