<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
SPDX-FileContributor: Claude Opus 5.6
Created: 2026-12-27
-->

# Plan 1 - the world, in Rust

**Goal.** The configuration, the grid, the obstacle and the conversions of
coordinates that all the calculation depends on.

**Language: Rust.** The planner calls these functions millions of times, and the
types of Rust keep apart a cell (whole numbers) and a point (real numbers).
Documentation comments: `///`. Test file: `core/tests/world.rs`.
Test command: `cargo test --offline --manifest-path core/Cargo.toml`.

**Contents.** Numbered steps, each naming its file. Done means the tests pass.

1. **Create `config.json`** with every key and value of the table in `spec.md`,
   nested by the dots: `grid.cols` is the key `cols` of the object `grid`.

2. **Create `core/src/lib.rs`**, which only declares the modules. The package is
   `robot_core`.

3. **Create `core/src/world.rs`** with `pub struct World` and
   `World::from_config(config: &serde_json::Value) -> Result<World, String>`. It
   refuses a missing key, a grid without cells, a cell size that is not a
   positive number, and an obstacle larger than the grid. The message names the
   key, for example `grid.cols`.

4. **Expose** the methods `cols()`, `rows()`, `cell_size()`, and
   `obstacle() -> (i64, i64, i64, i64)`: first column, first row, last column,
   last row, both ends included, computed by the rule of `spec.md`. An obstacle
   of 0 column or 0 row is legal and means that there is no obstacle:
   `is_obstacle` is then false everywhere.

5. **Add `is_obstacle(&self, cell: (i64, i64)) -> Result<bool, String>`**. A cell
   outside the grid is an error that names the cell and the size of the grid.

6. **Add the conversions**: `cell_to_xy(cell) -> (f64, f64)`, the centre of the
   cell; `xy_to_cell(x, y) -> Result<(i64, i64), String>`, where a point on the
   right or upper border of the map belongs to the last cell and a point outside
   is an error; `xy_to_polar(x, y) -> (f64, f64)` giving `(r, angle)`; and
   `polar_to_xy(r, angle) -> (f64, f64)`.

7. **Write `core/tests/world.rs`.** Prove: the four corners of the obstacle are
   inside it and their outer neighbours are not; another grid size moves the
   obstacle; centre of a cell to point and back, on the corners of the map; point
   to polar and back; the start cell gives an angle of pi/4; and the failures: a
   cell outside, a point outside, and each kind of refused configuration with its
   key in the message.

**Done when** the tests pass and `config.json` holds every key of `spec.md`.
