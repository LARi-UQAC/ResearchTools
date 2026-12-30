// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
// SPDX-FileContributor: Martin J.-D. Otis
// Created: 2026-12-29

//! Theta* on the grid, with an exact visibility test in whole numbers.
use crate::world::World;
use std::cmp::Ordering;
use std::collections::BinaryHeap;

/// A cell waiting in the queue; the lowest `f` leaves first, then the lowest index, so the result never varies.
#[derive(PartialEq)]
struct Waiting {
    f: f64,
    index: usize,
}

impl Eq for Waiting {}

impl Ord for Waiting {
    fn cmp(&self, other: &Self) -> Ordering {
        other.f.total_cmp(&self.f).then_with(|| other.index.cmp(&self.index))
    }
}

impl PartialOrd for Waiting {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

/// Tells if the segment between two cell centres stays away from the obstacle; touching it is a refusal.
///
/// The obstacle is one closed rectangle. Coordinates are doubled, so every centre and corner is a whole number.
/// Two convex shapes are apart when a line separates them: the axes, or the direction of the segment.
pub fn line_of_sight(world: &World, a: (i64, i64), b: (i64, i64)) -> bool {
    let (c0, r0, c1, r1) = world.obstacle();
    if c1 < c0 || r1 < r0 {
        return true;
    }
    let (left, low, right, high) = (2 * c0, 2 * r0, 2 * c1 + 2, 2 * r1 + 2);
    let (ax, ay, bx, by) = (2 * a.0 + 1, 2 * a.1 + 1, 2 * b.0 + 1, 2 * b.1 + 1);
    if ax.max(bx) < left || ax.min(bx) > right || ay.max(by) < low || ay.min(by) > high {
        return true;
    }
    let side = |x: i64, y: i64| (bx - ax) * (y - ay) - (by - ay) * (x - ax);
    let corners = [side(left, low), side(left, high), side(right, low), side(right, high)];
    corners.iter().all(|&s| s > 0) || corners.iter().all(|&s| s < 0)
}

/// Waypoints from `start` to `goal`, both included. Error: a cell that cannot be used, or no path.
pub fn plan_path(world: &World, start: (i64, i64), goal: (i64, i64)) -> Result<Vec<(i64, i64)>, String> {
    for (name, cell) in [("start", start), ("goal", goal)] {
        if world.is_obstacle(cell).map_err(|e| format!("{name}: {e}"))? {
            return Err(format!("{name}: cell ({}, {}) is inside the obstacle", cell.0, cell.1));
        }
    }
    let (cols, rows) = (world.cols(), world.rows());
    let index = |c: (i64, i64)| (c.1 * cols + c.0) as usize;
    let place = |i: usize| (i as i64 % cols, i as i64 / cols);
    let far = |a: (i64, i64), b: (i64, i64)| ((a.0 - b.0) as f64).hypot((a.1 - b.1) as f64);
    let size = (cols * rows) as usize;
    let (mut cost, mut parent, mut closed) = (vec![f64::INFINITY; size], vec![usize::MAX; size], vec![false; size]);
    let (first, last) = (index(start), index(goal));
    cost[first] = 0.0;
    parent[first] = first;
    let mut queue = BinaryHeap::from([Waiting { f: far(start, goal), index: first }]);
    while let Some(Waiting { index: here, .. }) = queue.pop() {
        if closed[here] {
            continue;
        }
        closed[here] = true;
        if here == last {
            let mut path = vec![goal];
            let mut at = here;
            while at != first {
                at = parent[at];
                path.push(place(at));
            }
            path.reverse();
            return Ok(path);
        }
        let (cell, above) = (place(here), parent[here]);
        for (dc, dr) in [(-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1)] {
            let next = (cell.0 + dc, cell.1 + dr);
            if next.0 < 0 || next.1 < 0 || next.0 >= cols || next.1 >= rows || closed[index(next)] {
                continue;
            }
            if !line_of_sight(world, cell, next) {
                continue;
            }
            let from = if line_of_sight(world, place(above), next) { above } else { here };
            let (g, i) = (cost[from] + far(place(from), next), index(next));
            if g < cost[i] {
                cost[i] = g;
                parent[i] = from;
                queue.push(Waiting { f: g + far(next, goal), index: i });
            }
        }
    }
    Err(format!("no path from ({}, {}) to ({}, {})", start.0, start.1, goal.0, goal.1))
}
