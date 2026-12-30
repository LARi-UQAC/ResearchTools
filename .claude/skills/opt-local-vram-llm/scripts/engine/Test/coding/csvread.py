# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

def parse_csv(text):
    rows, row, f = [], [], []; q = False; i = 0; started = False
    while i < len(text):
        c = text[i]
        if q:
            if c == '"':
                if text[i + 1:i + 2] == '"': f.append('"'); i += 1
                else: q = False
            else: f.append(c)
        elif c == '"' and not f: q = True; started = True
        elif c == ',': row.append(''.join(f)); f = []; started = True
        elif c in '\r\n':
            if c == '\r' and text[i + 1:i + 2] == '\n': i += 1
            row.append(''.join(f)); rows.append(row); row, f = [], []; started = False
        else: f.append(c); started = True
        i += 1
    if q: raise ValueError('quote')
    if started or f or row: row.append(''.join(f)); rows.append(row)
    return rows
