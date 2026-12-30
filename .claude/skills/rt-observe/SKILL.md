---
name: rt-observe
description: Report the state of this toolkit as one local page - the mirror matrix of every agent, skill, command and rule against every harness dialect, plus live sessions, services and plan progress. Trigger on rt-dashboard, mirror matrix, mirror drift, is my toolkit deployed, which harness is missing an agent, toolkit status, harness state. Runs on any OS from a bare clone with no harness installed, because the matrix compares files rather than asking a tool.
---
<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-08-30
-->

# rt-observe

One local view that answers, harness-neutrally: is this toolkit correctly deployed to every
harness in use, what is running right now, and which safe action fixes what is broken.

## Why it exists

ResearchTools keeps one canonical definition set and `install.ps1` fans it out into several
harness dialects. The installer computes a verdict for every target, prints it, and throws it
away. Nothing observes whether the fan-out stayed intact, and drift is therefore invisible
until something behaves like an older version of itself.

A cell being empty is not the problem. **Not knowing which empty cells are deliberate** is the
problem. That is the one thing this skill exists to make impossible to get wrong.

## Run it

```bash
python .claude/skills/rt-observe/scripts/rt_state.py            # human summary
python .claude/skills/rt-observe/scripts/rt_state.py --json     # the whole snapshot
```

Standard library only. No pip install, no npm, no Docker, no build step, and no PowerShell:
the core never shells out to a `.ps1`. Exit 0 is clean, 1 means something is `lost` or
`stale`, 2 is a refusal by design (R12).

To reproduce a fresh clone on a machine with nothing installed, point it at an empty home:

```bash
python .../rt_state.py --json --home /tmp/empty-home
```

## The five states that matter

| State | Meaning |
|---|---|
| `ok` | present, and nothing says it is degraded |
| `by-design` | the generator deliberately skips it, per `mirror-policy.json` |
| `stubbed` | present but reduced to a pointer, body over the Copilot ceiling |
| `trimmed` | present with a shortened description, Codex list budget |
| `stale` | present, but the canonical source is newer than the mirror |
| `lost` | absent with **no** design reason |
| `orphan` | present in a dialect with no canonical source |
| `unknown` | that dialect is not installed here, so nothing can be said about it |

`by-design` and `lost` look identical on disk. Intent comes from `mirror-policy.json` at the
repository root, which `install.ps1` reads as well, so there is one declaration and two
consumers.

## What it will not do

It reports and it recovers; it does not author. It never edits an agent, a skill or a hook.

It never reads the Obsidian vault, and it never reads the code graph: the graph panel renders
a snapshot that `local-writer` produced, because `vault-access-guard.py` refuses
`graphify-out/` to every other caller and a server reading the graph on a caller's behalf is
exactly what that guard exists to stop. The voice panel's questions are relayed to the vault
daemon's own ask queue and never read either store from this process.

## Known limitation

Live MCP connection state exists on no file on disk, so the roster read from configuration is
reported as *configured, liveness unavailable* unless the `claude` binary is on PATH. That is
stated on screen rather than blanked.

## Models and roles (2026-12-29, Issue #154)

The tab **Models & Resolver** shows the local models by task (coding, grading, writing, review), what was measured for
each on the card, and the buttons Optimize, Bench, Start and Stop of the fast engines of
[opt-local-vram-llm](../opt-local-vram-llm/SKILL.md). It is also where a model is chosen. Tick a model, then:

