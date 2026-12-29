---
hide:
  - navigation
  - toc
title: ResearchTools
---
<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-09-26
-->

<div class="rt-hero" markdown>

![ResearchTools — find what's wrong before anyone else does](manual/banner/banner.png)

# ResearchTools

<p class="rt-subtitle">An AI-assisted toolbox for researcher-professors and graduate students.
It finds and fixes what's wrong before a reviewer, a thesis committee, or a grant panel
does.</p>

<div class="rt-cta" markdown>
[Read the manual](manual/00-purpose.md){ .md-button .md-button--primary }
[Quickstart](manual/01-installation.md){ .md-button }
[View on GitHub](https://github.com/LARi-UQAC/ResearchTools){ .md-button }
</div>

</div>

<div class="rt-feature-grid" markdown>

<div class="rt-feature-card" markdown>

### 📚 Academic writing

Literature reviews, paper and thesis audits, BibTeX cleanup, reviewer responses, submission
packages — a ScholarEval score before the reviewer ever sees it. A review ends in the future works
that no later paper has covered and in typed hypotheses (scientific, simplification, statistical,
working), each bound to the future work that raised it. The figures of a paper or a
thesis (TikZ, draw.io, SVG, bitmap) are reviewed with one shared `figure-review` skill; a
quote or product brief becomes a priced, risk-weighted submission with `/project-plan`, and
`/work-ugs-audit` grades a folder of undergraduate PDF reports against your rubric with local
models only, so a confidential report never reaches a cloud model.

[Skills →](manual/06-skills.md) · [Commands →](manual/04-commands.md)

</div>

<div class="rt-feature-card" markdown>

### 🛠️ Software review, hardware to come

Code design with a bounded review loop, and the `rt-observe` dashboard to watch the agents work
and log what they did - and to ask it a question out loud: hold P, and a local model answers
from the toolkit's own memory, spoken back, nothing leaving the machine. The PCB and 3D CAD
chapters are placeholders.

[See it in action →](manual/10-rt-observe-dashboard.md) · [PCB →](manual/12-pcb-design.md) · [3D CAD →](manual/13-cad-design.md)

</div>

<div class="rt-feature-card" markdown>

### ⚙️ Local-model dev loop

`local-writer` / `local-coder` push routine generation to a local Ollama model instead of the
cloud — a design/plan/code/review loop that keeps token cost down. Which model fits your GPU is
measured, not guessed: `opt-local-vram-llm` tunes the LLM, `opt-local-stt-vram` scores
speech-to-text models beside it.

[Agents →](manual/05-agents.md) · [Local coding and the cloud →](manual/11-local-coding.md)

</div>

</div>

<div class="rt-book" markdown>

[![Vibe Design, book cover](assets/vibe-design-cover.jpg){ width="180" }](https://ko-fi.com/s/89b1e1cc6c)

<div markdown>

## The book: Vibe Design

*Vibe Design*, by Martin J.-D. Otis (in French). Vibe coding, vibe PCB, vibe 3D: a new way of
designing complete systems, in which the engineer works in dialogue with coding agents.

[Get the book on Ko-fi](https://ko-fi.com/s/89b1e1cc6c){ .md-button .md-button--primary }

</div>

</div>

## Why ResearchTools

| Without | With ResearchTools |
|---|---|
| Catch a missing reference or a broken hypothesis flow after the reviewer does | An auditor scores the manuscript first, against the same ScholarEval rubric a committee uses |
| Re-read a cited paper's abstract and hope the citation says what you think it says | `extract-contributions` checks the citing sentence against the paper's own stated contribution |
| Receive a thesis, an article or a talk as a PDF with no LaTeX source and re-type it before it can be audited | `pdf2md` converts it with mineru to markdown (the UQAC thesis layout, or one document for an article or a talk) and measures what the conversion lost against a second reader of the PDF |
| Burn cloud tokens on routine docstrings and refactors | `local-writer` / `local-coder` push that generation to a local model, for free |
| Guess which local model fits your GPU | `opt-local-vram-llm` and `opt-local-stt-vram` measure it on the card, beside what already runs there, and print one table to choose from |
| Run local models faster on a large card | `opt-local-vram-llm` also drives faster engines than Ollama, and the dashboard gives a model to each task, with one button back to Ollama |

---

This page is the homepage of the themed MkDocs Material site (`mkdocs.yml` at the repo root,
brand palette in [assets/extra.css](assets/extra.css) — navy `#10243E`, teal `#1F9E8F`, amber
`#C9762F`, taken from the project's own design system in `post-media/Series Template.dc.html`).
Nothing here duplicates the manual; every link points at the same file a Claude Code session
or a plain GitHub browse would read.

**Preview locally:** `.venv-docs\Scripts\python.exe -m mkdocs serve` (the environment comes from
`.\setup.ps1 -InstallPython`), then open the printed `http://127.0.0.1:8000`.
**Publish:** `mkdocs gh-deploy`, run by hand whenever the docs change — no GitHub Actions
workflow, matching this repo's no-CI/CD policy — then enable Settings → Pages → Deploy from
a branch → `gh-pages`. Links that reach outside `docs/` (to `README.md`, `Architecture.md`,
`.claude/CLAUDE.md`) stay relative in the Markdown, so they work on GitHub and in the editor.
MkDocs only serves `docs/`, so the build hook `scripts/docs/mkdocs_hooks.py` sends each such
link to its page on GitHub (`blob` or `tree` on the branch named by `extra.docs_source_ref` in
`mkdocs.yml`, currently `main`), which means those links only resolve once the change is on
that branch. Heading ids use GitHub's slug algorithm (`toc.slugify` in `mkdocs.yml`), so the
double-dash anchors of `06-skills.md` jump correctly (a repeated heading still gets MkDocs's `_1`
suffix where GitHub writes `-1`). `mkdocs build --strict` is clean, and
fails on a dead link or a dead anchor.

## Start here

The manual lives in [`manual/`](manual/00-purpose.md), one chapter per topic:

| # | Chapter |
|---|---|
| 00 | [Purpose & overview](manual/00-purpose.md) |
| 01 | [Installation](manual/01-installation.md) |
| 02 | [Profiles & environment](manual/02-profiles.md) |
| 03 | [Token management](manual/03-token-management.md) |
| 04 | [Commands](manual/04-commands.md) |
| 05 | [Agents](manual/05-agents.md) |
| 06 | [Skills](manual/06-skills.md) |
| 07 | [Hooks and guards](manual/07-hooks.md) |
| 08 | [Rules and conventions](manual/08-rules.md) |
| 09 | [Harnesses and mirrors](manual/09-harnesses.md) |
| 10 | [rt-observe & dashboard](manual/10-rt-observe-dashboard.md) |
| 11 | [Local coding and the cloud](manual/11-local-coding.md) |
| 12 | [PCB design, mixed signals](manual/12-pcb-design.md) |
| 13 | [3D CAD design, CNC, 3D printing](manual/13-cad-design.md) |
| 14 | [Aider nightly pipeline](manual/14-aider-pipeline.md) |
| 15 | [Security audit and guards](manual/15-security-audit.md) |
| 16 | [Maintenance, checks and CI](manual/16-maintenance.md) |
| 17 | [ThesisTracker integration](manual/17-thesistracker-integration.md) |
| 18 | [File locations](manual/18-file-locations.md) |

## Deep-dive references

Longer, single-topic documents that a manual chapter points into rather than repeats:

- [aider-setup.md](aider-setup.md) — the aider nightly pipeline, full manual
- [rt-observe.md](rt-observe.md) — the toolkit-state dashboard, full reference
- [authoring-and-mirrors.md](authoring-and-mirrors.md) — adding or editing an agent, skill,
  or command, and regenerating the per-tool mirrors
- [contributor-notes.md](contributor-notes.md) — shared conventions (English-only definition
  files, agent/skill layout, local-model routing, git/GitHub workflow)
- [github-repo-setup-playbook.md](github-repo-setup-playbook.md) — portable step-by-step for
  bringing another repo's GitHub presentation up to this same standard (README structure,
  doc-site setup, community files, repo settings, Issue/board/PR process rules), written for a
  Claude Code session to execute, not for a human to read once

## Elsewhere in the repository

- [../README.md](../README.md) — repository root entry point
- [../Architecture.md](../Architecture.md) — this repository's own 7-layer component
  architecture
- [../NEW_ARCHITECTURE.md](../NEW_ARCHITECTURE.md) — the architecture shared with the
  sibling repository ThesisTracker
- [../CONTRIBUTING.md](../CONTRIBUTING.md) · [../CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md)
