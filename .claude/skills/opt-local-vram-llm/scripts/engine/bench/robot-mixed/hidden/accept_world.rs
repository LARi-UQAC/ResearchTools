// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
// SPDX-FileContributor: Martin J.-D. Otis
// Created: 2026-12-29

use robot_core::world::World;
use serde_json::{json, Value};

fn config(cols: i64, rows: i64, w: i64, h: i64, size: f64) -> Value {
    json!({"grid": {"cols": cols, "rows": rows, "cell_size": size}, "obstacle": {"center_cols": w, "center_rows": h}})
}

#[test]
fn obstacle_by_the_rule() {
    for (cols, rows, w, h) in [(64, 64, 3, 3), (10, 7, 2, 4), (9, 12, 9, 1), (8, 8, 0, 3)] {
        let world = World::from_config(&config(cols, rows, w, h, 1.0)).unwrap();
        let (c0, r0) = ((cols - w) / 2, (rows - h) / 2);
        for c in 0..cols {
            for r in 0..rows {
                let inside = c >= c0 && c < c0 + w && r >= r0 && r < r0 + h;
                assert_eq!(world.is_obstacle((c, r)).unwrap(), inside, "cell ({c}, {r}) of {cols} x {rows}");
            }
        }
        if w > 0 && h > 0 {
            assert_eq!(world.obstacle(), (c0, r0, c0 + w - 1, r0 + h - 1));
        }
    }
}

#[test]
fn conversions() {
    let world = World::from_config(&config(20, 10, 2, 2, 0.5)).unwrap();
    for cell in [(0, 0), (19, 0), (0, 9), (19, 9), (7, 3)] {
        let (x, y) = world.cell_to_xy(cell);
        assert!((x - (cell.0 as f64 + 0.5) * 0.5).abs() < 1e-12 && (y - (cell.1 as f64 + 0.5) * 0.5).abs() < 1e-12);
        assert_eq!(world.xy_to_cell(x, y).unwrap(), cell);
        let (r, a) = world.xy_to_polar(x, y);
        assert!((r - x.hypot(y)).abs() < 1e-12 && (a - y.atan2(x)).abs() < 1e-12);
        let (u, v) = world.polar_to_xy(r, a);
        assert!((u - x).abs() < 1e-9 && (v - y).abs() < 1e-9);
    }
    assert_eq!(world.xy_to_cell(10.0, 5.0).unwrap(), (19, 9));
    assert!(world.xy_to_cell(10.01, 1.0).is_err() && world.xy_to_cell(-0.01, 1.0).is_err());
}

#[test]
fn refusals_name_the_key() {
    let world = World::from_config(&config(64, 64, 3, 3, 1.0)).unwrap();
    for cell in [(-1, 0), (0, -1), (64, 0), (0, 64)] {
        assert!(world.is_obstacle(cell).is_err());
    }
    let mut missing = config(64, 64, 3, 3, 1.0);
    missing["grid"].as_object_mut().unwrap().remove("rows");
    for (c, key) in [(missing, "rows"), (config(0, 64, 3, 3, 1.0), "cols"), (config(64, 64, 3, 3, 0.0), "cell_size"), (config(64, 64, 65, 3, 1.0), "center_cols")] {
        let text = World::from_config(&c).err().expect("this configuration must be refused");
        assert!(text.contains(key), "{key} is not named: {text}");
    }
}
