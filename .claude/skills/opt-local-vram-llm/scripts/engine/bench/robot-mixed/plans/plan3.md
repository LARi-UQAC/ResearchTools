<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
SPDX-FileContributor: Claude Opus 5.6
Created: 2026-12-27
-->

# Plan 3 - trajectory, collision test and program, in Rust

**Goal.** The motion along the waypoints, the test of every arc against the
obstacle, and the program that the service will call.

**Language: Rust.** Same crate as the grid and the planner: the collision test
uses the only definition of the obstacle, and the result is one small program
without anything to install. Documentation comments: `///`. Test files:
`core/tests/trajectory.rs` and `core/tests/program.rs`.
Test command: `cargo test --offline --manifest-path core/Cargo.toml`.

**Contents.** Numbered steps, each naming its file. Done means the tests pass.

1. **Create `core/src/trajectory.rs`** and declare it in `core/src/lib.rs`. It
   reads no file.

2. **Add `pub struct Trapezoid`** with
   `Trapezoid::new(start: f64, end: f64, duration: f64, accel_fraction: f64) ->
   Result<Trapezoid, String>`, `value(t: f64) -> f64` and `velocity(t: f64) ->
   f64`. `accel_fraction` is the share of the duration used to accelerate, equal
   to the share used to slow down.

3. **The profile is exact at its ends**: `value(0)` is `start`,
   `value(duration)` is `end`, both velocities are zero. The cruise velocity
   follows from these conditions. A time outside the duration takes the nearest
   end. A value of 0.5 for `accel_fraction` gives a triangle and is legal. Refuse
   a duration that is not positive and a fraction outside `0 < f <= 0.5`.

4. **Add `allocate_times(world: &World, waypoints: &[(i64, i64)], total: f64) ->
   Result<Vec<f64>, String>`**: one duration for each segment, proportional to
   its straight length. The sum is `total`, with an error under 1e-9. Refuse
   fewer than two waypoints, and a total that is not a positive finite number.

5. **Add `build_trajectory(world: &World, config: &serde_json::Value,
   waypoints: &[(i64, i64)], total: f64) -> Result<serde_json::Value, String>`**,
   which returns the trajectory object of `spec.md`. On each segment, `r` and
   `angle` follow their own `Trapezoid` between the two cell centres.

6. **Sampling**: `arc.samples_per_segment` instants, evenly spaced, both ends of
   the segment included; fewer than 2 is refused. The first instant of a segment
   is the last one of the segment before: write it once, with the number of the
   earlier segment. The time grows strictly over the whole path, and `n` samples
   on `k` segments give `k * (n - 1) + 1` samples.

7. **Collisions**: the index of every sample whose point is in an obstacle cell.
   Never correct the arc.

8. **Create `core/src/main.rs`**, a few lines around the library: read the two
   options, load the file, plan, build, write the JSON on stdout. Follow the
   contract of the program in `spec.md`, errors included.

9. **Write the two test files.** `trajectory.rs` proves: the ends, the flat top
   and the triangle; that the integral of the velocity is `end - start`; the
   shares of the time; the count of samples and the growing time; the rest at
   each waypoint; **an arc that enters the obstacle although its straight line is
   clear**; and the refused values. `program.rs` runs the real program: the
   default configuration gives a valid object, and a missing file, a missing key
   and a final time of 0 each give exit code 2, an empty stdout and a message.

**Done when** the tests pass.
