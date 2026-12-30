# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

import heapq
def cheapest_route(grid, start, goal, turn_cost):
    H, W = len(grid), len(grid[0])
    if start == goal: return 0
    best = {}; q = [(0, start[0], start[1], -1)]
    while q:
        c, r, k, d = heapq.heappop(q)
        if (r, k) == goal: return c
        if best.get((r, k, d), 1e18) < c: continue
        for e, (a, b) in enumerate(((0, 1), (1, 0), (0, -1), (-1, 0))):
            y, x = r + a, k + b
            if 0 <= y < H and 0 <= x < W and grid[y][x] is not None:
                n = c + grid[y][x] + (turn_cost if d not in (-1, e) else 0)
                if n < best.get((y, x, e), 1e18): best[(y, x, e)] = n; heapq.heappush(q, (n, y, x, e))
    return None
