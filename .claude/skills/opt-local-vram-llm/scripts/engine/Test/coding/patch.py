# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

import re
def apply_patch(source, patch):
    src = source.split('\n'); out = []; pos = 0; lines = patch.split('\n'); i = 0
    while i < len(lines):
        m = re.match(r'@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@', lines[i])
        if not m: i += 1; continue
        a = int(m[1]); n = 1 if m[2] is None else int(m[2]); k = 1 if m[4] is None else int(m[4]); start = a if n == 0 else a - 1
        if start < pos or start > len(src): raise ValueError('hunk')
        out += src[pos:start]; pos = start; i += 1
        while n > 0 or k > 0:
            if i >= len(lines): raise ValueError('truncated')
            l = lines[i]; i += 1; op, body = l[:1] or ' ', l[1:]
            if op == '\\': continue
            if op in ' -':
                if pos >= len(src) or src[pos] != body: raise ValueError('context')
                pos += 1; n -= 1
            if op in ' +': out.append(body); k -= 1
            if op not in ' +-': raise ValueError('line')
    return '\n'.join(out + src[pos:])
