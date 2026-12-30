// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
// SPDX-FileContributor: Martin J.-D. Otis
// Created: 2026-12-29

// Hidden checks of the TypeScript part: node accept_page.mjs. One line per check. Imports the files of web/ of the current folder.
import assert from 'node:assert';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const config = JSON.parse(readFileSync('config.json', 'utf8'));
const load = (name) => import(pathToFileURL(`${process.cwd()}/web/${name}.ts`).href);
const near = (a, b, e = 1e-6) => assert.ok(Math.abs(a - b) <= e, `${a} instead of ${b}`);
const role = (shapes, r) => shapes.filter((s) => s.role === r);
async function check(name, f) {
  try { await f(); console.log(`PASS ${name}`); } catch (e) { console.log(`FAIL ${name} ${e.constructor.name}: ${String(e.message).split('\n')[0].slice(0, 140)}`); }
}
const sample = (t, x, y, more = {}) => ({ t, x, y, r: Math.hypot(x, y), angle: Math.atan2(y, x), r_dot: 0, angle_dot: 0, speed: 0, segment: 0, ...more });

await check('page: square cells inside the margins, obstacle on its cells', async () => {
  const { mapFrame, toPixels, mapShapes } = await load('map_view');
  const other = { ...config, grid: { cols: 20, rows: 9, cell_size: 2 }, obstacle: { center_cols: 3, center_rows: 2 } };
  for (const [c, w, h] of [[config, 900, 600], [config, 300, 800], [other, 640, 480]]) {
    const { cols, rows, cell_size: size } = c.grid, m = c.view.margin_px, f = mapFrame(c, w, h);
    const [a, b] = [toPixels(f, 0, 0), toPixels(f, cols * size, rows * size)];
    near(f.scale, Math.min((w - 2 * m) / (cols * size), (h - 2 * m) / (rows * size)));
    near((a[0] + b[0]) / 2, w / 2); near((a[1] + b[1]) / 2, h / 2); assert.ok(a[1] > b[1], 'the y axis of the world goes up');
    const shapes = mapShapes(c, [], [], w, h), [box] = role(shapes, 'obstacle');
    const [col, row] = [Math.floor((cols - c.obstacle.center_cols) / 2), Math.floor((rows - c.obstacle.center_rows) / 2)];
    const [p, q] = [toPixels(f, col * size, (row + c.obstacle.center_rows) * size), toPixels(f, (col + c.obstacle.center_cols) * size, row * size)];
    [p[0], p[1], q[0], q[1]].forEach((v, i) => near(box.points.flat()[i], v)); assert.equal(box.color, c.colors.obstacle);
    assert.equal(role(shapes, 'grid').length, cols + rows + 2);
  }
  assert.throws(() => mapFrame(config, 60, 60));
});
await check('page: path, trail, robot and values', async () => {
  const { mapFrame, toPixels, mapShapes } = await load('map_view');
  const f = mapFrame(config, 720, 720), way = [[1, 1], [5, 1], [5, 9]], trail = [sample(0, 1.5, 1.5), sample(1, 3.5, 1.5), sample(2, 3.5, 1.5)];
  const begin = mapShapes(config, way, [], 720, 720), run = mapShapes(config, way, trail, 720, 720);
  const [path] = role(begin, 'path'); assert.equal(path.points.length, 3); path.points.forEach((p, i) => { const q = toPixels(f, way[i][0] + 0.5, way[i][1] + 0.5); near(p[0], q[0]); near(p[1], q[1]); });
  assert.equal(role(begin, 'trail').length + role(begin, 'readout').length, 0); assert.equal(role(begin, 'robot').length, 1);
  assert.equal(role(run, 'trail')[0].points.length, 3); assert.equal(role(run, 'trail')[0].color, config.colors.trail);
  const [robot] = role(run, 'robot'), centre = toPixels(f, 3.5, 1.5); assert.equal(robot.points.length, 3); assert.ok(robot.points[0][0] > centre[0]); near(robot.points[0][1], centre[1], 1e-3);
  robot.points.forEach((p) => assert.ok(Math.hypot(p[0] - centre[0], p[1] - centre[1]) <= f.scale / 2 + 1e-6, 'the robot leaves its cell'));
  const text = role(run, 'readout')[0]; assert.ok(text.text.includes(Math.hypot(3.5, 1.5).toFixed(2)) && text.text.includes((Math.atan2(1.5, 3.5) * 180 / Math.PI).toFixed(2)), text.text);
  const low = role(mapShapes(config, way, [sample(0, 1.5, 0.1)], 100, 100), 'readout')[0]; assert.ok(low.points[0][1] <= 100 && low.points[0][1] >= 0, 'the values leave the window');
});
await check('page: velocity curves, range and units', async () => {
  const { velocityShapes, velocityRange } = await load('velocity_view');
  const v = [0, 2, 2, 0].map((r, i) => sample(i, 1, 1, { r_dot: r, angle_dot: -r / 4, speed: r + 1 })), m = config.view.margin_px;
  const shapes = velocityShapes(config, v, 3, 700, 300), [low, high] = velocityRange(config, v); near(low, -0.5 - 3.5 * 0.05); near(high, 3 + 3.5 * 0.05);
  for (const k of ['r_dot', 'angle_dot', 'speed']) { const [c] = role(shapes, k); assert.equal(c.points.length, 4); assert.equal(c.color, config.colors[k]); c.points.forEach(([x, y]) => assert.ok(x >= m - 1e-6 && x <= 700 - m + 1e-6 && y >= m - 1e-6 && y <= 300 - m + 1e-6, 'a curve leaves its area')); }
  const [a, b, c, d] = role(shapes, 'r_dot')[0].points; assert.ok(b[1] < a[1]); near(b[1], c[1]); near(a[1], d[1]);
  const legend = role(shapes, 'legend').map((s) => s.text).join('|'); for (const u of ['dr/dt (cells/s)', 'd(angle)/dt (rad/s)', 'speed (cells/s)']) assert.ok(legend.includes(u), legend);
  assert.equal(role(shapes, 'axis').length, 2); const [e, g] = velocityRange(config, []); assert.ok(e <= 0 && g >= 0 && g > e); assert.equal(role(velocityShapes(config, [], 3, 700, 300), 'speed').length, 0);
});
await check('page: state, buttons, clock and final time', async () => {
  const { initialState, update, buttons, clockText, parseFinalTime } = await load('controls');
  const run = (state) => ({ state, t: 0, final_time_s: 5, sample_count: 3, samples_sent: 0, viewers: 1, record_error: '' }), first = Object.freeze(initialState(config));
  const allowed = (s) => { const b = buttons(update(first, { type: 'state', data: run(s) })), low = Object.fromEntries(Object.entries(b).map(([k, x]) => [k.toLowerCase(), x])); return [low.start, low.stop]; };
  for (const [s, start, stop] of [['idle', false, false], ['ready', true, false], ['running', false, true], ['stopped', true, false], ['finished', true, false]]) assert.deepEqual(allowed(s), [start, stop], s);
  let s = update(first, { type: 'computed', data: { final_time_s: 5, waypoints: [[1, 1], [2, 2]], collisions: [1, 2, 7], sample_count: 9 } }); const text = JSON.stringify(s); assert.ok(/\b3\b/.test(text), 'the number of collisions is not told');
  const before = JSON.stringify(s), next = update(s, { type: 'sample', data: sample(0.123456, 1, 1) }); assert.equal(JSON.stringify(s), before, 'the state received was changed'); assert.ok(JSON.stringify(next).includes('0.123456'));
  s = update(next, { type: 'computed', data: { final_time_s: 5, waypoints: [[1, 1], [2, 2]], collisions: [], sample_count: 9 } }); assert.ok(!JSON.stringify(s).includes('0.123456'), 'the samples of the run before remain');
  near(parseFinalTime('2.5'), 2.5); near(parseFinalTime('2,5'), 2.5); for (const bad of ['', '0', '-1', 'soon']) assert.throws(() => parseFinalTime(bad)); assert.throws(() => parseFinalTime('soon'), /soon/);
  assert.equal(clockText(config, 1.26).replace(/\s+/g, ' '), '1.3 s'); assert.equal(clockText(config, 2).replace(/\s+/g, ' '), '2.0 s');
});
