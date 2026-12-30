// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
// SPDX-FileContributor: Martin J.-D. Otis
// Created: 2026-12-29

import type { Config, Point, Sample, Shape } from './types.ts';

const CURVES = [
  ['r_dot', 'dr/dt (cells/s)'],
  ['angle_dot', 'd(angle)/dt (rad/s)'],
  ['speed', 'speed (cells/s)'],
] as const;

/** Smallest and largest value of the three curves, zero included, with the margin of the configuration. Never empty. */
export function velocityRange(config: Config, samples: Sample[]): [number, number] {
  let [low, high] = [0, 0];
  for (const s of samples) for (const [key] of CURVES) [low, high] = [Math.min(low, s[key]), Math.max(high, s[key])];
  if (low === high) return [-1, 1];
  const more = (high - low) * config.view.range_margin;
  return [low - more, high + more];
}

/** Shapes of the velocities. Inputs: configuration, samples received, final time, size in pixels. Throws when the margins leave nothing. */
export function velocityShapes(config: Config, samples: Sample[], finalTime: number, width: number, height: number): Shape[] {
  const { colors, view } = config;
  const m = view.margin_px;
  if (width <= 2 * m || height <= 2 * m) throw new RangeError(`an area of ${width} x ${height} is too small for margins of ${m}`);
  const [low, high] = velocityRange(config, samples);
  const [w, h] = [width - 2 * m, height - 2 * m];
  const at = (t: number, v: number): Point => [m + (Math.min(t, finalTime) / finalTime) * w, m + ((high - v) / (high - low)) * h];
  const text = (role: string, value: string, color: string, point: Point): Shape => ({ kind: 'text', role, color, text: value, points: [point] });
  const shapes: Shape[] = [
    { kind: 'line', role: 'axis', color: colors.text, points: [at(0, 0), at(finalTime, 0)] },
    { kind: 'line', role: 'axis', color: colors.text, points: [[m, m], [m, m + h]] },
    text('label', '0 s', colors.text, [m, height - m / 3]),
    text('label', `${finalTime} s`, colors.text, [width - m, height - m / 3]),
    text('label', high.toFixed(2), colors.text, [2, m]),
    text('label', low.toFixed(2), colors.text, [2, m + h]),
  ];
  CURVES.forEach(([key, name], i) => {
    if (samples.length > 1) shapes.push({ kind: 'polyline', role: key, color: colors[key], points: samples.map((s) => at(s.t, s[key])) });
    shapes.push(text('legend', name, colors[key], [m + (i * w) / 3, m / 2]));
  });
  return shapes;
}
