# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Acceptance checks of the robot project, written from spec.md and the plans, never shown to the models.
Usage: python accept.py PROJECT_FOLDER     Output: one line per check as soon as it is known (a check that never ends does not hide the others), then the score. Exit: 0 all pass.
Run it through gateway\\sandbox.py: it starts the code of the model."""
import json, math, os, sys, traceback
P = os.path.abspath(sys.argv[1]); os.chdir(P); sys.path.insert(0, P); os.environ['MPLBACKEND'] = 'Agg'
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt, matplotlib.widgets as W, matplotlib.colors as mc
R, near = [], lambda a, b, e=1e-6: abs(a - b) <= e
def check(name):
    def d(f):
        try: v = f(); R.append((name, v is not False, '' if v is not False else 'wrong result'))
        except BaseException as e: R.append((name, False, f'{type(e).__name__}: {str(e)[:120]}'))
        n, k, w = R[-1]; print('PASS' if k else 'FAIL', n, w, flush=True)
    return d
def raises(f, *t):
    try: f()
    except t: return True
    return False
C = json.load(open('config.json', encoding='utf-8')) if os.path.exists('config.json') else {}
S = {}
def world():
    from world import World
    if 'w' not in S: S['w'] = World(C)
    return S['w']
def rad(v): return v if v < 3.2 else math.radians(v)
@check('world: 3x3 obstacle at the centre')
def _():
    w = world(); o = [(c, r) for c in range(64) for r in range(64) if w.is_obstacle(c, r)]; xs, ys = {c for c, _ in o}, {r for _, r in o}
    return len(o) == 9 and len(xs) == len(ys) == 3 and min(xs) in (30, 31) and min(ys) in (30, 31)
@check('world: cell outside the grid refused')
def _(): return raises(lambda: world().is_obstacle(64, 0), IndexError) and raises(lambda: world().is_obstacle(-1, 0), IndexError)
@check('world: cell and point round trip')
def _(): return all(tuple(world().xy_to_cell(*world().cell_to_xy(c, r))) == (c, r) for c, r in ((0, 0), (1, 1), (5, 40), (63, 63)))
@check('world: polar origin at the corner of cell 0,0')
def _():
    r, t = world().xy_to_polar(*world().cell_to_xy(1, 1)); x, y = world().polar_to_xy(*world().xy_to_polar(10.5, 3.5)); return near(r, 1.5 * 2 ** .5) and near(t, math.pi / 4) and near(x, 10.5) and near(y, 3.5)
@check('world: missing key named')
def _():
    from world import World
    k = json.loads(json.dumps(C)); k['grid'].pop('cols')
    try: World(k)
    except Exception as e: return 'cols' in str(e)
    return False
def path(a, b):
    from planner import plan_path
    return [tuple(x) for x in plan_path(world(), a, b)]
@check('planner: free corridor in two points')
def _(): return path((1, 1), (20, 5)) == [(1, 1), (20, 5)]
@check('planner: start to goal around the obstacle, every segment clear')
def _():
    p = path((1, 1), (62, 62)); S['p'] = p; w = world()
    def clear(a, b):
        (x, y), (u, v) = w.cell_to_xy(*a), w.cell_to_xy(*b)
        return not any(w.is_obstacle(*w.xy_to_cell(x + (u - x) * i / 4000, y + (v - y) * i / 4000)) for i in range(4001))
    return p[0] == (1, 1) and p[-1] == (62, 62) and 3 <= len(p) <= 8 and all(clear(a, b) for a, b in zip(p, p[1:]))
@check('planner: path length within 3 % of the straight line')
def _(): p = S['p']; return sum(math.dist(a, b) for a, b in zip(p, p[1:])) <= 1.03 * math.dist(p[0], p[-1])
@check('planner: line of sight')
def _():
    from planner import line_of_sight as l
    return not l(world(), (20, 32), (45, 32)) and not l(world(), (20, 20), (45, 45)) and l(world(), (1, 1), (62, 1))
@check('planner: start in the obstacle refused')
def _(): return raises(lambda: path((32, 32), (1, 1)), ValueError) and raises(lambda: path((1, 1), (32, 32)), ValueError)
def prof(*a):
    from trajectory import TrapezoidProfile
    return TrapezoidProfile(*a)
@check('trajectory: ends, zero speed, integral')
def _():
    for a, b, d, f in ((2, 10, 4, .25), (5, -3, 2, .5), (0, 1, .3, .1)):
        q = prof(a, b, d, f); n = 4000; s = sum(q.velocity((i + .5) * d / n) for i in range(n)) * d / n
        if not (near(q.value(0), a) and near(q.value(d), b) and near(q.velocity(0), 0) and near(q.velocity(d), 0) and near(s, b - a, 1e-3) and near(q.value(d / 2), (a + b) / 2)): return False
@check('trajectory: trapezoid with a flat top')
def _(): q = prof(0, 6, 4, .25); return near(q.velocity(1), 2) and near(q.velocity(2), 2) and near(q.velocity(3), 2) and near(q.velocity(.5), 1)
@check('trajectory: outside the duration, equal values, zero duration')
def _(): q = prof(1, 3, 2, .3); z = prof(4, 4, 2, .3); return near(q.value(-1), 1) and near(q.value(9), 3) and near(z.value(1), 4) and near(z.velocity(1), 0) and raises(lambda: prof(0, 1, 0, .3), ValueError) and raises(lambda: prof(0, 1, -1, .3), ValueError)
@check('trajectory: exact shares of the total time')
def _():
    from trajectory import allocate_times as al
    t = al([(1, 1), (4, 5), (10, 13)], 7.3, world()); return abs(sum(t) - 7.3) < 1e-12 and near(t[1] / t[0], 2) and raises(lambda: al([(1, 1)], 5, world()), ValueError)
def g(r, k): return r[k] if isinstance(r, dict) else getattr(r, k)
@check('arcs: ends on the cells, two trapezoids')
def _():
    from arcs import segment_arc, cartesian_speed
    a = segment_arc(world(), (1, 1), (30, 10), 2.0, 101); f, l = a[0], a[-1]; m = a[50]
    return len(a) == 101 and near(g(f, 'x'), 1.5) and near(g(f, 'y'), 1.5) and near(g(l, 'x'), 30.5) and near(g(l, 'y'), 10.5) and near(cartesian_speed(f), 0) and near(cartesian_speed(l), 0) and near(cartesian_speed(m), math.hypot(g(m, 'r_dot'), g(m, 'r') * g(m, 'angle_dot')))
@check('arcs: an arc that enters the obstacle is reported')
def _():
    from arcs import segment_arc, verify_arc
    from planner import line_of_sight
    w = world(); found = 0
    for a, b in (((c, r), (r2, c2)) for c in range(20, 45, 3) for r in range(5, 25, 4) for r2 in range(5, 25, 4) for c2 in range(28, 60, 4)):
        if line_of_sight(w, a, b):
            arc = segment_arc(w, a, b, 1.0, 200); real = sum(w.is_obstacle(*w.xy_to_cell(g(s, 'x'), g(s, 'y'))) for s in arc)
            if len(verify_arc(w, arc)) != real: return False
            found += real > 0
    return found > 0
@check('arcs: whole trajectory, time increasing up to the total')
def _():
    from arcs import build_trajectory
    s, col = build_trajectory(world(), S['p'], 5.0); t = [g(x, 't') for x in s]; S['traj'] = s
    return near(t[0], 0) and near(t[-1], 5, 1e-6) and all(b >= a for a, b in zip(t, t[1:])) and isinstance(len(col), int)
@check('arcs: zero samples refused')
def _():
    from arcs import segment_arc
    return raises(lambda: segment_arc(world(), (1, 1), (5, 5), 1.0, 0), ValueError)
@check('map: obstacle, green path replaced, trail, readout')
def _():
    from render_map import MapView
    f, ax = plt.subplots(); v = MapView(ax, world(), C); green = lambda: [l for l in ax.lines if mc.same_color(l.get_color(), C['colors']['path'])]
    v.draw_path([(1, 1), (5, 5), (9, 5)]); v.draw_path([(1, 1), (5, 5)]); n = [len(l.get_xdata()) for l in green()]; v.set_robot(3.5, 3.5, .5); v.append_trail(1, 1); v.append_trail(2, 2); v.set_readout(12.34, math.pi / 4)
    red = [len(l.get_xdata()) for l in ax.lines if mc.same_color(l.get_color(), C['colors']['trail'])]; text = ' '.join(t.get_text() for t in ax.texts); v.reset_trail(); return n == [2] and 2 in red and '12.3' in text and '45' in text and raises(lambda: v.draw_path([(1, 1)]), ValueError)
@check('velocity: three curves with a legend, growing')
def _():
    from render_velocity import VelocityView
    f, ax = plt.subplots(); v = VelocityView(ax, C); n = len(ax.lines)
    for s in S['traj'][:20]: v.append(s)
    v.autoscale(); k = [len(l.get_xdata()) for l in ax.lines]; v.reset(); return n == 3 and ax.get_legend() is not None and k == [20] * 3 and all(len(l.get_xdata()) == 0 for l in ax.lines)
def app():
    if 'app' in S: return S['app']
    B, T = [], []; oB, oT = W.Button.__init__, W.TextBox.__init__
    def nb(s, ax, label, *a, **k): oB(s, ax, label, *a, **k); B.append(s)
    def nt(s, ax, label, *a, **k): oT(s, ax, label, *a, **k); T.append(s)
    W.Button.__init__, W.TextBox.__init__ = nb, nt; plt.close('all'); plt.show = lambda *a, **k: None
    import app as A
    keep = A.main(); S['app'] = (A, B, T, plt.figure(plt.get_fignums()[-1]), keep); return S['app']
@check('application: opens with Compute, Start, Stop and the final time')
def _(): A, B, T, f, _ = app(); return [b.label.get_text() for b in B] == ['Compute', 'Start', 'Stop'] and len(T) == 1 and float(T[0].text) == 5
def press(i): B = app()[1]; B[i]._observers.process('clicked', None)
def green(): return [l for x in app()[3].axes for l in x.lines if mc.same_color(l.get_color(), C['colors']['path']) and len(l.get_xdata()) >= 3]
@check('application: Start before Compute does nothing')
def _(): press(1); return not green()
@check('application: Compute draws the path')
def _(): press(0); return len(green()) == 1
@check('application: wrong final time is announced, not accepted')
def _():
    A, B, T, f, _ = app(); tx = lambda: ' '.join(t.get_text() for x in f.axes for t in x.texts) + ' '.join(t.get_text() for t in f.texts); b = tx(); T[0].set_val('abc'); press(0); r = tx() != b; T[0].set_val('5'); press(0); return r
@check('application: picture')
def _(): press(1); press(2); app()[3].savefig('accept.png', dpi=80); return os.path.getsize('accept.png') > 10000
ok = sum(r[1] for r in R)
print(f'{os.path.basename(P)}: {ok}/{len(R)} acceptance checks', flush=True); sys.stdout.flush(); os._exit(ok != len(R))
