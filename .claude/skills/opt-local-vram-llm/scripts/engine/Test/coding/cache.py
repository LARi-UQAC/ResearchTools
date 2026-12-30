# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

from collections import OrderedDict
class Cache:
    def __init__(self, capacity, ttl): self.c, self.t, self.d = capacity, ttl, OrderedDict()
    def _purge(self, now):
        for k in [k for k, (v, e) in self.d.items() if now >= e]: del self.d[k]
    def get(self, key, now):
        self._purge(now)
        if key not in self.d: return None
        self.d.move_to_end(key); return self.d[key][0]
    def put(self, key, value, now):
        self._purge(now)
        if self.c <= 0: return
        if key in self.d: del self.d[key]
        elif len(self.d) >= self.c: self.d.popitem(last=False)
        self.d[key] = (value, now + self.t)
    def size(self, now): self._purge(now); return len(self.d)
