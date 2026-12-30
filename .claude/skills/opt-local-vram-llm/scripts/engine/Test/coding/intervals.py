# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

import heapq
def assign_rooms(meetings):
    res = [None] * len(meetings); busy = []; free = []; n = 0
    for i in sorted(range(len(meetings)), key=lambda i: (meetings[i][0], i)):
        s, e = meetings[i]
        if e <= s: raise ValueError('interval')
        while busy and busy[0][0] <= s: heapq.heappush(free, heapq.heappop(busy)[1])
        if free: r = heapq.heappop(free)
        else: r = n; n += 1
        res[i] = r; heapq.heappush(busy, (e, r))
    return res
