# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Independent check of a recorded run: recomputes it from the specification and draws the figure of the report.

Usage: check_run.py --config FILE --record FILE --out FOLDER. Exit: 0 right, 1 a check fails, 2 the input cannot be read.
"""
import argparse
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

FIELDS = ("t", "x", "y", "r", "angle", "r_dot", "angle_dot", "speed", "segment")


def read(config: dict, record: dict) -> tuple[dict, np.ndarray, np.ndarray, float]:
    """Inputs: configuration, record. Output: columns of the samples, waypoints, collisions, final time. Raises ValueError with the name of what is wrong."""
    for key in ("final_time_s", "waypoints", "samples", "collisions"):
        if key not in record:
            raise ValueError(f"{key}: missing in the record")
    if not isinstance(record["samples"], list) or not record["samples"]:
        raise ValueError("samples: empty")
    columns = {}
    for name in FIELDS:
        try:
            columns[name] = np.array([s[name] for s in record["samples"]], dtype=float)
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"{name}: missing or not a number in a sample") from None
        if columns[name].ndim != 1 or not np.isfinite(columns[name]).all():
            raise ValueError(f"{name}: not a finite number in a sample")
    try:
        points = np.array(record["waypoints"], dtype=float)
        final = float(record["final_time_s"])
        hits = np.array(record["collisions"], dtype=int)
    except (TypeError, ValueError):
        raise ValueError("final_time_s, waypoints or collisions: not numbers") from None
    if points.ndim != 2 or points.shape[0] < 2 or points.shape[1] != 2 or not np.isfinite(points).all():
        raise ValueError("waypoints: at least two cells [col, row] are needed")
    if not np.isfinite(final) or final <= 0:
        raise ValueError("final_time_s: not a positive number")
    for part, key in (("grid", "cols"), ("grid", "rows"), ("grid", "cell_size"), ("obstacle", "center_cols"), ("obstacle", "center_rows"), ("profile", "accel_fraction"), ("report", "tolerance")):
        if not isinstance(config.get(part, {}).get(key), (int, float)):
            raise ValueError(f"{part}.{key}: missing in the configuration")
    return columns, points, hits, final


def obstacle(config: dict) -> tuple[int, int, int, int]:
    """Output: first column, first row, and the column and row after the last ones."""
    w, h = config["obstacle"]["center_cols"], config["obstacle"]["center_rows"]
    c, r = (config["grid"]["cols"] - w) // 2, (config["grid"]["rows"] - h) // 2
    return c, r, c + w, r + h


def touches(a: np.ndarray, b: np.ndarray, box: tuple[int, int, int, int]) -> bool:
    """True when the straight line between two cell centres enters or touches the obstacle (whole numbers, everything doubled)."""
    c0, r0, c1, r1 = (2 * v for v in box)
    if c1 <= c0 or r1 <= r0:
        return False
    (ax, ay), (bx, by) = (2 * a + 1).astype(int).tolist(), (2 * b + 1).astype(int).tolist()
    if max(ax, bx) < c0 or min(ax, bx) > c1 or max(ay, by) < r0 or min(ay, by) > r1:
        return False
    side = [(bx - ax) * (y - ay) - (by - ay) * (x - ax) for x in (c0, c1) for y in (r0, r1)]
    return min(side) <= 0 <= max(side)


def velocity(change: np.ndarray, length: np.ndarray, t: np.ndarray, share: float) -> np.ndarray:
    """Velocity of a trapezoid. Inputs: change of the value, duration, time in the segment, share of the ramps."""
    edge = np.clip(np.minimum(t, length - t) / (share * length), 0, 1)
    return change / (length * (1 - share)) * edge


def check(config: dict, record: dict) -> list[dict]:
    """Inputs: configuration, record. Output: one result per check, always in the same order. Raises ValueError when the record cannot be read."""
    s, points, hits, final = read(config, record)
    limit, size, share = config["report"]["tolerance"], config["grid"]["cell_size"], config["profile"]["accel_fraction"]
    out = []

    def add(name: str, worst: float, right: str, wrong: str, ok: bool | None = None) -> None:
        good = bool(worst <= limit if ok is None else ok)
        out.append(dict(name=name, ok=good, worst=float(worst), text=right if good else wrong))

    steps = np.diff(s["t"])
    worst = max(abs(s["t"][0]), abs(s["t"][-1] - final), float(-steps.min()) if steps.size and steps.min() <= 0 else 0.0)
    add("order", worst, "The time grows from 0 to the final time.", "The time is not in order or has wrong ends.", worst <= limit and bool((steps > 0).all()))
    add("polar", max(np.abs(s["r"] * np.cos(s["angle"]) - s["x"]).max(), np.abs(s["r"] * np.sin(s["angle"]) - s["y"]).max()), "x and y agree with r and the angle.", "x and y do not agree with r and the angle.")
    centres = (points + 0.5) * size
    path = np.column_stack([s["x"], s["y"]])
    add("ends", max(np.abs(path[0] - centres[0]).max(), np.abs(path[-1] - centres[-1]).max()), "The run joins the first and last waypoints.", "The run does not join the first and last waypoints.")
    lengths = np.hypot(*np.diff(centres, axis=0).T)
    segments = lengths.size
    number = s["segment"].astype(int)
    last = np.array([np.flatnonzero(number == k)[-1] if (number == k).any() else -1 for k in range(segments)])
    known = bool((last >= 0).all() and number.min() >= 0 and number.max() < segments and (np.diff(number) >= 0).all())
    far = float("1e9")   # the segments of the record are not usable: a difference that no tolerance accepts
    ends = np.concatenate([[0], last])
    add("rest", max(np.abs(s["r_dot"][ends]).max(), np.abs(s["angle_dot"][ends]).max()) if known else far, "The robot is at rest at each waypoint.", "The robot is not at rest at each waypoint.")
    planned = np.concatenate([[0], np.cumsum(lengths / lengths.sum() * final)]) if lengths.sum() else np.zeros(segments + 1)
    add("share", np.abs(s["t"][last] - planned[1:]).max() if known else far, "Each segment has its share of the time.", "A segment does not have its share of the time.")
    worst = far
    if known and lengths.min() > 0:
        r, angle = np.hypot(*centres.T), np.arctan2(centres[:, 1], centres[:, 0])
        inside, length = s["t"] - planned[number], np.diff(planned)[number]
        worst = max(np.abs(velocity(np.diff(v)[number], length, inside, share) - s[k]).max() for v, k in ((r, "r_dot"), (angle, "angle_dot")))
    add("profile", worst, "Both velocities are the trapezoids of the specification.", "A velocity is not the trapezoid of the specification.")
    add("speed", np.abs(np.hypot(s["r_dot"], s["r"] * s["angle_dot"]) - s["speed"]).max(), "The speed agrees with both velocities.", "The speed does not agree with both velocities.")
    box = obstacle(config)
    blocked = sum(touches(a, b, box) for a, b in zip(points, points[1:]))
    add("sight", blocked, "No straight line enters the obstacle.", f"{blocked} straight lines enter the obstacle.", blocked == 0)
    col, row = np.floor(s["x"] / size), np.floor(s["y"] / size)
    found = np.flatnonzero((col >= box[0]) & (col < box[2]) & (row >= box[1]) & (row < box[3]))
    wrong = len(set(found.tolist()) ^ set(hits.tolist())) + len(hits) - len(set(hits.tolist()))
    add("collisions", wrong, f"The {found.size} colliding samples are all reported.", f"{wrong} colliding samples are missing or invented.", wrong == 0)
    return out


def figure(config: dict, record: dict, path: str) -> None:
    """Purpose: the map and the velocities, as PNG. Inputs: configuration, record, file to write. Raises ValueError, OSError."""
    s, points, hits, _ = read(config, record)
    color, size, box = config["colors"], config["grid"]["cell_size"], obstacle(config)
    fig, (up, low) = plt.subplots(2, 1, figsize=(7, 10), height_ratios=[2, 1], layout="constrained")
    up.add_patch(plt.Rectangle((box[0] * size, box[1] * size), (box[2] - box[0]) * size, (box[3] - box[1]) * size, color=color["obstacle"], label="obstacle"))
    up.plot(*((points + 0.5) * size).T, color=color["path"], label="path")
    up.plot(s["x"], s["y"], color=color["trail"], label="trail")
    if hits.size:
        up.plot(s["x"][hits], s["y"][hits], "x", color=color["robot"], label="collision")
    up.set(aspect="equal", xlim=(0, config["grid"]["cols"] * size), ylim=(0, config["grid"]["rows"] * size), xlabel="x (cells)", ylabel="y (cells)")
    up.legend()
    for key, name in (("r_dot", "dr/dt (cells/s)"), ("angle_dot", "d(angle)/dt (rad/s)"), ("speed", "speed (cells/s)")):
        low.plot(s["t"], s[key], color=color[key], label=name)
    low.set(xlabel="time (s)", ylabel="velocity")
    low.legend()
    fig.savefig(path)
    plt.close(fig)


def main() -> int:
    """Command line. Output: exit code, see the header of the file."""
    parser = argparse.ArgumentParser()
    for name in ("config", "record", "out"):
        parser.add_argument("--" + name, required=True)
    a = parser.parse_args()
    try:
        config, record = (json.loads(Path(p).read_text(encoding="utf-8")) for p in (a.config, a.record))
        results = check(config, record)
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        figure(config, record, str(out / "run.png"))
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as e:
        print(f"cannot read the run: {e}", file=sys.stderr)
        return 2
    for x in results:
        print("ok   " if x["ok"] else "WRONG", x["name"], x["text"])
    if record["collisions"]:
        print(f"note: {len(record['collisions'])} samples are inside the obstacle")
    (out / "report.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    return 0 if all(x["ok"] for x in results) else 1


if __name__ == "__main__":
    sys.exit(main())
