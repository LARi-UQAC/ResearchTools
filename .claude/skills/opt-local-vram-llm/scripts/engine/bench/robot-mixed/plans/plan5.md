<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
SPDX-FileContributor: Claude Opus 5.6
Created: 2026-12-27
-->

# Plan 5 - the map view, in TypeScript

**Goal.** The grid, the obstacle, the planned path, the growing trail, the robot
and its live values, at any size of the window.

**Language: TypeScript.** The view runs in the browser. The types describe the
JSON received from the service, so a wrong name is seen in the editor. The
functions return shapes and do not touch the page: Node can test them without a
browser. Documentation comments: `/** */`. Test file: `web/test/map_view.test.ts`.
Test command: `node --test "web/test/*.test.ts"`, with `node:test` and
`node:assert`.

**Contents.** Numbered steps, each naming its file. Done means the tests pass.

1. **Create `web/types.ts`**: the types `Config`, `Sample`, `Trajectory` (its
   `samples` may be absent) and `RunState` of the data described in `spec.md` and
   by the service, and the type `Shape`:
   `kind` ("line", "polyline", "polygon", "rect" or "text"), `role`, `color`,
   `points` (list of `[x, y]` in pixels, y downwards), `text` when it is a text,
   and `filled`. A `rect` has two points: upper left, lower right. This file
   holds types only and needs no test.

2. **Create `web/map_view.ts`** with
   `mapFrame(config, width, height)`, which returns `scale`, `left` and `bottom`:
   the largest square cells that fit in the area inside `view.margin_px`, with
   the map in the middle. An area too small for the margins is an error.

3. **Add `toPixels(frame, x, y)`**. The y axis of the world goes up and the one
   of the screen goes down.

4. **Add `mapShapes(config, waypoints, trail, width, height)`**, which returns
   the list of shapes in drawing order. `trail` is the list of the samples
   already received. Roles:

   | Role | Shape |
   |---|---|
   | `grid` | one line for each border of a column or a row |
   | `obstacle` | one filled rectangle on exactly the obstacle cells, by the rule of `spec.md` |
   | `path` | one polyline through the centres of the waypoints; none when there are fewer than two |
   | `trail` | one polyline through the received samples; none when there are fewer than two |
   | `robot` | one filled triangle, drawn as soon as a sample exists or, before that, on the first waypoint |
   | `readout` | one text under the robot: `r` and the angle in degrees, two decimals; none without a sample |

5. **Add `robotTriangle(config, x, y, heading)`**: three points in world
   coordinates, all inside a circle around the robot whose diameter is one cell, the
   first one in front.

6. **Heading**: from the last two samples whose positions differ. At the start,
   it points towards the second waypoint.

7. **The readout stays visible**: when there is no room under the robot, it goes
   above it.

8. **Write `web/test/map_view.test.ts`.** Prove: square cells and nothing outside
   the area, for a wide, a high and a small window; the exact rectangle of the
   obstacle, also with another grid; the number of points of the path and of the
   trail; that the robot turns with the motion and stays in one cell; the text of
   the readout; the colours read in the configuration; and the failure: an area
   smaller than the margins.

**Done when** the tests pass.
