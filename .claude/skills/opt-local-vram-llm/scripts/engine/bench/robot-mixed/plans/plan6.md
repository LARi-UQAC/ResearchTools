<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
SPDX-FileContributor: Claude Opus 5.6
Created: 2026-12-27
-->

# Plan 6 - the velocity view and the page, in TypeScript

**Goal.** The three velocity curves that grow with the run, the controls, and the
page that connects everything to the service.

**Language: TypeScript.** Same reason as plan 5. The behaviour of the page is
written as functions without a browser, and only one small file touches the page.
Documentation comments: `/** */`. Test files: `web/test/velocity_view.test.ts`
and `web/test/controls.test.ts`.
Test command: `node --test "web/test/*.test.ts"`.

**Contents.** Numbered steps, each naming its file. Done means the tests pass.

1. **Create `web/velocity_view.ts`** with
   `velocityShapes(config, samples, finalTime, width, height)`, which returns
   shapes of `web/types.ts`. Roles: `axis` (two lines), `r_dot`, `angle_dot` and
   `speed` (one polyline each, none with fewer than two samples), `label` (texts:
   the time in seconds under the axis, the smallest and largest value beside it)
   and `legend` (one text for each curve).

2. **The three curves have different units**: the legend says `dr/dt (cells/s)`,
   `d(angle)/dt (rad/s)` and `speed (cells/s)`. The first two are trapezoids, one
   for each segment; the third is not. This contrast is the reason of the plot.

3. **Add `velocityRange(config, samples)`**: smallest and largest value of the
   three curves, zero always included, widened by `view.range_margin`. Without a
   sample, or when all the values are zero, it returns a range that is not empty.

4. **Create `web/controls.ts`** with the state of the page:
   `initialState(config)` and `update(state, event)`, which returns a **new**
   state. Events: `computed`, `state` and `sample` from the service, `error` with
   its message, and `disconnected`. The state holds the trajectory, the received
   samples, the state of the run and the message to show. `computed` clears the
   samples and the message. More than zero collisions gives a message with their
   number, and it stays until the next computation.

5. **Add `parseFinalTime(text)`**: the positive number, or an error that quotes
   the text. Decimal comma and point are both accepted. The value is never
   replaced silently.

6. **Add `buttons(state)`**, which says if Compute, Start and Stop are enabled,
   by the rules of the service, and `clockText(config, t)`: the simulated time
   rounded to `time.clock_resolution_s`, with the same number of decimals and the
   unit `s`.

7. **Create `web/index.html` and `web/app.ts`.** The page shows the map above, the
   velocities below, and one row with Compute, Start, Stop, the clock immediately
   to the right of Stop, and the final time, whose first value comes from
   `config.json`. The message has its own line. `app.ts` listens to
   `/api/stream`, sends the commands, draws the shapes on two canvases, and draws
   again when the size of the window changes. Texts received from the service are
   written with `textContent`, never as HTML. After a disconnection, the browser
   connects again and receives the whole run: no sample may appear twice. The
   page loads `/dist/app.js`. `app.ts` holds no calculation and needs no test.

8. **Write the two test files.** `velocity_view.test.ts` proves: three curves with
   as many points as samples; the trapezoid seen on the points of `r_dot`: up,
   flat, down; the range with zero and its margin; the units in the legend; the
   case without a sample; and nothing outside the area. `controls.test.ts`
   proves: the enabled buttons in each state; that `update` does not change the
   state received; the growth and the clearing of the samples; the message of a
   collision; the clock; and the refused times: empty, zero, negative, a word.

**Done when** the tests pass and `node web/build.mjs` writes `web/dist/app.js`.
