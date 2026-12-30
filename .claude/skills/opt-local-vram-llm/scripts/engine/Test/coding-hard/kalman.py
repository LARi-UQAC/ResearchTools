# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

class Tracker:
    def __init__(self, q, r, p0, gate=None):
        self.q, self.r, self.gate = q, r, gate
        self.x, self.v, self.rejected = 0.0, 0.0, 0
        self.a, self.b, self.c = float(p0), 0.0, float(p0)

    @property
    def covariance(self):
        return ((self.a, self.b), (self.b, self.c))

    def step(self, z, dt):
        self.x += self.v * dt
        self.a += 2 * dt * self.b + dt * dt * self.c + self.q * dt ** 4 / 4
        self.b += dt * self.c + self.q * dt ** 3 / 2
        self.c += self.q * dt * dt
        if z is not None:
            y, s = z - self.x, self.a + self.r
            if self.gate is not None and y * y / s > self.gate:
                self.rejected += 1
            else:
                k, h = self.a / s, self.b / s
                self.x += k * y
                self.v += h * y
                self.c -= h * self.b
                self.b *= 1 - k
                self.a *= 1 - k
        return self.x, self.v
