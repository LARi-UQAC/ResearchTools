<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-06-11
-->

# ResearchTools — Manual

[![License: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/License-PolyForm%20Noncommercial%201.0.0-10243E.svg)](LICENSE)
[![Python 3.x](https://img.shields.io/badge/python-3.x-1F9E8F.svg)](docs/manual/01-installation.md)
[![Platform: Windows](https://img.shields.io/badge/platform-Windows-1F9E8F.svg)](docs/manual/01-installation.md)
[![Docs](https://img.shields.io/badge/docs-19%20chapters-10243E.svg)](docs/manual/00-purpose.md)
[![GitHub Repo stars](https://img.shields.io/github/stars/LARi-UQAC/ResearchTools?style=flat&color=C9762F)](https://github.com/LARi-UQAC/ResearchTools/stargazers)
[![Last commit](https://img.shields.io/github/last-commit/LARi-UQAC/ResearchTools?color=1F9E8F)](https://github.com/LARi-UQAC/ResearchTools/commits/main)
[![Contributors](https://img.shields.io/github/contributors/LARi-UQAC/ResearchTools?color=1F9E8F)](https://github.com/LARi-UQAC/ResearchTools/graphs/contributors)
[![Open issues](https://img.shields.io/github/issues/LARi-UQAC/ResearchTools?color=10243E)](https://github.com/LARi-UQAC/ResearchTools/issues)

<p align="center">
<a href="https://lari-uqac.github.io/ResearchTools/">
  <img src="docs/manual/banner/banner.png" alt="ResearchTools — find what's wrong before anyone else does" width="900">
</a>
</p>

<table align="center" border="0" cellspacing="0" cellpadding="0">
<tr>
<td align="center"><a href="https://lari-uqac.github.io/ResearchTools/"><img src="ResearchToolsLogo.png" alt="ResearchTools logo" width="200"></a></td>
<td align="center"><a href="https://lari-uqac.github.io/ResearchTools/"><img src="docs/manual/researchtools-hero.gif" alt="ResearchTools promo, paper-auditor example" width="420"></a></td>
</tr>
</table>

<details>
<summary><b>Table of contents</b></summary>

- [ResearchTools — Manual](#researchtools--manual)
  - [Why ResearchTools](#why-researchtools)
  - [See it in action](#see-it-in-action)
  - [Quickstart](#quickstart)
  - [The two memories](#the-two-memories)
  - [Manual chapters](#manual-chapters)
  - [Supported harnesses](#supported-harnesses)
  - [License](#license)
  - [Support this project](#support-this-project)

</details>

<a href="https://lari-uqac.github.io/ResearchTools/">ResearchTools</a> is an AI-assisted toolbox for researcher-professors and graduate students. It finds and fixes what's wrong before a reviewer, a thesis committee, or a grant panel does:

- Literature reviews, paper and thesis audits, BibTeX cleanup, reviewer responses, submission
  packages: the academic writing side.
- Code, PCB, and 3D CAD design review, with a dashboard to watch the agents work, and log them.
- A local-model-backed dev loop that keeps the heavy generation off your cloud bill.

Full pitch, the 2026 roadmap, and this manual's own conventions:
[docs/manual/00-purpose.md](docs/manual/00-purpose.md).

**Never let an LLM do your work for you. Use it to improve your work, find your weaknesses,
and help you improve yourself. Never use these tools to conduct a formal or professional
assessment, and do not let the tool make decisions for you. Use at your own risk.**

This file is the entry point only. The manual is split into chapters under `docs/manual/`,
the same way [Architecture.md](Architecture.md) is already split into layers instead of kept
as one flat file — this keeps each topic at a readable size instead of one 1300-line page.

## Why ResearchTools

| Without | With ResearchTools |
|---|---|
| Catch a missing reference or a broken hypothesis flow after the reviewer does | An auditor scores the manuscript first, against the same ScholarEval rubric a committee uses |
| Re-read a cited paper's abstract/contribution/futureworks/statistics and hope the citation says what you think it says | `extract-contributions` checks the citing sentence against the paper's own stated contribution |
| Receive a thesis, an article or a talk as a PDF with no LaTeX source and re-type it before it can be audited | `pdf2md` converts it with mineru to markdown (the UQAC thesis layout, or one document for an article or a talk) and measures what the conversion lost against a second reader of the PDF |
| Burn cloud tokens on routine docstrings and refactors | `local-writer` / `local-coder` push that generation to a local model, for free |
| Know whether a coding task should run on the cloud, through `local-coder`, through aider, or on a switched session | A plan header names `executor`, `tier` and the review bounds, `plan_contract.py` checks it, two hooks enforce it, and the process has a flowchart ([chapter 11](docs/manual/11-local-coding.md)) |
| Guess which local model fits your GPU | `opt-local-vram-llm` tunes the LLM's context window for the card, and `opt-local-stt-vram` scores speech-to-text models beside that LLM (word error, live-caption speed, VRAM) in one table |
| Run local models faster on a large card, and choose the model of each task | `opt-local-vram-llm` also drives faster engines than Ollama (build, settings, comparison, coding bench), and the dashboard tab Models & Resolver gives a model to coding, grading or review, with one button back to Ollama ([chapter 10](docs/manual/10-rt-observe-dashboard.md)) |
| Grade undergraduate lab reports without sending them to a cloud model | `/work-ugs-audit` grades a folder of PDF reports against your rubric with local models only (the `work-ugs-audit` skill, using `language-review` and `figure-review`), annotates each PDF and appends a correction annex, ending with three tables that validate every citation of references, figures and tables. The agent never reads a report, and `figure-review` also serves the four auditors for TikZ, draw.io, SVG, EPS, PDF and bitmap figures |
| Cite a CSA, IEC, IEEE or ICES standard, an IP code or a Quebec law in an engineering contract from memory, with an edition that may be withdrawn and no reason why it applies | The `engineering-standards` skill searches the public CSA catalogue, the IEC webstore (IP codes through IEC 60529), IEEE SA, ISED's ICES list and LégisQuébec for the project, keeps each standard's Préface / Portée and each law's relevant articles (Loi 25 included) as evidence, justifies every reference as required or not required, cites laws in legal format, and checks the references a report already cites (existence, current edition, scope); ISO and EU to follow |
| Receive a quote or a product brief and need a priced, risk-weighted submission, not a hopeful paragraph | `project-plan` turns the sources into a LaTeX soumission: task hours, contingency by risk level, matrices, weekly Gantt, quarter-hour billing, hour banks versus blended rate at measured minimum cost |
| Publish a final CIHR / Common CV XML once and keep the WordPress portfolio current afterwards without retyping blocks or risking a confidential value | The `wp-portfolio-sync` skill migrates the XML once between `cvsync` markers with an anti-fabrication gate, then a recurring update mode takes one entry at a time (`/portfolio update`) into a local dataset (whitelist projection + anti-leak scan + drift baseline + editor-readable formatted HTML) and pushes it automated, reporting after the fact ([06-skills.md](docs/manual/06-skills.md#wp-portfolio-sync--cihr-xml-to-wordpress-migration-plus-a-recurring-update-mode)) |
| Catch a committed secret but not a committed real name (a student, a co-author, an account path) | A global git privacy guard (pre-commit/pre-push, every repository) scans the diff against both betterleaks' secret rules and a machine-local deny list of real names, extended for each new student and never leaving the machine |

Not a replacement for judgment — a second pair of eyes that never gets tired of checking.

## See it in action

![rt-observe dashboard, Real-Time Process tab](docs/manual/rtobserve.png)

The `rt-observe` dashboard watching a live session: hook flow, fan-out to the two memories
(Obsidian vault, `graphify` graph), and a spawned subagent, all on loopback with no external
service. A push-to-talk voice panel (hold P) lets you ask it a question about this toolkit's
own memory out loud, answered by the local LLM through the vault daemon's ask queue and spoken
back in two parts: the vault answer first, then a code-structure note from the matched
project's own `graphify` graph when its vault folder names a `repo:`. Full walkthrough:
[docs/manual/10-rt-observe-dashboard.md](docs/manual/10-rt-observe-dashboard.md).

## Quickstart

```powershell
git clone https://github.com/LARi-UQAC/ResearchTools.git
cd ResearchTools
.\setup.ps1 -All -Personal   # config + Claude links + all tool mirrors
.\setup.ps1 -InstallPython   # optional: .venv-skills, .venv-docs and .venv-pdf2md (in the main clone)
.\setup.ps1 -InstallAiderPath # optional: puts this clone's aider-setup scripts folder on your user Path (aider-night.bat, aider-plan.ps1)
.\setup.ps1 -Update          # update an existing installation in one command (try -Update -Preview first); see manual chapter 01
```

Full install steps (junctions, other-tool mirrors, prerequisites table):
[docs/manual/01-installation.md](docs/manual/01-installation.md).

## The two memories

Two memories back this toolkit, and neither is read or written directly: the Obsidian vault
(what was learned, across every project) and the `graphify` code graph in `graphify-out/`
(what this repository's code IS right now). Both are reached only by dispatching the
`local-writer` agent. The graph's own state is read-only via
`scripts/audit/check-graph-health.ps1`. Full design:
[docs/manual/06-skills.md](docs/manual/06-skills.md#the-two-memories---the-vault-and-the-code-graph).

## Manual chapters

At a glance — commands drive agents, agents draw on skills, and both memories are reached
only through `local-writer` (detail: [06-skills.md](docs/manual/06-skills.md)):

```mermaid
graph LR
  U["You"] -->|"/command"| CC["Your Harness"]
  CC --> AG["Agents"]
  AG --> SK["Skills"]
  SK --> EXT[("Scopus / Gemini /<br/>Copilot APIs, etc.")]
  AG -->|"dispatch local-writer"| VAULT[("Obsidian vault<br/>what was learned")]
  AG -->|"dispatch local-writer"| GRAPH[("graphify graph<br/>what the code is")]
```

| # | Chapter | Covers |
|---|---|---|
| 00 | [Purpose & overview](docs/manual/00-purpose.md) | Mission, 2026 roadmap, manual conventions |
| 01 | [Installation](docs/manual/01-installation.md) | `setup.ps1` / `install.ps1` / `install-junctions.ps1`, prerequisites, the install steps, updating a machine |
| 02 | [Profiles & environment](docs/manual/02-profiles.md) | Domain profiles, API keys, and every Python library of `.venv-skills`, `.venv-docs` and `.venv-pdf2md` (generated tables) |
| 03 | [Token management](docs/manual/03-token-management.md) | Output modes, `/slim` `/concis` `/focus` `/ctx`, switching the session identity |
| 04 | [Commands](docs/manual/04-commands.md) | All slash commands |
| 05 | [Agents](docs/manual/05-agents.md) | All agents, local delegation, loop engineering |
| 06 | [Skills](docs/manual/06-skills.md) | All 33 skills, the two memories |
| 07 | [Hooks and guards](docs/manual/07-hooks.md) | Every hook the toolkit declares: guards before a tool call, scanners, session hooks, git hooks |
| 08 | [Rules and conventions](docs/manual/08-rules.md) | The rules R0 to R38 and the five files that hold them |
| 09 | [Harnesses and mirrors](docs/manual/09-harnesses.md) | Claude Code, Copilot, OpenCode, Continue, Aider and Codex: what each receives, `mirror-policy.json`, session adapters |
| 10 | [rt-observe & dashboard](docs/manual/10-rt-observe-dashboard.md) | Mirror matrix, `/rt-dashboard`, the voice panel |
| 11 | [Local coding and the cloud](docs/manual/11-local-coding.md) | Which executor runs a coding task (cloud, `local-coder`, aider, a switched session), the plan header, review bounds, size ceilings, the flowchart |
| 12 | [PCB design, mixed signals](docs/manual/12-pcb-design.md) | Placeholder, to be written |
| 13 | [3D CAD design, CNC, 3D printing](docs/manual/13-cad-design.md) | Placeholder, to be written |
| 14 | [Aider nightly pipeline](docs/manual/14-aider-pipeline.md) | `aider-setup`, the student `aider-kit.zip`, vs. `local-coder` |
| 15 | [Security audit and guards](docs/manual/15-security-audit.md) | SkillSpector scan of all 25 skills, the global git privacy guard (deny list of real names + secret rules, every repo), the optional billed pull-request review workflow |
| 16 | [Maintenance, checks and CI](docs/manual/16-maintenance.md) | The green stamp, `run-all-checks`, `finish-branch`, the verifiers, the workflows, publishing this site |
| 17 | [ThesisTracker integration](docs/manual/17-thesistracker-integration.md) | The sibling repository, `NEW_ARCHITECTURE.md`, the `form-service` boundary |
| 18 | [File locations](docs/manual/18-file-locations.md) | Directory tree summary, machine-local files |

Relationship diagrams and the 7-layer execution architecture for **this** repository:
[Architecture.md](Architecture.md). The architecture **shared with the sibling repository
ThesisTracker** (form catalogue, twenty-two-unit delivery plan) is a separate file,
[NEW_ARCHITECTURE.md](NEW_ARCHITECTURE.md) — see chapter 17 above; do not confuse the two.

## Supported harnesses

One canonical `.claude/` source, mirrored everywhere below (detail:
[05-agents.md](docs/manual/05-agents.md#using-the-agents-outside-claude-code)):

[![Claude Code](https://img.shields.io/badge/Claude%20Code-native-1F9E8F.svg)](docs/manual/05-agents.md#using-the-agents-outside-claude-code)
[![GitHub Copilot](https://img.shields.io/badge/GitHub%20Copilot-mirrored-1F9E8F.svg?logo=githubcopilot&logoColor=white)](docs/manual/05-agents.md#using-the-agents-outside-claude-code)
[![OpenCode](https://img.shields.io/badge/OpenCode-mirrored-1F9E8F.svg)](docs/manual/05-agents.md#using-the-agents-outside-claude-code)
[![Continue](https://img.shields.io/badge/Continue-mirrored-1F9E8F.svg)](docs/manual/05-agents.md#using-the-agents-outside-claude-code)
[![Aider](https://img.shields.io/badge/Aider-mirrored-1F9E8F.svg)](docs/manual/05-agents.md#using-the-agents-outside-claude-code)
[![Codex](https://img.shields.io/badge/Codex-mirrored-1F9E8F.svg?logo=openai&logoColor=white)](docs/manual/05-agents.md#using-the-agents-outside-claude-code)
[![AGENTS.md readers](https://img.shields.io/badge/AGENTS.md-generic%20readers-1F9E8F.svg)](docs/manual/05-agents.md#using-the-agents-outside-claude-code)

## License

ResearchTools is source-available under [PolyForm Noncommercial 1.0.0](LICENSE): free to
use, copy, and modify for any noncommercial purpose, including academic and research use.
It is not an OSI-approved "open source" licence (OSI requires permitting commercial use),
so it is described here as source-available rather than open source.

Commercial use — any use intended for or directed toward commercial advantage or monetary
compensation — needs a separate written licensing agreement with the copyright holder
before use begins. Contact martin_otis@uqac.ca to discuss terms.

At install time the setup scripts ask for a declaration of noncommercial use, the basis of that use
(personal, institution or company) and an ORCID or ResearchGate link, and they stop without them.
Every file of the repository carries a licence header (identifier, holder, author, creation date)
written by `scripts/docs/license_header.py` and checked by the offline suite, the git pre-commit
stage, a Claude Code guard and a pull-request workflow (rule R40).
If the status of your use changes, a notification is mandatory to comply with the licence. That
notification is the licensor's condition of use, stated here and in the installer, and it is not a
clause of the PolyForm text. Send it to the contact above.

v0.1.0 and earlier were released under the MIT License; that release is unaffected and
keeps its original terms. The cut-over to PolyForm Noncommercial took effect in the commit
that introduced this LICENSE file.

## Support this project

If this toolkit is useful to you, a star helps others find it. Ask for my book (French
version): Vibe Design. 30$ contribution via:

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/s/89b1e1cc6c)
[![PayPal](https://img.shields.io/badge/Donate-PayPal-C9762F.svg)](https://www.paypal.me/MartinJDOtis)
