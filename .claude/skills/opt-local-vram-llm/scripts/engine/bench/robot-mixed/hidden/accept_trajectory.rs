// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
// SPDX-FileContributor: Martin J.-D. Otis
// Created: 2026-12-29

use robot_core::trajectory::{allocate_times, build_trajectory, Trapezoid};
use robot_core::world::World;
use serde_json::{json, Value};

fn config(count: i64) -> Value {
    json!({"grid": {"cols": 64, "rows": 64, "cell_size": 1.0}, "obstacle": {"center_cols": 3, "center_rows": 3}, "profile": {"accel_fraction": 0.25}, "arc": {"samples_per_segment": count}})
}

#[test]
fn profile_is_exact() {
    for (a, b, d, f) in [(2.0, 9.0, 4.0, 0.25), (3.0, -1.0, 0.7, 0.5), (0.0, 1.0, 2.0, 0.1)] {
        let p = Trapezoid::new(a, b, d, f).unwrap();
        assert!((p.value(0.0) - a).abs() < 1e-12 && (p.value(d) - b).abs() < 1e-12 && p.velocity(0.0).abs() < 1e-12 && p.velocity(d).abs() < 1e-12);
        assert!((p.value(-1.0) - a).abs() < 1e-12 && (p.value(d + 1.0) - b).abs() < 1e-12);
        let top = (b - a) / (d * (1.0 - f));
        assert!((p.velocity(d / 2.0) - top).abs() < 1e-9 && (p.velocity(f * d / 2.0) - top / 2.0).abs() < 1e-9);
        let (n, mut sum) = (20000, a);
        for i in 0..n {
            sum += p.velocity((i as f64 + 0.5) * d / n as f64) * d / n as f64;
        }
        assert!((sum - b).abs() < 1e-6 && (p.value(d / 2.0) - (a + b) / 2.0).abs() < 1e-9);
    }
    for (d, f) in [(0.0, 0.25), (-1.0, 0.25), (1.0, 0.0), (1.0, 0.51)] {
        assert!(Trapezoid::new(0.0, 1.0, d, f).is_err());
    }
}

#[test]
fn times_and_samples() {
    let w = World::from_config(&config(10)).unwrap();
    let path = [(1, 1), (4, 5), (4, 15)];
    let t = allocate_times(&w, &path, 3.0).unwrap();
    assert!((t[0] - 1.0).abs() < 1e-9 && (t[1] - 2.0).abs() < 1e-9 && t.len() == 2);
    for bad in [0.0, -1.0, f64::NAN, f64::INFINITY] {
        assert!(allocate_times(&w, &path, bad).is_err());
    }
    assert!(allocate_times(&w, &path[..1], 1.0).is_err());
    let v = build_trajectory(&w, &config(10), &path, 3.0).unwrap();
    let s = v["samples"].as_array().unwrap();
    assert_eq!(s.len(), 2 * 9 + 1);
    assert_eq!((s[9]["segment"].as_i64(), s[10]["segment"].as_i64()), (Some(0), Some(1)));
    assert!(s.windows(2).all(|p| p[1]["t"].as_f64() > p[0]["t"].as_f64()));
    assert!(build_trajectory(&w, &config(1), &path, 3.0).is_err());
}

#[test]
fn arc_that_enters_the_obstacle_is_reported() {
    let w = World::from_config(&config(64)).unwrap();
    // The straight line passes under the obstacle, the arc of constant distance does not.
    let path = [(43, 1), (1, 43)];
    let hits = |p: &[(i64, i64)]| build_trajectory(&w, &config(64), p, 5.0).unwrap()["collisions"].as_array().unwrap().len();
    assert!(hits(&path) > 0 && hits(&[(1, 1), (10, 1)]) == 0);
}
