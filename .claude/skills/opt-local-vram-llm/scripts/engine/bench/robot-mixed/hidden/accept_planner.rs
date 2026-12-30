// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
// SPDX-FileContributor: Martin J.-D. Otis
// Created: 2026-12-29

use robot_core::planner::{line_of_sight, plan_path};
use robot_core::world::World;
use serde_json::json;

type Cell = (i64, i64);

fn world(cols: i64, rows: i64, w: i64, h: i64) -> World {
    World::from_config(&json!({"grid": {"cols": cols, "rows": rows, "cell_size": 1.0}, "obstacle": {"center_cols": w, "center_rows": h}})).unwrap()
}

/// Which side of the line a-b the point is on.
fn turn(a: Cell, b: Cell, p: Cell) -> i64 {
    ((b.0 - a.0) * (p.1 - a.1) - (b.1 - a.1) * (p.0 - a.0)).signum()
}

/// Closed segments a-b and c-d have a common point.
fn cross(a: Cell, b: Cell, c: Cell, d: Cell) -> bool {
    let on = |a: Cell, b: Cell, p: Cell| turn(a, b, p) == 0 && p.0 >= a.0.min(b.0) && p.0 <= a.0.max(b.0) && p.1 >= a.1.min(b.1) && p.1 <= a.1.max(b.1);
    turn(a, b, c) * turn(a, b, d) < 0 && turn(c, d, a) * turn(c, d, b) < 0 || on(a, b, c) || on(a, b, d) || on(c, d, a) || on(c, d, b)
}

/// The rule of the specification, computed another way: the segment meets one of the four sides. For cells outside the obstacle.
fn blocked(w: &World, a: Cell, b: Cell) -> bool {
    let (c0, r0, c1, r1) = w.obstacle();
    let k = [(2 * c0, 2 * r0), (2 * c1 + 2, 2 * r0), (2 * c1 + 2, 2 * r1 + 2), (2 * c0, 2 * r1 + 2)];
    let (p, q) = ((2 * a.0 + 1, 2 * a.1 + 1), (2 * b.0 + 1, 2 * b.1 + 1));
    (0..4).any(|i| cross(p, q, k[i], k[(i + 1) % 4]))
}

#[test]
fn sight_is_exact() {
    for w in [world(13, 11, 4, 3), world(12, 12, 1, 5)] {
        let free: Vec<Cell> = (0..w.cols()).flat_map(|c| (0..w.rows()).map(move |r| (c, r))).filter(|&c| !w.is_obstacle(c).unwrap()).collect();
        for &a in &free {
            for &b in &free {
                assert_eq!(line_of_sight(&w, a, b), !blocked(&w, a, b), "{a:?} to {b:?}");
            }
        }
    }
}

fn length(p: &[Cell]) -> f64 {
    p.windows(2).map(|s| ((s[1].0 - s[0].0) as f64).hypot((s[1].1 - s[0].1) as f64)).sum()
}

#[test]
fn path_around_the_obstacle() {
    let w = world(64, 64, 3, 3);
    assert_eq!(plan_path(&w, (1, 1), (20, 5)).unwrap(), [(1, 1), (20, 5)]);
    assert_eq!(plan_path(&w, (4, 4), (4, 4)).unwrap(), [(4, 4)]);
    for (a, b) in [((1, 1), (62, 62)), ((62, 1), (1, 62)), ((31, 5), (31, 60))] {
        let p = plan_path(&w, a, b).unwrap();
        assert!(p[0] == a && p[p.len() - 1] == b && p.len() > 2);
        assert!(p.windows(2).all(|s| !blocked(&w, s[0], s[1])), "a line enters the obstacle: {p:?}");
        assert!(length(&p) < 1.05 * length(&[a, b]), "path too long: {p:?}");
        assert_eq!(p, plan_path(&w, a, b).unwrap());
    }
}

#[test]
fn large_grid_is_planned() {
    let w = world(1024, 1024, 400, 400);
    let begin = std::time::Instant::now();
    let p = plan_path(&w, (1, 1), (1022, 1022)).unwrap();
    assert!(p.windows(2).all(|s| !blocked(&w, s[0], s[1])));
    assert!(begin.elapsed().as_secs() < 20, "{} s for one path", begin.elapsed().as_secs());
}

#[test]
fn refusals() {
    let w = world(64, 64, 3, 3);
    assert!(plan_path(&w, (31, 31), (1, 1)).unwrap_err().contains("31"));
    assert!(plan_path(&w, (1, 1), (30, 32)).is_err());
    assert!(plan_path(&w, (1, 1), (64, 1)).is_err() && plan_path(&w, (-1, 1), (5, 1)).is_err());
    assert!(plan_path(&world(20, 21, 20, 1), (1, 1), (1, 19)).is_err(), "the obstacle closes the grid");
}
