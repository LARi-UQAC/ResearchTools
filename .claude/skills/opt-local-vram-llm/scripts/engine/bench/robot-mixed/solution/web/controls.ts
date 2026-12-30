// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
// SPDX-FileContributor: Martin J.-D. Otis
// Created: 2026-12-29

import type { Config, RunState, Sample, Trajectory } from './types.ts';

export type PageState = { trajectory: Trajectory | null; samples: Sample[]; run: RunState; message: string };
export type PageEvent =
  | { type: 'computed'; data: Trajectory }
  | { type: 'state'; data: RunState }
  | { type: 'sample'; data: Sample }
  | { type: 'error'; message: string }
  | { type: 'disconnected' };

/** State of the page before anything is received. */
export function initialState(config: Config): PageState {
  const run: RunState = { state: 'idle', t: 0, final_time_s: config.time.default_final_s, sample_count: 0, samples_sent: 0, viewers: 0, record_error: '' };
  return { trajectory: null, samples: [], run, message: '' };
}

/** New state after an event; the one received is not changed. */
export function update(state: PageState, event: PageEvent): PageState {
  switch (event.type) {
    case 'computed': {
      const n = event.data.collisions.length;
      return { ...state, trajectory: event.data, samples: [], message: n > 0 ? `Collision: ${n} samples are inside the obstacle` : '' };
    }
    case 'state':
      return { ...state, run: event.data };
    case 'sample':
      return { ...state, samples: [...state.samples, event.data] };
    case 'error':
      return { ...state, message: event.message };
    case 'disconnected':
      return { ...state, samples: [], message: 'Disconnected from the service' };
  }
}

/** The final time typed by the user. Throws an error that quotes the text when it is not a positive number. */
export function parseFinalTime(text: string): number {
  const clean = text.trim().replace(',', '.');
  const value = /^\+?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(clean) ? Number(clean) : NaN;
  if (!Number.isFinite(value) || value <= 0) throw new RangeError(`"${text}" is not a positive number of seconds`);
  return value;
}

/** Buttons that can be used now. */
export function buttons(state: PageState): { compute: boolean; start: boolean; stop: boolean } {
  const s = state.run.state;
  return { compute: true, start: s === 'ready' || s === 'stopped' || s === 'finished', stop: s === 'running' };
}

/** Simulated time, rounded to the resolution of the clock. */
export function clockText(config: Config, t: number): string {
  const step = config.time.clock_resolution_s;
  const decimals = (String(step).split('.')[1] ?? '').length;
  return `${(Math.round(t / step) * step).toFixed(decimals)} s`;
}
