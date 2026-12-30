<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
SPDX-FileContributor: Claude Opus 5.6
Created: 2026-12-27
-->

# Plan 2 - Theta* path planning, in Rust

**Goal.** The waypoints from the start to the goal, around the obstacle, made of
straight lines between cells that see each other.

**Language: Rust.** This is the heavy calculation of the project: a search over
all the cells, with an exact visibility test at each step. It must stay fast on a
grid of one million cells. Documentation comments: `///`. Test file:
`core/tests/planner.rs`.
Test command: `cargo test --offline --manifest-path core/Cargo.toml`.

**Contents.** Numbered steps, each naming its file. Done means the tests pass.

1. **Create `core/src/planner.rs`** and declare it in `core/src/lib.rs`. It uses
   `World` and reads no file.

2. **Add `line_of_sight(world: &World, a: (i64, i64), b: (i64, i64)) -> bool`**.
   The segment joins the centres of the two cells. It is blocked as soon as it
   enters **or only touches** an obstacle cell, its border and its corners
   included. Calculate with **whole numbers only**: with coordinates multiplied
   by two, every centre and every corner is a whole number. Do not sample points
   along the segment, because a sample can jump over a corner.

3. **The result is symmetrical**: from `a` to `b` and from `b` to `a`.

4. **Add `plan_path(world: &World, start: (i64, i64), goal: (i64, i64)) ->
   Result<Vec<(i64, i64)>, String>`** with Theta*: the skeleton of A* with eight
   neighbours, and one change. When a neighbour sees the parent of the current
   cell, it is attached to that parent, not to the current cell. A step to a
   neighbour is legal only with a line of sight.

5. **Return the waypoints only**, start first and goal last. Two consecutive
   waypoints always see each other. A start equal to the goal returns one cell.

6. **Refuse with an error**, never with an empty list: a start or a goal outside
   the grid or inside the obstacle (say which one, and its cell), and a goal that
   cannot be reached (name both cells).

7. **Keep it fast**: a priority queue, and tables indexed by the number of the
   cell, not a search in a list. The same input always gives the same path.

8. **Write `core/tests/planner.rs`.** Prove: two waypoints when the corridor is
   clear; around the obstacle, every pair of waypoints has a line of sight and
   the path is less than 5 % longer than the straight line; a segment that only
   touches a corner of the obstacle is blocked; the symmetry; a grid of 1024 x
   1024 cells is planned; and the failures: start inside the obstacle, goal
   outside the grid, and an obstacle that closes the whole width of the grid.

**Done when** the tests pass.