| Button | Written in | Read by |
|---|---|---|
| Use M as Coder, Auditor | `config\aider\` of the data folder | `aider-setup` |
| Use M as Grader, Vision, Reviewer... | the role, through `model_resolver.py --adopt-role`, and `config\ugs_config.json`, which names the set of settings, once every grading role has a model of the card | `work-ugs-audit`, reviews |
| Thinking: off, low, high, xhigh | `config\model-efforts.json`, one value per model | `ollama_bridge.py` |
| Speech recognition: model and card | `.claude/local-voice-stt.json` | the voice panel, at the next recording |
| Back to Ollama | removes the choice and gives back the roles held before | |

The data folder is `RT_ENGINE_HOME`. Without it the tab says so and nothing else changes: every skill stays on Ollama
and thinking stays off. The page sends an identifier only. The server builds the command from its own list, asks for a
confirmation, then reads the file again: a choice that is not in the file is shown as not done. `model_choice.py` refuses
(exit 2) a model that is not optimized, does not fit, has the other role of the pair, has a smaller window than its role
needs, or whose card is absent. The replaced files are kept beside the new ones, with `previous` in their name.
The settings of the kit are a copy: when `aider-setup/config` changes later, the choice is shown as out of date, the kit
refuses to run on it (exit 2), and the choice is made again.

Every line names the role and the card of its model. The table Speech does the same for speech to text (STT) and text to
speech (TTS, the voice of the browser, no card). When no card is chosen, speech takes the first card that is not the one
of the engines (`gpuUuid` of `machine.json`), because Optimize and Bench refuse a card that already holds a model. A
chosen card that is absent is refused by name.

`start_long.py` starts and stops the comparison of the engines and the bench of the speech models. `tuning_history.py`
keeps one line per optimization in `results\tuning-history.jsonl`, and in PostgreSQL when the journal uses it.

**Limits.** A role goes to a model of the engines only while its set is started. The effort is kept per model, not per task, because
the bridge knows only the model. Proven by `test_collect_models.py`, `test_model_choice.py`, `test_start_long.py`,
`test_stt_engine.py` and `test_tuning_history.py`, on invented data.

## Actions of the local roles (2026-11-17)

`collect_local.py` reads the action records that a local role writes to the bridge log (`event` equal to `action`,
built by `work-ugs-audit`'s `ugs_events.py`) and gives each role its last actions as `actions`, oldest first, with
`actions_dropped` for the older ones that were cut. The cap is `caps.local_actions_per_role` in `observe-config.json`
(proposed, not measured). A log with no action record gives the section unchanged. Action records are never counted as
calls or as starts. The page draws each action as a step of the lane, escaped as text.

## The optional journal (2026-09-24)

Two more panels, both absent by default and both additive: an identity/account-to-container
layer in PostgreSQL (`rt_store.py`, the only module that knows postgres exists) and a
trace/audit journal in OpenObserve (`rt_openobserve.py`, the only module that knows it exists;
also a second sink beside the existing `~/.claude/rt-state-actions.jsonl`, which remains the
fallback). Neither is required: with no `postgres`/`openobserve` block declared in
`observe-config.json`, every panel above is unaffected and the two new ones report
`unavailable` with a named reason. Full design, the store split rationale, and the known
limitations (no RBAC in OpenObserve's open-source edition, its 5-hour silent ingest window, and
identifier spoofing across containers) are in
[docs/rt-observe.md](../../../docs/rt-observe.md#the-optional-journal-identity-traces-audit).

## The voice panel (2026-09-26)

A push-to-talk voice panel (hold P, release to send), one place this skill adds an optional
dependency (`requirements-voice.txt` for `faster-whisper`, lazily imported inside
`stt_engine.py`'s default loader only, absent by default reports unavailable with the install
command rather than breaking the dashboard). Whisper runs on the GPU (large-v3-turbo, int8_float16,
cuda: the winner of a scored four-model comparison beside the resident writer-role model,
operator decision 2026-09-26, figures in `observe-config.json` `voice.stt.model_size`), which needs
`requirements-voice-cuda.txt` for the NVIDIA runtime on a machine without a system CUDA
Toolkit; `stt_engine.add_cuda_dll_dirs` puts those DLLs on the search path. The model is warmed
at startup, and the transcript updates live while P is held (sequential re-transcription of the
growing recording, like Devoir2). Every question is relayed to the vault daemon's
own ask queue (`.claude/skills/obsidian-cli`'s `daemon_ask.py`) and answered there - this
process never opens `OBSIDIAN_VAULT` or `graphify-out/` itself. TTS in this phase is the
browser's own `speechSynthesis`, not a new server-side engine. Language is a dropdown
(auto/en/fr) next to the panel, not auto-detected alone.

Since 2026-10-02 the answer arrives in up to two parts, vault first, then the project's own
code graph: `POST /api/voice/ask` returns `202 accepted` with an id at once rather than
blocking, and the panel polls `GET /api/voice/answer?id=` (`CFG.voice.answer_poll_ms`) until a
terminal status, speaking each part as it arrives. The graph part is read-only `graphify
query` against the repository a vault project's own `repo:` property names - gated by a
machine-local, gitignored allowlist (`.claude/local-ask-graph-roots.json`) the daemon refuses
every claim against until the operator configures it, never by the vault note alone (R24;
`.claude/rules/security.md` "A second reader"). Full design:
[docs/rt-observe.md](../../../docs/rt-observe.md#the-voice-panel-2026-09-26).
