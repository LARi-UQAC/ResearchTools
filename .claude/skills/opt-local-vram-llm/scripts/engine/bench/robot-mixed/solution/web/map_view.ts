// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
// SPDX-FileContributor: Martin J.-D. Otis
// Created: 2026-12-29

import type { Config, Point, Sample, Shape } from './types.ts';

export type Frame = { scale: number; left: number; bottom: number };
const LINE_PX = 14; // height kept for the text beside the robot
const TEXT_PX = 150; // width kept for it

/** Square cells, map in the middle. Inputs: configuration, size of the window in pixels. Output: pixels per unit, left and bottom borders. Throws when the margins leave nothing. */
export function mapFrame(config: Config, width: number, height: number): Frame {
  const { cols, rows, cell_size } = config.grid;
  const m = config.view.margin_px;
  const scale = Math.min((width - 2 * m) / (cols * cell_size), (height - 2 * m) / (rows * cell_size));
  if (!(scale > 0)) throw new RangeError(`an area of ${width} x ${height} is too small for margins of ${m}`);
  return { scale, left: (width - scale * cols * cell_size) / 2, bottom: (height + scale * rows * cell_size) / 2 };
}

/** Point of the world on the screen, where y goes down. */
export function toPixels(frame: Frame, x: number, y: number): Point {
  return [frame.left + x * frame.scale, frame.bottom - y * frame.scale];
}

/** The robot, first point in front. Inputs: configuration, position, direction in radians. Output: three points of the world, in a circle of one cell. */
export function robotTriangle(config: Config, x: number, y: number, heading: number): Point[] {
  const radius = config.grid.cell_size * 0.49;
  return [0, 2.5, -2.5].map((turn): Point => [x + radius * Math.cos(heading + turn), y + radius * Math.sin(heading + turn)]);
}

/** Direction of the last real move, else towards the second waypoint. */
function headingOf(waypoints: [number, number][], trail: Sample[]): number {
  const last = trail.at(-1);
  for (let i = trail.length - 2; last && i >= 0; i--) {
    if (trail[i].x !== last.x || trail[i].y !== last.y) return Math.atan2(last.y - trail[i].y, last.x - trail[i].x);
  }
  const [a, b] = waypoints;
  return a && b ? Math.atan2(b[1] - a[1], b[0] - a[0]) : 0;
}

/** Shapes of the map in drawing order. Inputs: configuration, waypoints, samples received, size in pixels. Throws like mapFrame. */
export function mapShapes(config: Config, waypoints: [number, number][], trail: Sample[], width: number, height: number): Shape[] {
  const { grid, obstacle, colors } = config;
  const frame = mapFrame(config, width, height);
  const size = grid.cell_size;
  const at = (x: number, y: number) => toPixels(frame, x, y);
  const centre = ([c, r]: [number, number]): Point => [(c + 0.5) * size, (r + 0.5) * size];
  const shapes: Shape[] = [];
  for (let c = 0; c <= grid.cols; c++) shapes.push({ kind: 'line', role: 'grid', color: colors.grid, points: [at(c * size, 0), at(c * size, grid.rows * size)] });
  for (let r = 0; r <= grid.rows; r++) shapes.push({ kind: 'line', role: 'grid', color: colors.grid, points: [at(0, r * size), at(grid.cols * size, r * size)] });
  const { center_cols: w, center_rows: h } = obstacle;
  if (w > 0 && h > 0) {
    const [c, r] = [Math.floor((grid.cols - w) / 2), Math.floor((grid.rows - h) / 2)];
    shapes.push({ kind: 'rect', role: 'obstacle', color: colors.obstacle, filled: true, points: [at(c * size, (r + h) * size), at((c + w) * size, r * size)] });
  }
  if (waypoints.length > 1) shapes.push({ kind: 'polyline', role: 'path', color: colors.path, points: waypoints.map((p) => at(...centre(p))) });
  if (trail.length > 1) shapes.push({ kind: 'polyline', role: 'trail', color: colors.trail, points: trail.map((s) => at(s.x, s.y)) });
  const last = trail.at(-1);
  const place: Point | undefined = last ? [last.x, last.y] : waypoints[0] && centre(waypoints[0]);
  if (place) {
    const points = robotTriangle(config, ...place, headingOf(waypoints, trail)).map((p) => at(...p));
    shapes.push({ kind: 'polygon', role: 'robot', color: colors.robot, filled: true, points });
  }
  if (last) {
    const [px, py] = at(last.x, last.y);
    const gap = (size * frame.scale) / 2 + LINE_PX;
    const x = Math.max(0, Math.min(px, width - TEXT_PX));
    const text = `r = ${last.r.toFixed(2)}, angle = ${((last.angle * 180) / Math.PI).toFixed(2)} deg`;
    shapes.push({ kind: 'text', role: 'readout', color: colors.text, text, points: [[x, py + gap <= height ? py + gap : py - gap]] });
  }
  return shapes;
}
