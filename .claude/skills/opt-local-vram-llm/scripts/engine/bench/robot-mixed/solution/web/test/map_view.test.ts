// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
// SPDX-FileContributor: Martin J.-D. Otis
// Created: 2026-12-29

import assert from 'node:assert';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { mapFrame, mapShapes } from '../map_view.ts';

const config = JSON.parse(readFileSync(new URL('../../config.json', import.meta.url), 'utf8'));
test('obstacle on its cells', () => {
  const box = mapShapes(config, [], [], 720, 720).find((s) => s.role === 'obstacle');
  assert.deepStrictEqual(box?.points, [[340, 350], [370, 380]]);
});
test('too small', () => assert.throws(() => mapFrame(config, 60, 60)));
