// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
// SPDX-FileContributor: Martin J.-D. Otis
// Created: 2026-12-29

//! Motion along the waypoints: one trapezoidal profile for the distance, one for the angle.
use crate::world::{number, whole, World};
use serde_json::{json, Value};

/// A move from one value to another, at rest at both ends.
pub struct Trapezoid {
    start: f64,
    end: f64,
    duration: f64,
    ramp: f64,
    cruise: f64,
}

impl Trapezoid {
    /// Inputs: first and last value, duration, share of the duration used to accelerate. Error: names the wrong value.
    pub fn new(start: f64, end: f64, duration: f64, accel_fraction: f64) -> Result<Trapezoid, String> {
        if !(duration.is_finite() && duration > 0.0) {
            return Err(format!("duration must be positive, got {duration}"));
        }
        if !(accel_fraction > 0.0 && accel_fraction <= 0.5) {
            return Err(format!("accel_fraction must be above 0 and at most 0.5, got {accel_fraction}"));
        }
        let ramp = accel_fraction * duration;
        Ok(Trapezoid { start, end, duration, ramp, cruise: (end - start) / (duration - ramp) })
    }

    /// Value at a time; outside the duration, the nearest end.
    pub fn value(&self, t: f64) -> f64 {
        let left = self.duration - t;
        if t <= 0.0 {
            self.start
        } else if left <= 0.0 {
            self.end
        } else if t < self.ramp {
            self.start + self.cruise * t * t / (2.0 * self.ramp)
        } else if left < self.ramp {
            self.end - self.cruise * left * left / (2.0 * self.ramp)
        } else {
            self.start + self.cruise * (t - self.ramp / 2.0)
        }
    }

    /// Velocity at a time; zero outside the duration.
    pub fn velocity(&self, t: f64) -> f64 {
        let edge = t.min(self.duration - t);
        if edge <= 0.0 {
            0.0
        } else {
            self.cruise * (edge / self.ramp).min(1.0)
        }
    }
}

/// Duration of each segment, proportional to its straight length. Error: fewer than two waypoints, wrong total.
pub fn allocate_times(world: &World, waypoints: &[(i64, i64)], total: f64) -> Result<Vec<f64>, String> {
    if waypoints.len() < 2 {
        return Err(format!("at least two waypoints are needed, got {}", waypoints.len()));
    }
    if !(total.is_finite() && total > 0.0) {
        return Err(format!("the final time must be a positive number, got {total}"));
    }
    let far = |p: &[(i64, i64)]| {
        let (a, b) = (world.cell_to_xy(p[0]), world.cell_to_xy(p[1]));
        (b.0 - a.0).hypot(b.1 - a.1)
    };
    let lengths: Vec<f64> = waypoints.windows(2).map(far).collect();
    let sum: f64 = lengths.iter().sum();
    if lengths.iter().any(|&l| l <= 0.0) {
        return Err("two consecutive waypoints are the same cell".to_string());
    }
    Ok(lengths.iter().map(|l| l / sum * total).collect())
}

/// The trajectory object of the specification. Inputs: world, configuration, waypoints, final time. Error: see the parts.
pub fn build_trajectory(world: &World, config: &Value, waypoints: &[(i64, i64)], total: f64) -> Result<Value, String> {
    let (count, share) = (whole(config, "arc.samples_per_segment")?, number(config, "profile.accel_fraction")?);
    if count < 2 {
        return Err(format!("arc.samples_per_segment: at least 2, got {count}"));
    }
    let times = allocate_times(world, waypoints, total)?;
    let (mut samples, mut collisions, mut begin) = (Vec::new(), Vec::new(), 0.0);
    for (segment, (pair, &duration)) in waypoints.windows(2).zip(&times).enumerate() {
        let polar = |c: (i64, i64)| {
            let (x, y) = world.cell_to_xy(c);
            world.xy_to_polar(x, y)
        };
        let ((r0, a0), (r1, a1)) = (polar(pair[0]), polar(pair[1]));
        let error = |e: String| format!("profile.accel_fraction or time: {e}");
        let distance = Trapezoid::new(r0, r1, duration, share).map_err(error)?;
        let turn = Trapezoid::new(a0, a1, duration, share).map_err(error)?;
        for i in (if segment == 0 { 0 } else { 1 })..count {
            let t = if i == count - 1 { duration } else { duration * i as f64 / (count - 1) as f64 };
            let (r, angle, r_dot, angle_dot) = (distance.value(t), turn.value(t), distance.velocity(t), turn.velocity(t));
            let (x, y) = world.polar_to_xy(r, angle);
            if world.xy_to_cell(x, y).and_then(|c| world.is_obstacle(c)).unwrap_or(false) {
                collisions.push(samples.len());
            }
            let last = segment == times.len() - 1 && i == count - 1;
            samples.push(json!({
                "t": if last { total } else { begin + t }, "x": x, "y": y, "r": r, "angle": angle, "r_dot": r_dot,
                "angle_dot": angle_dot, "speed": r_dot.hypot(r * angle_dot), "segment": segment
            }));
        }
        begin += duration;
    }
    let points: Vec<[i64; 2]> = waypoints.iter().map(|&(c, r)| [c, r]).collect();
    Ok(json!({ "final_time_s": total, "waypoints": points, "samples": samples, "collisions": collisions }))
}
