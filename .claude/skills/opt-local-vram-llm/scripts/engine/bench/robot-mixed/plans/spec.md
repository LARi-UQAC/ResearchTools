<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
SPDX-FileContributor: Claude Opus 5.6
Created: 2026-12-27
-->

# Spec - mobile robot planner and simulator, in four languages

**Goal.** A mobile robot plans a collision-free path across a grid with Theta*,
then travels it under trapezoidal profiles applied to its polar coordinates. The
user follows it live in a browser, and an independent program checks the run.

**Contents.** The languages, the world, the settled decisions, the data that the
programs exchange, the rules and the definition of done. Not a task list: that
is `progress.md`.

## Languages: each part uses the one that serves it

| Part | Language | Reason | Folder |
|---|---|---|---|
| Calculation: world, planner, trajectory | Rust, edition 2021 | Exact whole-number geometry and a search on large grids; one definition of the grid | `core/` |
| Simulation service | Go 1.22 or later | One clock, commands and several viewers at the same time | `service/` |
| Display and controls | TypeScript, run by Node 24 and by the browser | The user interface is a web page | `web/` |
| Check of the recorded run, figure | Python 3 | numpy and matplotlib; does not share the code it checks | `report/` |

A calculation is written once, in Rust. The service and the page never plan a
path nor compute a trajectory. Python recomputes on purpose: it is the check.

## The world

| Item | Value |
|---|---|
| Grid | 64 x 64 cells; column 0, row 0 at the bottom left |
| Obstacle | the centre block of 3 x 3 cells. First column: `(cols - center_cols) / 2` rounded down, same rule for rows. With 64 and 3: columns and rows 30 to 32 |
| Robot | a triangle inside one cell, pointing along its motion |
| Start, goal | cells (1,1) and (62,62) |

Continuous coordinates use the size of a cell: cell `(c, r)` covers `c` to
`c + 1` times `cell_size`, and its centre is at `c + 0.5`. **The polar origin is
the outer corner of cell (0,0)**, so `r >= 0`, the angle stays between 0 and
pi/2, and there is **no angle unwrapping** anywhere.

## Motion: settled, and the subtle part

Between two waypoints, `r(t)` and `angle(t)` **each** follow their own
trapezoidal velocity profile. The travelled path is therefore an **arc**, not
the straight line that Theta* proved clear, and it can enter the obstacle. Every
sample of every arc is tested. A collision is reported in the page and in the
log of the service. It is never hidden, smoothed or cut.

The final time is the **total** for the whole path. Each segment gets a share
proportional to its straight length. The robot is at rest at every waypoint.
Mass, inertia and wheels are out of scope.

## `config.json`: every number, read by all parts

| Key | Value | Key | Value |
|---|---|---|---|
| `grid.cols`, `grid.rows` | 64, 64 | `service.host` | "127.0.0.1" |
| `grid.cell_size` | 1.0 | `service.port` | 8750 |
| `obstacle.center_cols`, `center_rows` | 3, 3 | `service.tick_s` | 0.05 |
| `start.cell`, `goal.cell` | [1,1], [62,62] | `service.core_program` | "core/target/release/robot_core.exe" |
| `time.default_final_s` | 5.0 | `service.core_timeout_s` | 10 |
| `time.clock_resolution_s` | 0.1 | `service.viewer_buffer` | 512 |
| `profile.accel_fraction` | 0.25 | `service.max_body_bytes` | 4096 |
| `arc.samples_per_segment` | 64 | `service.record_file` | "runs/last.json" |
| `colors.path`, `trail`, `obstacle` | "green", "red", "black" | `view.margin_px` | 40 |
| `colors.robot`, `grid`, `text` | "blue", "lightgray", "black" | `view.range_margin` | 0.05 |
| `colors.r_dot`, `angle_dot`, `speed` | "teal", "orange", "purple" | `report.tolerance` | 1e-6 |

A missing or invalid key stops the program with an error that names the key.
There is no default value in the code. A mathematical constant may stay in it.

## Data between the programs

**Trajectory**, one JSON object written by the Rust program:

- `final_time_s`: number. `waypoints`: list of `[col, row]`, start and goal included.
- `samples`: list in time order. Each has `t`, `x`, `y`, `r`, `angle`, `r_dot`,
  `angle_dot`, `speed` and `segment` (number from 0). `speed` is
  `sqrt(r_dot^2 + (r * angle_dot)^2)`. Angles in radians.
- `collisions`: list of indexes in `samples`, empty when the run is clear.

**Record** of a finished run, written by the service: `final_time_s`,
`waypoints`, `collisions`, and `samples` limited to those really sent.

**Program** `robot_core --config FILE --final-time SECONDS`: trajectory on
stdout, exit 0. Invalid input: nothing on stdout, one line on stderr, exit 2.

## Rules

- Allowed libraries: `serde_json` in Rust, numpy and matplotlib in Python. In Go
  and TypeScript, the standard library only. There is no network.
- Rust and Go are formatted as by `rustfmt` and `gofmt`. TypeScript uses only
  types that can be erased (no `enum`, no `namespace`) and imports with the full
  file name, such as `./map_view.ts`.
- Public names use the case of their language: `snake_case` in Rust and Python,
  `CamelCase` in Go, `camelCase` in TypeScript. JSON keys are always `snake_case`.
- Each source file has its own test file, written in the same step, with at
  least one failure path.
- Each function has a header: purpose, inputs, outputs, and its errors.
- A source file stays under 4000 tokens, about 300 lines.

## Given files: read them, do not change them

`core/Cargo.toml`, `service/go.mod`, `web/package.json`, and `web/build.mjs`, which
removes the types of `web/*.ts` and writes `web/dist/*.js` for the browser.

## Definition of done

The three parts build. The page opens from the service. **Compute** shows the
green path around the obstacle, **Start** moves the robot with its red trail and
the velocity curves, **Stop** holds it, and a second page shows the same run. The
final time can be changed. At the end, the Python program accepts the record.
