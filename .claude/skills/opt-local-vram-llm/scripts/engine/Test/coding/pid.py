# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

class PID:
    def __init__(self, kp, ki, kd, dt, low, high): self.g = (kp, ki, kd, dt, low, high); self.reset()
    def reset(self): self.i = 0.0; self.y = None
    def step(self, setpoint, measure):
        kp, ki, kd, dt, lo, hi = self.g; e = setpoint - measure
        d = 0.0 if self.y is None else -kd * (measure - self.y) / dt
        self.y = measure; i = self.i + ki * e * dt; u = kp * e + i + d
        if (u > hi and e > 0) or (u < lo and e < 0): u = kp * e + self.i + d
        else: self.i = i
        return min(hi, max(lo, u))
