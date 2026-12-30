<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
SPDX-FileContributor: Claude Opus 5.6
Created: 2026-12-27
-->

# Plan 7 - the independent check, in Python

**Goal.** A program that reads the record of a run, recomputes it from the
specification, says if it is right, and draws the figure for a report.

**Language: Python.** numpy recomputes the whole run in a few array operations
and matplotlib makes the figure. The program shares no code with the Rust part:
an error made there is not repeated here. Do not translate the Rust files; start
from `spec.md`. Documentation: docstrings. Test file:
`report/test/test_check_run.py`.
Test command: `python -m unittest discover -s report/test -p "test_*.py"`.

**Contents.** Numbered steps, each naming its file. Done means the tests pass.

1. **Create `report/check_run.py`** with
   `check(config: dict, record: dict) -> list[dict]`. Each result has `name`,
   `ok`, `worst` (the largest difference found, a number) and `text`, one
   sentence. The order and the names are those of step 2, always all present.
   The limit of a difference is `report.tolerance`, except where a step says
   otherwise.

2. **The checks**, computed with numpy on whole arrays:

   | Name | Proves |
   |---|---|
   | `order` | the time starts at 0, grows strictly and ends at `final_time_s` |
   | `polar` | `x` and `y` agree with `r` and `angle`, origin at the outer corner of cell (0,0) |
   | `ends` | the first and last samples are at the centres of the first and last waypoints |
   | `rest` | `r_dot` and `angle_dot` are zero at both ends of each segment |
   | `share` | the duration of each segment is proportional to its straight length |
   | `profile` | on each segment, `r_dot` and `angle_dot` are the trapezoids of `spec.md`, recomputed from the waypoints |
   | `speed` | `speed` agrees with `r_dot`, `r` and `angle_dot` |
   | `sight` | no straight line between two waypoints enters the obstacle |
   | `collisions` | the list is exactly the samples that are in an obstacle cell |

3. **A record that cannot be read is not a failed check**: a missing key, a list
   of samples that is empty or a value that is not a finite number raises
   `ValueError` with the name of what is wrong.

4. **Add `figure(config, record, path)`**: the map above (obstacle, path, trail,
   colliding samples marked) and the three velocities below, with units, legend
   and the colours of the configuration, saved as PNG with the `Agg` backend. No
   window is opened.

5. **Add `main()`**: `check_run.py --config FILE --record FILE --out FOLDER`. It
   prints one line for each check, writes `report.json` and `run.png` in the
   folder, and returns 0 when all the checks pass, 1 when one fails, 2 when the
   input cannot be read. A collision reported correctly is not a failed check,
   but it is printed.

6. **Create `requirements.txt`** with the libraries that are imported.

7. **Write `report/test/test_check_run.py`.** Build a right record in the test
   with numpy, from `spec.md`. Prove: it passes all the checks; **each check fails
   alone or with those that depend on it when its own data is made wrong** (one
   changed sample, a wrong share of time, a hidden collision, a waypoint moved so
   that the line enters the obstacle); the picture exists; the three exit codes;
   and the records that cannot be read.

**Done when** the tests pass.
