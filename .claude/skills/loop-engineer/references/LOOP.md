<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-07-17
-->

# LOOP.md - loop-engineering contract

The contract for a live loop run. The driver (`scripts/loop_engineer.py`) and the scorer
(`scripts/loop_audit.py`) implement it; this file is the human-facing source of truth for the
model tiering, the pipeline, and the safety gates. Read it before a live run.

## Model tiering

Cost lever is effort as much as model: reserve the top model for judgment, push routine work
down, and generate locally.

| Stage | Model | Effort | Why |
|---|---|---|---|
| Design (brainstorming), arbitration | Fable 5 | xhigh | judgment |
| Plan (writing-plans) | Opus | high | structured planning |
| Execute, TDD, review panel, correct | Sonnet | high | routine agentic work |
| Local agents' cloud wrapper | Haiku | medium | frames the task, drives the bridge |
| Code / comments / scoring arithmetic | local (the resolver's coder and writer models) | - | free, on the GPU |
| Plan with `tier: large` (R38) | local, the manually adopted `session` role, window 262144 | - | a plan whose step output cannot fit the coder window and cannot be split, reached through the same bridge |

Routing: Claude Code has one API endpoint per process and no per-subagent endpoint,
environment or provider (Claude Code documentation, sub-agents and LLM gateway pages, read
2026-10-17), so a subagent cannot be pointed at Ollama while the main session stays on
Anthropic. That, and not the subscription, is why local models are reached only through
`ollama_bridge.py` inside the `local-coder` / `local-writer` agents, driven by a Haiku wrapper.
The bridge speaks Ollama's HTTP API, never `ollama run`, and has no fallback tag: it asks
`model_resolver.py` with the caller's `--role`, and no qualified model is a stop, not a
substitution.

The driver flag `loop_engineer.py --loop` is not wired (it exits at once), and `--dry-run`
exercises the control logic offline. The real review bounds are `loop_bounds.py` (R35 as
amended), asked of the owner before the first round.

## Pipeline

Per feature, branch-isolated: design -> plan -> branch -> TDD tests -> code -> comment ->
run tests + review panel -> score -> correct, looping the evaluate/correct/rescore sub-cycle
(steps run/review -> correct -> score). See `SKILL.md` for the numbered steps and which
model/agent owns each.

## Stop gate

Composite (default): `tests green AND no CRITICAL AND no HIGH AND aggregate >= min_score`
(min_score default 90). Hard stops, in order after a gate check: budget cap (`--budget`,
SDK `max_budget_usd`), max iterations (`--max-iters`, SDK `max_turns`), security regression
vs the previous iteration, no-progress plateau (`--patience`).

## Safety gates (non-negotiable)

- Security hard floor: any CRITICAL finding, a betterleaks block, or a CRITICAL pip-audit CVE
  fails the gate regardless of the aggregate.
- Human-gated merge: the loop stops at "ready to merge". The local model never runs
  state-changing git (merge, branch delete, force-push); a Sonnet subagent creates the branch
  and the merge to a protected branch waits for explicit user confirmation.
- Reviewers are installed/first-party only by default. `ai-firstify`, if enabled, runs
  audit-only so it scores rather than restructures code.

## Reviewer report schema (fed to loop_audit)

Each review pass writes one report JSON that `loop_audit.score` consumes:

```json
{
  "tests": {"passed": 0, "failed": 0, "errored": 0},
  "hooks": {"betterleaks_blocked": false, "pip_audit_criticals": 0},
  "findings": [
    {"source": "code-review", "axis": "correctness", "severity": "HIGH", "summary": "..."}
  ]
}
```

Axes: correctness, security, tests, tech-debt, style, ai-first. Severities: CRITICAL, HIGH,
MEDIUM, LOW (unknown -> MEDIUM).

## Ledger artifacts

Written under the run directory, loop-audit-compatible names:

- `PROCESS.md` - todo/checkbox state (started, tests green, score >= min, gate passed, merge).
- `loop-run-log.md` - append-only table: iter, aggregate, tests, security-floor, gate, cost.
- `loop-budget.md` - cap, spent, remaining, iterations.
- `STATE.md` (optional) - free-form notes the orchestrator wants to persist across sessions.
