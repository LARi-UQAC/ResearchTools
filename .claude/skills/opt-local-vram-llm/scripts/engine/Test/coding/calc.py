# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

import re
def evaluate(text):
    tok = re.findall(r'\d+\.\d*|\.\d+|\d+|\S', text); pos = 0
    def peek(): return tok[pos] if pos < len(tok) else None
    def take():
        nonlocal pos
        t = peek(); pos += 1; return t
    def add():
        v = mul()
        while peek() in ('+', '-'):
            v = v + mul() if take() == '+' else v - mul()
        return v
    def mul():
        v = unary()
        while peek() in ('*', '/', '%'):
            o = take(); w = unary()
            if o != '*' and w == 0: raise ValueError('division by zero')
            v = v * w if o == '*' else v / w if o == '/' else v % w
        return v
    def unary():
        if peek() == '-': take(); return -unary()
        if peek() == '+': take(); return unary()
        return power()
    def power():
        b = atom()
        if peek() == '^': take(); return b ** unary()
        return b
    def atom():
        t = take()
        if t == '(':
            v = add()
            if take() != ')': raise ValueError('parenthesis')
            return v
        try: return float(t)
        except (TypeError, ValueError): raise ValueError('syntax') from None
    v = add()
    if pos != len(tok): raise ValueError('syntax')
    return v
