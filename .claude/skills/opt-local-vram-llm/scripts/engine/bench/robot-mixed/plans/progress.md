<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
SPDX-FileContributor: Claude Opus 5.6
Created: 2026-12-27
-->

# Progress

**Goal.** The ledger: one section per plan, each a list of tasks.

**Contents.** Task lines only, pointing at `plan<N>.md` for the detail. Marks:
`- [ ]` not done, `- [x]` done, `- [!]` blocked, with one line naming the cause.

## plan1.md
- [ ] config.json with every key of spec.md
- [ ] core/src/lib.rs and core/src/world.rs: grid, obstacle, conversions
- [ ] core/tests/world.rs

## plan2.md
- [ ] core/src/planner.rs: exact line of sight
- [ ] core/src/planner.rs: Theta* returning waypoints
- [ ] core/tests/planner.rs

## plan3.md
- [ ] core/src/trajectory.rs: trapezoid, shares of time, arcs, collisions
- [ ] core/src/main.rs: the program called by the service
- [ ] core/tests/trajectory.rs and core/tests/program.rs

## plan4.md
- [ ] service/simulation.go: states, clock, viewers, record
- [ ] service/server.go and service/main.go: addresses, core program, protection
- [ ] service/simulation_test.go and service/server_test.go

## plan5.md
- [ ] web/types.ts and web/map_view.ts
- [ ] web/test/map_view.test.ts

## plan6.md
- [ ] web/velocity_view.ts and web/controls.ts
- [ ] web/index.html and web/app.ts
- [ ] web/test/velocity_view.test.ts and web/test/controls.test.ts

## plan7.md
- [ ] report/check_run.py: checks, figure, program
- [ ] requirements.txt
- [ ] report/test/test_check_run.py
