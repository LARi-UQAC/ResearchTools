<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
SPDX-FileContributor: Claude Opus 5.6
Created: 2026-12-27
-->

# Plan 4 - the simulation service, in Go

**Goal.** One simulation, commanded from a page and watched by several pages at
the same time, on the local computer.

**Language: Go.** Several things happen at once: the clock advances, commands
arrive, and each viewer receives the samples at its own speed. Goroutines and
channels express this directly, and the web server is in the standard library.
Documentation comments start with the name of the function. Test files:
`service/simulation_test.go` and `service/server_test.go`.
Test command: `go test -C service ./...`.

**Contents.** Numbered steps, each naming its file. Done means the tests pass.

1. **Create `service/simulation.go`** with `type Simulation`. Only one goroutine
   owns the state; the others talk to it through channels. The ticks come from a
   channel given to the constructor, so a test sends them itself and never waits.

2. **States**: `idle`, `ready` after a computation, `running`, `stopped`,
   `finished`. `Load` accepts a trajectory, clears the run before and gives
   `ready`. `Start` works from `ready` and `stopped`, and from `finished` it plays
   again from time 0: every viewer first receives `computed` again, so that it
   clears its samples. `Stop` works from `running`. Any other command is an error
   and changes nothing.

3. **Simulated time** advances by `service.tick_s` at each tick while running,
   whatever the real speed of the computer. All the samples up to this time are
   sent, in order, each one once. The time never passes the final time.

4. **Viewers**: `Subscribe` first gives the trajectory without its samples, the
   state and all the samples already played, then the new ones live. A viewer
   whose buffer of `service.viewer_buffer` messages is full is disconnected. It
   never delays the clock nor the other viewers. No goroutine remains after a
   viewer leaves.

5. **Record**: when the run is finished, write the record of `spec.md` in
   `service.record_file`: first a temporary file in the same folder, then a
   rename. Create the folder when it is missing. A failure goes to the log and to
   the state, and does not stop the service.

6. **Create `service/server.go`** with these addresses:

   | Request | Answer |
   |---|---|
   | `GET /` and `GET /dist/...` | `web/index.html` and the files of `web/dist`, nothing else of the disk |
   | `GET /api/config` | the content of `config.json` |
   | `POST /api/compute` with `{"final_time_s": 5}` | 200 and the trajectory without `samples`, plus `sample_count` |
   | `POST /api/start`, `POST /api/stop` | 200 and the state; 409 when the command is not possible now |
   | `GET /api/state` | `state`, `t`, `final_time_s`, `sample_count`, `samples_sent`, `viewers`, `record_error` |
   | `GET /api/stream` | server-sent events: `computed`, `state`, `sample`, with JSON data |

   Every error is a JSON object with the key `error`.

7. **Compute** starts the program `service.core_program` with a list of
   arguments, never through a shell, and stops it after
   `service.core_timeout_s`. A final time that is not a positive number gives
   400. A refusal of the program (exit code 2) gives 422 with its message. Any
   other failure gives 502. The simulation in place is then kept.

8. **Protect the commands**: listen on `service.host` only, refuse a body larger
   than `service.max_body_bytes` with 413, and refuse with 403 a POST whose
   `Origin` header is present and is not the address of the service.

9. **Create `service/main.go`**, so that `go build .` in `service` gives the
   program (every file of the folder is `package main`): read `config.json` in the folder given by
   `--root` (default: the current folder), start, print the address, print the
   number of colliding samples after each computation, and stop properly on an
   interruption.

10. **Write the two test files.** `simulation_test.go` proves: the order of the
    samples and the end at the final time; that `Stop` then `Start` loses and
    repeats nothing; that a late viewer receives the whole run; that a blocked
    viewer does not delay another; the refused commands; and the record.
    `server_test.go` uses a false core program (the test program itself, started
    again) and proves every line of the table, the codes 400, 403, 409, 413, 422
    and 502, and that `/dist/../../config.json` is not served.

**Done when** the tests pass.
