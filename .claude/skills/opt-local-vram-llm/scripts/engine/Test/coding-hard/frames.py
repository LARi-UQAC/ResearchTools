# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

class Decoder:
    def __init__(self):
        self.errors = 0
        self.data = None
        self.escape = False
        self.skip = False

    def feed(self, chunk):
        out = []
        for b in chunk:
            if b == 0x7E:
                if self.skip:
                    pass
                elif self.escape:
                    self.errors += 1
                elif self.data:
                    d = bytes(self.data)
                    if len(d) >= 3 and crc(d[:-2]) == d[-2] * 256 + d[-1]:
                        out.append((d[0], d[1:-2]))
                    else:
                        self.errors += 1
                self.data, self.escape, self.skip = bytearray(), False, False
            elif self.data is None or self.skip:
                continue
            elif b == 0x7D and not self.escape:
                self.escape = True
            else:
                self.data.append(b ^ 0x20 if self.escape else b)
                self.escape = False
                if len(self.data) > 260:
                    self.errors += 1
                    self.skip = True
        return out


def crc(data):
    r = 0xFFFF
    for b in data:
        r ^= b << 8
        for _ in range(8):
            r = (r << 1 ^ 0x1021 if r & 0x8000 else r << 1) & 0xFFFF
    return r
