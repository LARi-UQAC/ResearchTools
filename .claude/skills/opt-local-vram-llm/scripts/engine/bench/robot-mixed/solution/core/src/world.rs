// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
// SPDX-FileContributor: Martin J.-D. Otis
// Created: 2026-12-29

//! The grid, its obstacle and the conversions of coordinates.
use serde_json::Value;

/// The map: whole-number cells, and points measured from the outer corner of cell (0,0).
pub struct World {
    cols: i64,
    rows: i64,
    cell_size: f64,
    obstacle: (i64, i64, i64, i64),
}

/// Reads one number of the configuration. Inputs: configuration, key with a dot. Error: names the key.
pub fn number(config: &Value, key: &str) -> Result<f64, String> {
    let found = key.split('.').try_fold(config, |v, k| v.get(k));
    found
        .and_then(Value::as_f64)
        .filter(|v| v.is_finite())
        .ok_or_else(|| format!("{key}: missing or not a number"))
}

/// Reads one whole number of the configuration. Inputs: configuration, key with a dot. Error: names the key.
pub fn whole(config: &Value, key: &str) -> Result<i64, String> {
    let found = key.split('.').try_fold(config, |v, k| v.get(k));
    found
        .and_then(Value::as_i64)
        .ok_or_else(|| format!("{key}: missing or not a whole number"))
}

/// Reads one cell of the configuration, `[col, row]`. Inputs: configuration, key with a dot. Error: names the key.
pub fn cell(config: &Value, key: &str) -> Result<(i64, i64), String> {
    let found = key.split('.').try_fold(config, |v, k| v.get(k)).and_then(Value::as_array);
    match found.map(|a| a.iter().map(Value::as_i64).collect::<Vec<_>>()).as_deref() {
        Some([Some(c), Some(r)]) => Ok((*c, *r)),
        _ => Err(format!("{key}: missing or not a cell [col, row]")),
    }
}

impl World {
    /// Builds the map. Input: configuration. Error: names the key that is missing or wrong.
    pub fn from_config(config: &Value) -> Result<World, String> {
        let (cols, rows) = (whole(config, "grid.cols")?, whole(config, "grid.rows")?);
        for (key, n) in [("grid.cols", cols), ("grid.rows", rows)] {
            if n < 1 {
                return Err(format!("{key}: at least one cell is needed, got {n}"));
            }
        }
        let cell_size = number(config, "grid.cell_size")?;
        if cell_size <= 0.0 {
            return Err(format!("grid.cell_size: must be positive, got {cell_size}"));
        }
        let (w, h) = (whole(config, "obstacle.center_cols")?, whole(config, "obstacle.center_rows")?);
        for (key, n, most) in [("obstacle.center_cols", w, cols), ("obstacle.center_rows", h, rows)] {
            if n < 0 || n > most {
                return Err(format!("{key}: must be between 0 and {most}, got {n}"));
            }
        }
        let (c, r) = ((cols - w) / 2, (rows - h) / 2);
        Ok(World { cols, rows, cell_size, obstacle: (c, r, c + w - 1, r + h - 1) })
    }

    /// Number of columns.
    pub fn cols(&self) -> i64 {
        self.cols
    }

    /// Number of rows.
    pub fn rows(&self) -> i64 {
        self.rows
    }

    /// Side of a cell.
    pub fn cell_size(&self) -> f64 {
        self.cell_size
    }

    /// First column, first row, last column, last row of the obstacle. Last before first: no obstacle.
    pub fn obstacle(&self) -> (i64, i64, i64, i64) {
        self.obstacle
    }

    /// Tells if a cell belongs to the obstacle. Error: the cell is outside the grid.
    pub fn is_obstacle(&self, cell: (i64, i64)) -> Result<bool, String> {
        let (c, r) = cell;
        if c < 0 || r < 0 || c >= self.cols || r >= self.rows {
            return Err(format!("cell ({c}, {r}) is outside the grid of {} x {}", self.cols, self.rows));
        }
        let (a, b, x, y) = self.obstacle;
        Ok(a <= c && c <= x && b <= r && r <= y)
    }

    /// Centre of a cell.
    pub fn cell_to_xy(&self, cell: (i64, i64)) -> (f64, f64) {
        ((cell.0 as f64 + 0.5) * self.cell_size, (cell.1 as f64 + 0.5) * self.cell_size)
    }

    /// Cell of a point. The right and upper borders belong to the last cells. Error: the point is outside the map.
    pub fn xy_to_cell(&self, x: f64, y: f64) -> Result<(i64, i64), String> {
        let (w, h) = (self.cols as f64 * self.cell_size, self.rows as f64 * self.cell_size);
        if !(0.0..=w).contains(&x) || !(0.0..=h).contains(&y) {
            return Err(format!("point ({x}, {y}) is outside the map of {w} x {h}"));
        }
        let index = |v: f64, n: i64| ((v / self.cell_size).floor() as i64).min(n - 1);
        Ok((index(x, self.cols), index(y, self.rows)))
    }

    /// Distance to the origin and angle in radians.
    pub fn xy_to_polar(&self, x: f64, y: f64) -> (f64, f64) {
        (x.hypot(y), y.atan2(x))
    }

    /// Point of a distance and an angle.
    pub fn polar_to_xy(&self, r: f64, angle: f64) -> (f64, f64) {
        (r * angle.cos(), r * angle.sin())
    }
}
