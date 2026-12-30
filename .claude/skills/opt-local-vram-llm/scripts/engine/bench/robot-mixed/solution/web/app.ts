// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
// SPDX-FileContributor: Martin J.-D. Otis
// Created: 2026-12-29

import { buttons, clockText, initialState, parseFinalTime, update } from './controls.ts';
import type { PageEvent } from './controls.ts';
import { mapShapes } from './map_view.ts';
import type { Config, Shape } from './types.ts';
import { velocityShapes } from './velocity_view.ts';

const find = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;

/** Draws shapes on a canvas. */
function draw(canvas: HTMLCanvasElement, shapes: Shape[]): void {
  const pen = canvas.getContext('2d')!;
  pen.clearRect(0, 0, canvas.width, canvas.height);
  for (const s of shapes) {
    pen.fillStyle = pen.strokeStyle = s.color;
    if (s.kind === 'text') { pen.fillText(s.text ?? '', ...s.points[0]); continue; }
    pen.beginPath();
    if (s.kind === 'rect') pen.rect(...s.points[0], s.points[1][0] - s.points[0][0], s.points[1][1] - s.points[0][1]);
    else s.points.forEach((p, i) => (i ? pen.lineTo(...p) : pen.moveTo(...p)));
    if (s.kind === 'polygon') pen.closePath();
    if (s.filled) pen.fill(); else pen.stroke();
  }
}

/** Connects the page to the service. */
async function main(): Promise<void> {
  const config: Config = await (await fetch('/api/config')).json();
  let state = initialState(config);
  const [map, curves, field] = [find<HTMLCanvasElement>('map'), find<HTMLCanvasElement>('velocities'), find<HTMLInputElement>('final-time')];
  field.value = String(config.time.default_final_s);
  let asked = false;
  const show = () => {
    asked = false;
    for (const c of [map, curves]) [c.width, c.height] = [c.clientWidth, c.clientHeight];
    try {
      draw(map, mapShapes(config, state.trajectory?.waypoints ?? [], state.samples, map.width, map.height));
      draw(curves, velocityShapes(config, state.samples, state.run.final_time_s || config.time.default_final_s, curves.width, curves.height));
    } catch { /* window too small to draw */ }
    const on = buttons(state);
    for (const id of ['compute', 'start', 'stop'] as const) find<HTMLButtonElement>(id).disabled = !on[id];
    find('clock').textContent = clockText(config, state.run.state === 'running' ? (state.samples.at(-1)?.t ?? 0) : state.run.t);
    find('message').textContent = state.message;
  };
  const tell = (event: PageEvent) => {
    state = update(state, event);
    if (!asked) { asked = true; requestAnimationFrame(show); }
  };
  const send = async (address: string, body?: string) => {
    try {
      const r = await fetch(address, { method: 'POST', body });
      if (!r.ok) tell({ type: 'error', message: (await r.json()).error });
    } catch (e) { tell({ type: 'error', message: String(e) }); }
  };
  find('compute').onclick = () => {
    try { void send('/api/compute', JSON.stringify({ final_time_s: parseFinalTime(field.value) })); }
    catch (e) { tell({ type: 'error', message: (e as Error).message }); }
  };
  find('start').onclick = () => void send('/api/start');
  find('stop').onclick = () => void send('/api/stop');
  const stream = new EventSource('/api/stream');
  for (const type of ['computed', 'state', 'sample'] as const) stream.addEventListener(type, (e) => tell({ type, data: JSON.parse((e as MessageEvent).data) }));
  stream.onerror = () => tell({ type: 'disconnected' });
  window.addEventListener('resize', show);
  show();
}

void main();
