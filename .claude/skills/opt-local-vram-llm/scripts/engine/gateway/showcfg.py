# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Writes the PowerShell command of a measured profile, so a document never differs from what was measured.
Usage: python showcfg.py PROFILE [--ctx N] [--args "MORE ENGINE OPTIONS"]"""
import argparse, os
import profiles


def quote(x):
    """Input: one argument. Output: the argument, in single quotes when PowerShell needs them."""
    home = os.path.expanduser('~')
    if x.startswith(home): return '"$HOME' + x[len(home):] + '"'
    return x if x.replace('-', '').replace('.', '').replace('_', '').isalnum() else "'" + x.replace("'", "''") + "'"


def render(name, ctx, extra):
    """Inputs: profile name, context, more engine options (a repeated option replaces the first one). Output: PowerShell text. Raises KeyError for an unknown profile."""
    p = profiles.PROFILES[name](); args = p['args'](ctx) + extra.split(); groups = []
    for a in args:
        if a.startswith('--') or not groups: groups.append([a])
        else: groups[-1].append(a)
    last = {g[0]: i for i, g in enumerate(groups)}; groups = [groups[last[g[0]]] for i, g in enumerate(groups) if next(k for k, h in enumerate(groups) if h[0] == g[0]) == i]
    env = [('CUDA_DEVICE_ORDER', 'PCI_BUS_ID'), ('CUDA_VISIBLE_DEVICES', profiles.CARD)] + sorted(p['env'].items())
    lines, row = [], '  '
    for g in groups:
        t = ' '.join(quote(x) for x in g)
        if len(row) + len(t) > 118 and row.strip(): lines.append(row.rstrip()); row = '  '
        row += t + ' '
    lines.append(row.rstrip())
    return '\n'.join([f"$env:{k} = '{v}'" for k, v in env] + ["& '" + p['exe'] + "' `"] + [x + ' `' for x in lines[:-1]] + lines[-1:])


if __name__ == '__main__':
    a = argparse.ArgumentParser(); a.add_argument('profile', choices=sorted(profiles.PROFILES)); a.add_argument('--ctx', type=int, default=65536); a.add_argument('--args', default='')
    a = a.parse_args(); print(render(a.profile, a.ctx, a.args))
