<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-06-11
-->

# Architecture — Academic Agents, Commands, and Skills

This document maps the academic tooling layer under [.claude/](.). Three layers cooperate: user-facing **slash commands** ([commands/](commands)) launch **agents** ([agents/](agents)), and each agent draws on shared **skills** ([skills/](skills)) and the external Scopus / multi-model APIs. All paths below are relative to the [.claude/](.) directory.

## Layer 1 — Component architecture

The diagram shows which command launches which agent, and which skills each agent consumes. Two agents — [cover-paper](agents/cover-paper.md) and [thesis-proposal-auditor](agents/thesis-proposal-auditor.md) — have no dedicated slash command; they are invoked by name. Every agent depends on the [scopus](skills/scopus) skill for reference validation; the auditors and the researcher additionally route through [deliberation](skills/deliberation), [scholar-evaluation](skills/scholar-evaluation), and [scientific-writing](skills/scientific-writing). The [extract-statistic](skills/extract-statistic) skill is consumed by [paper-auditor](agents/paper-auditor.md) and [thesis-auditor](agents/thesis-auditor.md) (mode `audit`, to review a manuscript's own statistics) and by [scopus-researcher](agents/scopus-researcher.md) (mode `mine`, to extract the reported statistics of the corpus PDFs). The [extract-paper-idea](skills/extract-paper-idea) skill is a sibling of [extract-contributions](skills/extract-contributions) rather than a corpus-mining tool: it merges the SAME paper's own content (via `paper2talk`'s LaTeX flattening, `extract-statistic`'s future-works-cue scan, and `extract-contributions`' marker scan, all pointed at the author's own text) into one JSON, consumed by the new [abstract-writer](agents/abstract-writer.md) agent to draft or refresh that paper's abstract (or, for a UQAC thesis, its Résumé + Abstract pair), reached through `/abstract`. The [latex-writer](agents/latex-writer.md) authoring agent — invoked by context to draft LaTeX, Beamer, and TiKZ — enters the [scientific-writing](skills/scientific-writing) skill through its LaTeX-authoritative entry point and consumes the skill in full (see the Notes). The same agent converts draw.io sheets to TiKZ through the [drawio2tikz](skills/drawio2tikz) skill, whose absolute-coordinate output is the documented exception to the relative-positioning rule. The [geolocalisation](skills/geolocalisation) skill is the one skill a command drives directly rather than through an agent: `/geolocalisation` maps a review corpus's study locations from its `.bib` (draft table + per-paper provenance note, override CSV wins, optional `--full-text` PDF scan), consuming no agent and none of the shared skills. One academic agent is an orchestrator rather than a leaf: [thesis-to-paper](agents/thesis-to-paper.md) turns a student thesis plus its conference papers into one submission-ready journal manuscript, composing `/litreview`, `scientific-writing`, `/bibclean`, `/submitcheck`, and `/auditpaper` INLINE (it runs as a top-level workflow and executes those pipelines itself rather than dispatching them as nested subagents, since a subagent cannot reliably spawn another). It is invoked by name and carries its own multi-session checkpoint protocol; it is documented in the Notes rather than drawn into the diagram above. Two further agents — [local-writer](agents/local-writer.md) and [local-coder](agents/local-coder.md) — sit outside this academic flow: they are local-delegation agents (a Haiku wrapper driving a local Ollama model over a Bash bridge) used for documentation, comments, and code generation, and they are orchestrated by the [loop-engineer](skills/loop-engineer) skill. Both are documented in "Layer 5 — Loop engineering" below rather than in the diagram above. The
[narrative-cv-writer](agents/narrative-cv-writer.md) agent, reached via `/cv`, drafts the FRQ /
tri-agency narrative CV: it consumes [scopus](skills/scopus) (the AU-ID two-step, exactly
[cover-paper](agents/cover-paper.md)'s Artifact 3 pattern), the
[extract-contributions](skills/extract-contributions) skill (a new publication's own contribution
sentence, never a paraphrase of its abstract), [scientific-writing](skills/scientific-writing)
(the same composition rules every authoring agent follows), and its own
[narrative-cv](skills/narrative-cv) skill for the durable master-inventory CRUD, the keyword-
overlap ranking against one competition's own objectives, and the LaTeX/plain-text rendering. It
runs none of the deliberation/scholar-evaluation pipeline the four auditors and the researcher
share, since a CV carries no reference list to cross-review or score. The
[professor-expertise-finder](agents/professor-expertise-finder.md) agent, reached via
`/expertfinder`, now also consumes [scopus](skills/scopus) (`scopus_api.py`'s `author` mode to
resolve a professor's AU-ID, then its `publications` mode for their recent document list -
already sorted most-recent-first, each carrying `approved_publisher` as the "good-quality
venue" bar rather than inventing a separate threshold) and
[extract-contributions](skills/extract-contributions) (each candidate article's own stated
contribution, checked against the keyword clusters, rather than guessed from its title) -
2026-10-08, closing a gap where the draft's article search used ad hoc web search instead of the
skill the repo's own working norm already mandates for verifying information. Faculty/department
directory pages stay WebFetch/WebSearch, since Scopus does not index a university's own site. The
[wp-portfolio-agent](agents/wp-portfolio-agent.md) agent, reached via `/portfolio`, runs a
one-shot migration of a researcher's final CIHR / Canadian Common CV XML export into their
WordPress portfolio: it consumes only its own [wp-portfolio-sync](skills/wp-portfolio-sync)
skill (XML parsing, rendering, the anti-fabrication gate, and the push itself) and none of the
shared academic skills above, since nothing here touches Scopus, deliberation, or
ScholarEval. The agent has no `Write` or `Edit` tool (`Read, Bash` only): `push_wp.py` is the
sole writer, and every write is verified by a read-back after the PUT.

```mermaid
graph TD
  subgraph CMD["Commands — commands/"]
    c1["/auditpaper"]
    c2["/auditreview"]
    c3["/auditthesis"]
    c4["/bibclean"]
    c5["/litreview"]
    c6["/replyreviewer"]
    c7["/submitcheck"]
    c8["/geolocalisation"]
    c9["/recommendation-letter"]
    c10["/litupdate"]
    c11["/talk"]
    c12["/cv"]
    c13["/expertfinder"]
    c14["/portfolio"]
  end

  subgraph AG["Agents — agents/"]
    a1["paper-auditor"]
    a2["scopus-auditor"]
    a3["thesis-auditor"]
    a4["thesis-proposal-auditor"]
    a5["bib-cleaner"]
    a6["scopus-researcher"]
    a7["reviewer-response"]
    a8["submit-checker"]
    a9["cover-paper"]
    a10["latex-writer<br/>LaTeX/Beamer/TiKZ authoring"]
    a11["litreview-updater<br/>incremental review refresh"]
    a12["talk-builder<br/>accepted paper -> conference talk"]
    a13["narrative-cv-writer<br/>FRQ / tri-agency narrative CV"]
    a14["professor-expertise-finder<br/>faculty expertise matching"]
    a15["wp-portfolio-agent<br/>one-shot CIHR XML -> WordPress"]
  end

  subgraph SK["Skills — skills/"]
    s1["scopus<br/>scopus_api.py · download_pdf.py"]
    s2["deliberation<br/>deliberate.py"]
    s3["scholar-evaluation<br/>calculate_scores.py"]
    s4["scientific-writing<br/>float / writing rules"]
    s5["extract-statistic<br/>extract_text.py (--stats-scan) · parse_cache.py"]
    s6["drawio2tikz<br/>drawio2tikz.py"]
    s7["extract-futureworks<br/>extract_text.py (--section-scan) · corpus_index.py (opt-in)"]
    s8["geolocalisation<br/>extract_locations.py · generate_geomap.py"]
    s9["recommendation-letter<br/>generate_letter.py · letter_templates.py"]
    s16["form-service<br/>pdf_ingest.py (validated ingest contract)"]
    s10["paper2talk<br/>talk_model.py · talk_render.py · talk_notes.py"]
    s11["latex-hygiene<br/>tex_check.py (read + patch/scan/accept/build)"]
    s12["narrative-cv<br/>cv_inventory.py · cv_select.py · cv_build.py"]
    s13["professor-expertise-finder<br/>table.py · score.py · selections.py"]
    s14["wp-portfolio-sync<br/>cihr_cv.py · render.py · push_wp.py"]
    s17["contributions-map<br/>merge_inputs.py · coverage.py · axes.py · render_map.py · rank_uncovered.py"]
    s18["design-hypothesis<br/>validate_register.py (register and hand-off check)"]
  end

  subgraph EXT["External APIs / models"]
    e1[("Scopus API")]
    e2["Gemini"]
    e3["GitHub Copilot"]
    e4["Consensus / Scopus.AI"]
  end

  c1 --> a1
  c2 --> a2
  c3 --> a3
  c4 --> a5
  c5 --> a6
  c6 --> a7
  c7 --> a8
  c8 --> s8
  c9 --> s9
  c10 --> a11
  c11 --> a12
  c12 --> a13
  c13 --> a14
  c14 --> a15
  a12 --> s10
  a12 --> s1
  a13 --> s12 & s1
  a14 --> s13 & s1
  a15 --> s14
  a4 -.->|"invoked by name<br/>(no command)"| a4
  a9 -.->|"invoked by name<br/>(no command)"| a9
  a10 -.->|"invoked by context<br/>(no command)"| a10

  a1 --> s1 & s2 & s3 & s4 & s5 & s11
  a2 --> s1 & s2 & s3 & s4
  a3 --> s1 & s2 & s3 & s4 & s5 & s11
  a4 --> s1 & s2 & s3 & s4
  a6 --> s1 & s2 & s4 & s5
  a11 --> s1 & s2 & s3 & s4 & s5 & s7
  a11 --> s17
  s17 -.->|"reads its outputs"| s7
  a6 --> s18
  a11 --> s18
  s18 -.->|"reads its hand-off"| s17
  s17 --> s6
  a7 --> s1 & s2 & s4 & s11
  a8 --> s1 & s3 & s11
  a5 --> s1
  a9 --> s1
  a10 --> s4
  a10 --> s6
  a10 --> s11

  s1 --> e1
  s2 --> e2 & e3 & e4 & e1
  s5 --> e1
```

### Command → agent → skill matrix

| Command | Agent | scopus | deliberation | scholar-evaluation | scientific-writing | extract-statistic | extract-futureworks |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `/auditpaper` | [paper-auditor](agents/paper-auditor.md) | yes | mandatory | yes | yes | audit | audit |
| `/auditreview` | [scopus-auditor](agents/scopus-auditor.md) | yes | mandatory | yes | yes | no | audit |
| `/auditthesis` | [thesis-auditor](agents/thesis-auditor.md) | yes | mandatory | yes | yes | audit | audit |
| *(by name)* | [thesis-proposal-auditor](agents/thesis-proposal-auditor.md) | yes | mandatory | yes | yes | no | audit |
| `/bibclean` | [bib-cleaner](agents/bib-cleaner.md) | yes | no | no | no | no | no |
| `/litreview` | [scopus-researcher](agents/scopus-researcher.md) | yes | mandatory | no | yes | mine | mine |
| `/litupdate` | [litreview-updater](agents/litreview-updater.md) | yes | mandatory | yes | yes | mine | mine |
| `/replyreviewer` | [reviewer-response](agents/reviewer-response.md) | yes | mandatory | no | yes | no | no |
| `/submitcheck` | [submit-checker](agents/submit-checker.md) | yes | no | yes | no | no | no |
| *(by name)* | [cover-paper](agents/cover-paper.md) | yes | no | no | no | no | no |
| `/talk` | [talk-builder](agents/talk-builder.md) | yes | no | no | no | no | no |

`/geolocalisation` invokes the [geolocalisation](skills/geolocalisation) skill directly (no agent, none of the shared skills above), so it is omitted from this matrix; it reuses only the [scopus](skills/scopus) skill's `download_pdf.py` for the optional `--full-text` scan.

`/talk` drives the [talk-builder](agents/talk-builder.md) agent, which consumes the [paper2talk](skills/paper2talk) skill (its own scripts and renderers) and the [scopus](skills/scopus) skill only for reference checks on a borrowed figure; it uses none of the audit skills, since the paper is already accepted and the deliverable is the deck rather than a review. Where the paper lifecycle is concerned, `paper2talk` starts exactly where [submit-checker](agents/submit-checker.md) and [cover-paper](agents/cover-paper.md) stop: acceptance.

`/recommendation-letter` likewise invokes the [recommendation-letter](skills/recommendation-letter) skill directly (no agent, none of the shared skills above), so it is omitted from this matrix; its `generate_letter.py` is standard-library only and compiles the letter with `pdflatex`.

`/project-plan` likewise invokes the [project-plan](skills/project-plan) skill directly (no agent), so it is
omitted from this matrix; its own step 8 calls the [engineering-standards](skills/engineering-standards)
skill and its step 10 calls [latex-hygiene](skills/latex-hygiene) - the only cross-skill pipeline here.

`/cv` drives the [narrative-cv-writer](agents/narrative-cv-writer.md) agent, which is also omitted from this matrix: it consumes [scopus](skills/scopus) and [scientific-writing](skills/scientific-writing) like the matrix's other rows, plus [extract-contributions](skills/extract-contributions) (not one of this matrix's columns) and its own [narrative-cv](skills/narrative-cv) skill, but none of `deliberation`, `scholar-evaluation`, `extract-statistic`, or `extract-futureworks` - a CV has no reference list to deliberate over or ScholarEval score.

`/expertfinder` drives the [professor-expertise-finder](agents/professor-expertise-finder.md) agent, omitted from this matrix because it consumes none of its columns: it verifies faculty/department directory pages directly (`WebFetch`/`WebSearch` - Scopus does not index a university's own site), but ARTICLE discovery and validation go through [scopus](skills/scopus) (`author` mode to resolve the AU-ID, `publications` mode for the recent document list, `approved_publisher` as the quality bar) and [extract-contributions](skills/extract-contributions) (each candidate article's own stated contribution, checked against the keyword clusters) - 2026-10-08, matching the repo's own working norm that every piece of information is verified through the `scopus` skill. It consumes its own [professor-expertise-finder](skills/professor-expertise-finder) skill (`table.py`, `score.py`, `exclusions.py`, `file_search.py`, `selections.py`) plus those two, and nothing from `deliberation`, `scholar-evaluation`, `scientific-writing`, `extract-statistic`, or `extract-futureworks`.

`/portfolio` drives the [wp-portfolio-agent](agents/wp-portfolio-agent.md) agent, likewise omitted from this matrix: it consumes only its own [wp-portfolio-sync](skills/wp-portfolio-sync) skill, none of `scopus`, `deliberation`, `scholar-evaluation`, `scientific-writing`, `extract-statistic`, or `extract-futureworks` - the push is a deterministic migration, not an authoring or audit pipeline.

`/finish-branch` invokes the [finish-branch](skills/finish-branch) skill directly (no agent, none of the shared skills above), so it is omitted from this matrix. It is the end of every ResearchTools branch. Before the pull request, it runs `install.ps1 -Profile <active>` and `scripts/test/run-all-checks.ps1`, whose `verify-mirrors-fresh.ps1` (`scripts/lib/rt-mirrors-fresh.ps1`) fails when the mirrors are stale. After the merge, it runs the skill's own `scripts/finish-branch.ps1 -Refresh`, which removes the worktree and the branch, then calls `setup.ps1 -Update`: the suite on the merged `main`, the mirrors and `install-junctions.ps1 -Sync` (Issue #102).

### Domain profiles

Domain-specific values live outside the agents, in `profiles/<name>.yaml` at the repo root
(`engineering` default, `cosmetic`, plus `_template.yaml`). The active profile is selected
by the `active_profile:` line in [.claude/CLAUDE.md](CLAUDE.md), written by
`install.ps1 -Profile <name>`. Wired consumer today: [scopus-researcher](agents/scopus-researcher.md)
reads `scopus.subject_areas` / `scopus.exclude_areas` (query clauses),
`scopus.relevance_signals` / `off_topic_flag` (Step 3a topical-relevance check), and
`framework_default` (synthesis framework); [design-hypothesis](skills/design-hypothesis) reads the
selector to pick its domain profile (engineering default, cosmetic, else the generic core). The
remaining fields (`author`, `stats_profile`,
`course_context`, `language`) are schema-ready for the other agents. Spec and fallback
rules: [profiles/README.md](../profiles/README.md).

## Layer 2 — Execution flowchart

The auditors ([paper-auditor](agents/paper-auditor.md), [scopus-auditor](agents/scopus-auditor.md), [thesis-auditor](agents/thesis-auditor.md), [thesis-proposal-auditor](agents/thesis-proposal-auditor.md)) share one canonical pipeline. This flowchart traces a request from the slash command through input resolution, Scopus validation, the multi-model deliberation panel, ScholarEval scoring, and the executable improvement plan, then to optional execution with `changes`-package markup. The skill script invoked at each stage is labelled on the node. Agents with a narrower scope ([bib-cleaner](agents/bib-cleaner.md), [submit-checker](agents/submit-checker.md), [cover-paper](agents/cover-paper.md), [reviewer-response](agents/reviewer-response.md), [scopus-researcher](agents/scopus-researcher.md)) enter the same path but skip the stages their matrix row marks "no".

```mermaid
flowchart TD
  U([User request]) --> CMD{"Slash command<br/>or agent name?"}
  CMD -->|"command"| MAP["commands/*.md<br/>launches mapped agent"]
  CMD -->|"by name"| MAP2["cover-paper /<br/>thesis-proposal-auditor"]
  MAP --> IN
  MAP2 --> IN

  IN["Input resolution<br/>$ARGUMENTS · IDE file · pasted text"]
  IN --> MERGE["Merge input/include<br/>recursively (3–4 levels)"]
  MERGE --> PARSE["Parse structure +<br/>extract all references"]

  PARSE --> VAL["Reference validation loop<br/>skills/scopus/scripts/scopus_api.py<br/>cite · validate · verify"]
  VAL --> SOTA["State-of-art search<br/>scopus_api.py search"]
  SOTA --> AUDIT["Section / content audits<br/>emit [FLAG] markers"]
  AUDIT --> FLOAT["scientific-writing compliance check<br/>read SKILL.md (LaTeX section) +<br/>references/ loaded on demand"]

  FLOAT --> DELIB["Deliberation panel<br/>skills/deliberation/scripts/deliberate.py<br/>Gemini + Copilot + Consensus, 2 rounds"]
  DELIB --> GATE{"New references<br/>proposed?"}
  GATE -->|"yes"| REVAL["Re-validate<br/>scopus_api.py verify<br/>(accept only valid:true)"]
  GATE -->|"no"| SCORE
  REVAL --> SCORE

  SCORE["ScholarEval baseline scoring (before plan write)<br/>skills/scholar-evaluation/scripts/calculate_scores.py<br/>emits _scholareval_scores.json + _scholareval_report.txt"]
  SCORE --> PLAN[("Executable plan .md<br/>+ embedded ScholarEval section<br/>(baseline + Score Improvement Tracking table)<br/>+ Deliberation Log")]
  PLAN --> GATE2{"ScholarEval artifacts<br/>present? (json + report<br/>+ plan section)"}

  GATE2 --> EXEC{"User edits,<br/>then executes?"}
  EXEC -->|"yes"| APPLY["Apply changes-package markup<br/>added · replaced · deleted<br/>(id = author / reviewer)"]
  EXEC -->|"no — review only"| END([End])
  APPLY --> RESCORE["Re-run ScholarEval on revised source<br/>calculate_scores.py<br/>emits _scholareval_scores_post.json + _scholareval_report_post.txt"]
  RESCORE --> GATE3{"post overall ><br/>baseline overall?"}
  GATE3 -->|"no — regression"| APPLY
  GATE3 -->|"yes"| END
```

## Layer 3 — Scopus skill internals

The [scopus](skills/scopus) skill is the busiest dependency: six scripts under [skills/scopus/scripts/](skills/scopus/scripts) split metadata, full-text retrieval, author backfill, and the multi-model reviewers. [SKILL.md](skills/scopus/SKILL.md) dispatches `$ARGUMENTS` to one of seven metadata modes on `scopus_api.py` (a pure JSON client that never writes files), to `download_pdf.py` for PDFs, or to `gemini_table.py` for comparison-table cell enrichment. `semantic_scholar_api.py` is a throttled fallback that backfills the full ordered author list when Scopus returns none. `gemini_reviewer.py` and `github_reviewer.py` live here too but are consumed by the [deliberation](skills/deliberation) panel, not by `scopus_api.py`.

**Consensus is not a scopus script.** No file under [skills/scopus](skills/scopus) references it. Consensus is the MCP tool `mcp__claude_ai_Consensus__search`, called by the agent (Claude) itself during the [deliberation](skills/deliberation) step; the agent runs up to four searches, writes them to `evidence.txt`, and hands that file to `deliberate.py` via `--evidence-file`. `deliberate.py` performs only the Gemini and Copilot API calls. The dashed evidence path is shown in the cluster below to make this boundary explicit. (Scopus.AI — Elsevier's manual generative tool — and the `scopus` skill scripts are three distinct things.)

```mermaid
flowchart TD
  AG["Agent / command<br/>$ARGUMENTS"] --> DISP{"Mode dispatch<br/>SKILL.md"}

  DISP -->|"search · cite · validate<br/>verify · author · journal"| API
  DISP -->|"download"| DL
  DISP -->|"table enrich"| GT

  subgraph S["scopus_api.py — pure JSON metadata client"]
    API["scopus_api.py"]
    API --> EP1["Search API"]
    API --> EP2["Abstract Retrieval<br/>(cite / verify)"]
    API --> EP3["Author Search<br/>(author)"]
    API --> EP4["Serial Title<br/>(journal)"]
  end

  EP1 --> ELS[("Elsevier Scopus API<br/>SCOPUS_API_KEY")]
  EP2 --> ELS
  EP3 --> ELS
  EP4 --> ELS

  API -.->|"0 authors on cite/verify<br/>or --enrich-authors"| S2
  S2["semantic_scholar_api.py<br/>authors · paper · match · oa · search<br/>1 req/s throttle"] --> S2EP[("Semantic Scholar<br/>Academic Graph")]
  S2 -.->|"ordered authors backfill"| API

  subgraph D["download_pdf.py — any-format full text"]
    DL["download_pdf.py<br/>doi · bib · url"]
    DL --> DLE["Elsevier Full-Text (PDF)"]
    DL -.->|"OA fallback"| DLS["S2 openAccessPdf (PDF)"]
    DL -.->|"OA tiers"| DLO["Unpaywall · arXiv · PMC ·<br/>landing (PDF / HTML)"]
    DL -.->|"rung 8, default on"| DLB["browser_fetch.py<br/>Chrome + institutional sign-in<br/>(browser_login.py secret provider)"]
    DLE --> CHK{"%PDF magic-byte (PDF)<br/>or text/html + length +<br/>no paywall markers (HTML)<br/>+ HTTPS + size cap"}
    DLS --> CHK
    DLO --> CHK
    DLB --> CHK
    CHK -->|"ok"| REFS[("refs/*.pdf|html|md<br/>_manifest.json (format · tier)")]
    CHK -->|"reject"| FAIL[("refs/_failed.md")]
  end
  DLE --> ELS
  DLS --> S2EP

  GT["gemini_table.py<br/>GEMINI_API_KEY (optional)"] --> GEM[("Google Gemini<br/>2.0 Flash")]

  subgraph R["Reviewer scripts — used by deliberation skill"]
    GR["gemini_reviewer.py"] --> GEM
    HR["github_reviewer.py"] --> GH[("GitHub Models<br/>models.inference.ai.azure.com")]
  end
  DELIB["deliberation/deliberate.py<br/>(Gemini + Copilot only)"] -.-> GR
  DELIB -.-> HR
  AGT["agent (Claude)"] -.->|"mcp Consensus__search ≤4<br/>+ Scopus.AI (manual)"| EV["evidence.txt"]
  EV -.->|"--evidence-file"| DELIB
  CONS[("Consensus MCP")] -.-> AGT
```

### Scopus script reference

| Script | Modes / subcommands | External endpoint | Env var |
| --- | --- | --- | --- |
| [scopus_api.py](skills/scopus/scripts/scopus_api.py) | search · cite · validate · verify · author · journal · publications | Elsevier Search / Abstract Retrieval / Author Search / Serial Title | `SCOPUS_API_KEY` |
| [semantic_scholar_api.py](skills/scopus/scripts/semantic_scholar_api.py) | authors · paper · match · oa · search (keyword search with `--year`, `--limit`), plus `external_ids_for_doi` | Semantic Scholar Academic Graph | `S2_API_KEY` / `SEMANTIC_SCHOLAR_API_KEY` (optional) |
| [download_pdf.py](skills/scopus/scripts/download_pdf.py) | doi · bib · url (any format: pdf/html/md) | strict nine-rung chain: Elsevier → S2 → publisher → Unpaywall → arXiv → PMC → DOI landing → browser (default on, `--no-browser` skips) → manual list; each rung's outcome and reason in the manifest and `_failed.md` | `SCOPUS_API_KEY`, `UNPAYWALL_EMAIL`, `ELSEVIER_INSTTOKEN` (optional) |
| [browser_fetch.py](skills/scopus/scripts/browser_fetch.py) | rung 8 for download_pdf.py | installed Chrome via Playwright (stated fallback to the bundled Chromium), institutional sign-in for hosts listed in [browser-fetch.json](skills/scopus/scripts/browser-fetch.json), one shared `BrowserSession` per run, per-paper `refs/_sources.json` override URL (e.g. ResearchGate); no stealth library | optional: `playwright`, Chrome |
| [browser_login.py](skills/scopus/scripts/browser_login.py) | secret providers for that sign-in | `keyring` (default), `bitwarden` (`bw`, `BW_SESSION`), `keepassxc` (`keepassxc-cli`); password only, no fallback between providers, no secret in any log | optional: `keyring`, or the provider's command line tool |
| [bib_batch.py](skills/scopus/scripts/bib_batch.py) | resolve · enrich · bib · all (candidates → `.bib`: title→DOI, grade A–D, BibTeX) | wraps `scopus_api.py` | `SCOPUS_API_KEY` |
| [bib_audit.py](skills/scopus/scripts/bib_audit.py) | audit an existing `.bib` (required fields, duplicates, DOI validation, venue metrics by ISSN, publisher approval) → `<base>_clean.bib` + `<base>_bib_report.md` + JSON summary; `--no-network` replays the cache | wraps `scopus_api.py` (`cite`, `journal --issn`) | `SCOPUS_API_KEY` |
| [litreview_update.py](skills/scopus/scripts/litreview_update.py) | baseline · delta · changelog (incremental `/litupdate` bookkeeping; reuses `bib_batch.title_match`) | none (offline) | — |
| [gemini_table.py](skills/scopus/scripts/gemini_table.py) | table-cell enrichment | Google Gemini 2.0 Flash | `GEMINI_API_KEY` |
| [gemini_reviewer.py](skills/scopus/scripts/gemini_reviewer.py) | peer-review (deliberation) | Google Gemini 2.0 Flash | `GEMINI_API_KEY` |
| [github_reviewer.py](skills/scopus/scripts/github_reviewer.py) | peer-review (deliberation) | GitHub Models (Azure inference) | GitHub token |

## Layer 4 — Deliberation process

The [deliberation](skills/deliberation) skill runs a two-round Gemini + Copilot debate, then hands the merged suggestions to Claude for arbitration. The step is **MANDATORY** in every host agent and enforced by a completion gate (the four auditors and [scopus-researcher](agents/scopus-researcher.md) refuse "done" until a populated `## Deliberation Log` exists; [reviewer-response](agents/reviewer-response.md) does the same on its Step 8 summary): the model does not skip it on usefulness, length, or confidence grounds, and the only sanctioned skip is genuinely missing model keys, which still records a `[REVIEWER UNAVAILABLE: ...]` marker. Beyond critiquing the draft, the panel actively probes for **missing references to add** — at least one Consensus query per run is a gap probe, and each accepted `coverage_gap` is Scopus-validated, turned into a BibTeX entry with a one-sentence introduction and an insertion point, and routed into the host agent's gap section. Two hard boundaries shape it ([deliberation-protocol.md](skills/deliberation/references/deliberation-protocol.md)): there is no nested-agent dispatch (it is a skill module, not an agent), and a subprocess cannot reach MCP, so `deliberate.py` runs only the two model APIs while the agent gathers Consensus (and, for [scopus-researcher](agents/scopus-researcher.md) only, Scopus.AI) evidence itself and passes it in as a file. The script never accepts, validates, or scores anything — it emits evidence; Claude judges. The deliberation step itself is fully autonomous (no user pause); the one manual checkpoint is the Scopus.AI loop, which belongs to [scopus-researcher](agents/scopus-researcher.md) Step 1a upstream — the agent generates a copy-paste prompt menu, HALTs for the user to run it in the Scopus.AI web UI and paste the result back, then folds that output into the same evidence file. The other five agents have no Scopus.AI branch.

```mermaid
flowchart TD
  START["Agent reaches Deliberation step"] --> EVG

  subgraph EVG["Evidence gathering — agent side"]
    direction TB
    CONS["Consensus search ≤4 · 1/s<br/>(MCP, all agents)<br/>≥1 = gap probe: papers missing?"]
    subgraph SAI["Scopus.AI MANUAL loop — scopus-researcher Step 1a ONLY"]
      direction TB
      SAGEN["Generate prompt menu P1–P5<br/>natural language, one question each"] --> SAPRES["Present prompts to user<br/>for copy-paste"]
      SAPRES --> SAHALT{{"HALT — manual step, no automation<br/>wait for user"}}
      SAHALT --> USER[/"USER runs prompts in Scopus.AI web UI,<br/>pastes back: Summary · refs+DOIs ·<br/>Concept map · Foundational papers"/]
      USER -.->|"refine / iterate"| SAGEN
      USER --> SAING["Ingest: flag every ref [SCOPUS.AI],<br/>validate via Step 2/3 gate"]
    end
  end

  CONS --> EVF
  SAING --> EVF
  SAHALT -.->|"user skips → omit section"| EVF
  EVF[("evidence.txt")] --> RUN["deliberate.py --stdin<br/>--rounds 2 --evidence-file"]

  subgraph SCRIPT["deliberate.py — Gemini + Copilot only · never accepts/scores"]
    RUN --> AVAIL{"Models<br/>available?"}
    AVAIL -->|"both unavailable"| EMPTY["empty merged[] + skip note<br/>exit 0"]
    AVAIL -->|"≥1 available"| R1["Round 1 — independent critique<br/>each model returns<br/>{overall_assessment, suggestions[]}<br/>type · confidence · requires_scopus_validation"]
    R1 --> R2Q{"--rounds 2?"}
    R2Q -->|"yes"| R2["Round 2 — rebuttal<br/>each sees other's R1 JSON<br/>keep / withdraw / strengthen<br/>+ responses_to_other"]
    R2Q -->|"no (rounds 1)"| MERGE
    R2 --> MERGE["Merge: pair by (section, type)<br/>tag agreement, rank<br/>consensus &gt; high &gt; conflict &gt; medium &gt; low"]
  end

  EMPTY --> SKIP["No-op: record<br/>[REVIEWER UNAVAILABLE] ×2"]
  MERGE --> ARB["Claude arbitrates each merged item<br/>arbitration table → 8 provenance markers"]

  ARB --> GATE{"reference_issue / coverage_gap /<br/>requires_scopus_validation?"}
  GATE -->|"full bib fields"| VER["scopus_api.py verify<br/>accept iff valid:true"]
  GATE -->|"existence only"| SR["scopus_api.py search / validate<br/>accept iff ≥1 result"]
  GATE -->|"no"| DEC{"Claude decision"}
  VER --> DEC
  SR --> DEC

  DEC -->|"accept"| APPLY["Apply change<br/>[✓ GEMINI] / [✓ GEMINI + COPILOT]"]
  DEC -->|"low confidence"| FLAG["Flag only<br/>[? GEMINI — LOW]"]
  DEC -->|"conflict"| CONF["Claude resolves<br/>[✓ GEMINI — COPILOT DISAGREED]"]
  DEC -->|"reject"| REJ["[✗ — reason]"]

  APPLY --> LOG
  FLAG --> LOG
  CONF --> LOG
  REJ --> LOG
  SKIP --> LOG
  LOG["Append ## Deliberation Log (MANDATORY)<br/>(Accepted / Flagged / Conflicts / Rejected<br/>+ coverage_gap papers added)"] --> GATEC{"Completion gate:<br/>Deliberation Log present?"}
  GATEC -->|"no"| START
  GATEC -->|"yes"| SCORE["scholar-evaluation scoring next<br/>(auditors + researcher;<br/>reviewer-response skips)"]
```

The arbitration table maps each merged item's `agreement` (`consensus`, `gemini_only`, `copilot_only`, `conflict`) to one of eight provenance markers. Any item proposing a specific paper passes the Scopus gate first — `verify` (accept on `valid: true`) when full fields exist, else `search`/`validate` (accept on ≥1 result). An accepted `coverage_gap` becomes a Scopus-validated BibTeX entry with a one-sentence introduction and an insertion point, routed into the host agent's gap section (paper-auditor Section N, scopus-auditor Section C/G, the thesis auditors' coverage/novelty section, or the researcher synthesis). [reviewer-response](agents/reviewer-response.md) is host-stricter: a panel-proposed reference there runs its own decision tree instead of this generic gate. Graceful skips never abort the host pipeline but are still gated to a logged `[REVIEWER UNAVAILABLE: ...]` marker: one model down → debate with the survivor; both down → empty `merged[]`, step is a no-op; Consensus unreachable → empty evidence file, debate runs on the draft alone.

## Layer 5 — Loop engineering (local-model loop)

The [loop-engineer](skills/loop-engineer) skill is a standalone Agent SDK program
(`scripts/loop_engineer.py`) that runs a budget-bounded develop-and-improve loop while
minimizing cloud cost. The best cloud model (Fable 5) stays orchestrator and judge; cheaper
tiers act (Opus plans, Sonnet executes tests, runs the review panel, and applies
corrections); and code and comments are generated by the local-delegation agents
([local-coder](agents/local-coder.md), [local-writer](agents/local-writer.md)) over
`ollama_bridge.py`, so the bulk generation is free. Neither agent names a model: each passes
its ROLE (`--role coder` / `--role writer`) and `model_resolver.py` returns the tag qualified
for that role from `local-model-state.json`'s `current_by_role` map, with no fallback tag if
none has qualified. The score is computed
by `scripts/loop_audit.py`, a deterministic aggregator over the installed reviewers
(`/code-review`, `/security-guidance`, `pr-review-toolkit`, `systematic-debugging`) and the
betterleaks / pip-audit hooks; it is distinct from the referenced loop-audit tool, which
scores loop *readiness* rather than code quality. Claude Code has one API endpoint per process
and no per-subagent endpoint, environment or provider (documentation read 2026-10-17), so a
subagent cannot be pointed at Ollama while the main session stays on Anthropic: that, and not
the subscription, is why local models are reached through the bridge from a Haiku wrapper.
Switching the whole session with `claude-switch.ps1` works and was measured here, but
Anthropic documents that it does not support routing Claude Code to non-Claude models through
a gateway, and Remote Control is unavailable while the base URL is not api.anthropic.com. A
model ID Claude Code does not recognise is assumed to have a 200K window unless
`CLAUDE_CODE_MAX_CONTEXT_TOKENS` is set, and whether that variable is capped at the model's own
window is not documented and untried here.

Before a local model can be qualified for a role it first needs a tuned tag, which is what the
[opt-local-vram-llm](skills/opt-local-vram-llm) skill produces: it reads the base tag's manifest
and the daemon's own settings, renders a Modelfile with `num_gpu` pinned at 99, then sweeps
`num_ctx` against `OLLAMA_KV_CACHE_TYPE` to find the largest context window that stays fully
resident in VRAM among configurations whose decode throughput clears a floor. It stops at
declaring the tuned tag a role candidate in `local-models.json` and prints the
`model_resolver.py --qualify` command; qualification, which grades code quality against a
frozen task set rather than memory or speed, stays a separate step run on purpose.

The loop wraps the evaluate → correct → rescore sub-cycle. It stops on the composite gate
(tests green AND no CRITICAL/HIGH finding AND aggregate score `>=` min_score, default 90), or
on any hard stop: the budget cap (`--budget`), the max-iteration cap, or a no-progress
plateau. Security is a hard floor — any CRITICAL finding fails the gate regardless of the
aggregate — and the merge to a protected branch is human-gated, so the loop ends at
"ready to merge" and waits for confirmation.

Memory loop, both memories: the same routing and the same enforcement cover the Obsidian vault and
the graphify code graph. `local-writer` is the single caller allowed to read or write either, and
`vault-access-guard.py` refuses every other caller at the tool boundary - the vault since
2026-08-27, the graph since 2026-08-30, that second arm matching the `graphify-out/` path, the
`graphify` CLI and both graph audit scripts by name. Running a read-only graph health check to
learn the graph's state is a consultation, not an exemption.

Vault knowledge loop: throughout the run, `local-writer` writes learnings, decisions, and review
findings to the Obsidian vault (single serialized writer; every write routes through the outbox,
which is the write path, not a fallback - a closed Obsidian does not block the write, it only
defers delivery to the next session start), and the local agents read the vault at task start,
checkpoints, and error recovery so a lesson captured in one iteration feeds the next. Plan-time reads (Design/Plan steps) are baked
into the plan; `executing-plans` does not read. Requires Obsidian open with the CLI enabled. The
[obsidian-cli](skills/obsidian-cli) skill is what both directions of this loop actually call: it
scopes reads to the allowed command surface (`read`, `search`, `files`, `folders`,
`property:read`/`property:set`, `tasks`, `links`, `tags`, `move`, `rename`) and routes every write through the
outbox instead of a direct CLI write command, since `create`/`append`/`prepend` are measured to
fail silently above a JSON-header size threshold. See
[docs/contributor-notes.md](docs/contributor-notes.md) section 5.

## Layer 6 — Aider nightly local-coding pipeline

Where Layer 5 delegates individual steps of a Claude Code session to a local model, the
[aider-setup](skills/aider-setup) skill runs a **second, independent** local-coding pipeline
that needs no Claude Code at all — the point, since it runs overnight when Claude Code and the
model it drives are both closed. Three pieces, three lifetimes: `aider-setup` itself (a Claude
Code skill, daytime, once per machine, to install or fix the pipeline), `R26` in
[workflows.md](.claude/rules/workflows.md) (a rule, binding the plan-file shape every harness
that plans in `docs/superpowers/plans/` writes to, Aider included), and
`scripts/aider-night.ps1`/`.bat` (a plain `cmd` entry point with no Claude Code dependency,
holding a wake lock so Windows' Modern Standby does not throttle an unattended run).

The driver, `scripts/aider-plan.ps1`, runs **one aider process per plan** — the mechanism that
actually drops the context window between plans — against two local Ollama tags resolved from
`config/model-settings.yml`: a writer that codes and its own tests, and a reviewer that runs in
a content-hashed sandbox and can never edit code, however its prompt is answered. After each
plan the driver runs the test suite, then the reviewer, which writes `audit.md` and may reopen
the plan for one more round bounded by `audit.max_rounds_per_plan`. Every token ceiling the
pipeline enforces is measured and lives in `config/context-budget.json` with its own
provenance (R13); `scripts/aider-gpu-probe.py` / `aider-thread-probe.py` /
`aider-ollama-config.py` are what a `num_ctx`/`num_gpu`/`num_thread` recommendation in
`CONFIG_OLLAMA.md` is built from, on this machine's own card rather than assumed.

`config/rules.md` — the file the driver passes as `--read` on every single call — is
**written by hand and the only copy of the rules**: `scripts/aider-rules-check.py` validates it
before every run (no number twice, no gap from R0, no rule over the per-rule cap, nothing cut). `scripts/build/`
is the packaging pipeline that assembles the **student-facing** `aider-kit.zip` from this same
skill's own canonical sources — never from a copy living elsewhere — with a seven-term leak
scan (the operator's account name, this repository's own name, the GPU model, ...) and an
install-then-dry-run gate (`verify-kit-install.ps1`) that installs the assembled kit into a
scratch home and runs the real driver from that installation, because a kit green on every
static check has still shipped a config the installed aider refused to read.

Aider is not a mirror-fanout target in the sense the rest of this layer's harnesses are: it
receives no agent, no command, and (Codex's own convention aside) no skill — only the rules,
through the one `aider-setup-rules` target in `mirror-policy.json`. Marking agents, commands
and skills as simply absent from that policy, rather than declaring and failing them, is what
keeps the mirror matrix from reporting dozens of losses on a harness never meant to receive
them. `rt-observe`'s own `aider` adapter (`.claude/skills/rt-observe/scripts/adapters/aider.py`)
reads the machine-level run records the driver writes atomically to `~/.aider-plan/runs/`, one
per project, and asks liveness of the recorded PID rather than the file's presence, for the
same reason `vault_lock.held_by_live_holder` does on the vault daemon's side: a run killed by a
shutdown leaves its last record behind, and reading that as "still running" reports exactly
backwards.

```mermaid
flowchart TD
  S([--loop --budget B --score min]) --> A["Design<br/>brainstorming - Fable 5"]
  A --> P["Plan<br/>writing-plans - Opus"]
  P --> BR["Branch feat/slug<br/>Sonnet (write git)"]
  BR --> T["TDD: failing tests first<br/>Sonnet"]
  T --> C["Code<br/>local-coder (bridge)"]
  C --> D["Comment + doc<br/>local-writer (bridge)"]
  D --> RUN["Run tests + review panel<br/>code-review · security-guidance ·<br/>pr-review-toolkit · systematic-debugging<br/>Sonnet"]
  RUN --> SC["Score aggregate<br/>loop_audit.py - local-coder"]
  SC --> G{"Composite gate?<br/>tests green AND<br/>no CRITICAL/HIGH AND<br/>score >= min"}
  G -->|"pass"| RM["Ready to merge<br/>local-coder: commit + push + PR"]
  RM --> HM{"Human confirms<br/>merge to main?"}
  HM -->|"yes"| MRG([Merge - human gated])
  HM -->|"no"| STOP([Stop: branch left for review])
  G -->|"fail"| B1{"Budget or<br/>max-iters hit?"}
  B1 -->|"yes"| STOP2([Stop: report best state + ledger])
  B1 -->|"no"| B2{"No progress<br/>N iters?"}
  B2 -->|"yes"| STOP2
  B2 -->|"no"| COR["Correct<br/>writing-plans + executing-plans<br/>Sonnet + local-coder"]
  COR --> RUN
```

Mermaid has no native use-case diagram type, so the actor / use-case view is emulated with a
`flowchart LR`: actors sit outside a system-boundary subgraph, and the oval nodes are the use
cases. The professor sets the budget and threshold and approves the merge; the cloud
orchestrator and tiers plan, review, and correct; the local models generate.

```mermaid
flowchart LR
  prof([Professor / PhD student]):::actor
  orch([Orchestrator - Fable 5]):::actor
  cloud([Cloud tiers - Opus/Sonnet/Haiku]):::actor
  local([Local models - Ornith/Qwen3.5 via Ollama]):::actor

  subgraph SYS["Loop-engineering system"]
    u1(("Set budget and min_score"))
    u2(("Design and plan feature"))
    u3(("Generate code locally"))
    u4(("Comment and document"))
    u5(("Review and score"))
    u6(("Correct until gate"))
    u7(("Approve merge to main"))
  end

  prof --- u1
  prof --- u7
  orch --- u2
  orch --- u5
  cloud --- u2
  cloud --- u5
  cloud --- u6
  local --- u3
  local --- u4
  local --- u6
  classDef actor fill:#EAF4F6,stroke:#1F9E8F,stroke-width:1px,color:#10243E;
```

### Authoring loop (ScholarEval-gated variant)

The same loop applies to writing, driven by the [authoring-loop](agents/authoring-loop.md)
agent. The score comes from the `scholar-evaluation` skill (prose quality) instead of the code
reviewers, and the actors are the authoring agents. Define a subject, author with the matching
agent on Fable 5, audit with `scholar-evaluation` on a cheap model to get the ScholarEval
overall score, loop until the score reaches `min_score` or the spend reaches `max_budget`, then
record the learnings to the project memory with `local-writer`. The gate is the single
ScholarEval overall plus a regression guard (a revision that lowers the score is discarded), and
the budget is advisory unless the run is wrapped in the loop-engineer SDK driver. The five steps
are the contract in the loop-engineer [SKILL.md](skills/loop-engineer/SKILL.md).

```mermaid
flowchart TD
  S([subject + min_score + max_budget]) --> A["Author / revise<br/>authoring agent - Fable 5<br/>(litreview / latex-writer / reviewer-response)"]
  A --> AU["Audit<br/>scholar-evaluation - Sonnet/Haiku<br/>ScholarEval overall + improvement plan"]
  AU --> G{"overall >= min_score?"}
  G -->|"yes"| M["Record learnings to memory<br/>local-writer (Haiku + local model)"]
  M --> DONE([Done])
  G -->|"no"| B{"budget reached<br/>or no progress?"}
  B -->|"yes"| M
  B -->|"no"| R["Feed improvement plan back<br/>(discard a score regression)"]
  R --> A
```

## Layer 6 - Observability

Cross-cutting over every layer above: the `rt-observe` skill reports what this toolkit's own
state IS, rather than what it does.

**Neutral core plus optional adapters.** The core knows no harness name. Each harness is one
module answering `probe(context)` and `collect(context)`, registered in
`.claude/skills/rt-observe/harnesses.json` rather than in code, so adding one is a module plus
a data line with no core edit. Two are built - Claude Code (sessions from the JSONL
transcripts, plus the hooks inventory reusing `build_inventory` from
`.claude/hooks/session-hooks-inventory.py`) and GitHub Copilot Chat (sessions over a read-only
SQLite store, opened `file:...?mode=ro` and never for writing). Copilot CLI, Gemini, Codex,
opencode and Continue are documented in that same registry as not built, with the reason, so a
later session does not re-derive it.

**The mirror matrix** is the centrepiece and the part that needs no harness at all: canonical
definitions against harness dialects, comparing files in a clone. Its intent comes from
`mirror-policy.json` at the repository root, read by `install.ps1` AND by
`.claude/skills/rt-observe/scripts/collect_mirrors.py`. `install.ps1 -Manifest` additionally
records the verdicts it already computed into `.rt-mirrors.json`, which the collector treats as
an enrichment and never as a prerequisite: with no manifest the matrix is still complete, it
simply cannot report drift since an install nobody ran.

**Receipts, not status words.** Every value in the snapshot carries its provenance - what
proved it and when - so a stale receipt renders differently from a fresh one and "green from
three days ago" can never be misread as "green now". A collector that cannot answer returns an
explicit unavailable state with its reason; an unavailable panel is stated on screen rather
than blanked, and never silently omitted.

**Optional persistence (2026-09-24).** The snapshot above is recomputed at every read and kept
nowhere; the journal-durable plan adds an OPTIONAL layer that remembers, split by whether a
mistake in it can be corrected. `rt_store.py` is the ONLY module that knows PostgreSQL exists,
for the mutable half - identity, account-to-container mapping, snapshot history.
`rt_openobserve.py` is the ONLY module that knows OpenObserve exists, for the immutable half -
agent traces, and a second sink for the action-audit log beside its existing JSONL, which
remains the fallback a sink outage cannot take down. Both are declared in `observe-config.json`
under blocks that are absent by default: undeclared is the supported zero-service state, and a
block that IS declared but incomplete is a named configuration error (R3) rather than a silent
no-op. See [docs/rt-observe.md](docs/rt-observe.md#the-optional-journal-identity-traces-audit)
for the store split, the OpenObserve pitfalls it records rather than works around, and what is
left for an operator to verify against a live instance.

**Two boundaries it does not cross.** It never reads the Obsidian vault. It never reads the
code graph either: the graph panel renders a snapshot `local-writer` wrote outside the graph's
own storage, since the access guard refuses the graph to every other caller and a server
reading it on a caller's behalf is precisely what that guard stops.

**Three entry points, one of them a page.** `rt_state.py` prints the snapshot or dumps it as
JSON; `rt_state.py --serve`, reached through the `rt-dashboard` launchers, serves the same
snapshot at `127.0.0.1` and renders it. The server and the one-shot dump share one definition of
what the state is - `section_builders()` returns a callable per section, used by the blocking
assembly and by the server's per-section TTL cache alike, so the page and the file cannot
disagree. The cache has a second, non-blocking mode for serving: a section that has never been
collected reads `collecting` and refreshes on a background thread, because the first
`/api/state` otherwise waits on tier-1 `claude mcp list` reaching 28 servers.

The page itself is two independent tab strips rather than one sheet, and it never scrolls: four
views on the left, the rail's six panels on the right, every overflow handed to a pane. That is
a layout decision with a consequence worth stating - the amount any panel may show is now set by
the screen rather than by how far a reader will scroll. The one place it costs something is the
fan-out, which is measured rather than styled: a pane that is `display: none` is zero pixels
wide, so the canvas refuses to solve a layout while its tab is hidden and re-solves the moment
the tab comes to the front.

The `Real-Time Process` tab is adapter-fed like every other harness fact, and that is the whole of
its design: `claude_code.py` folds the transcript tail it already reads into a step list, a current
state and a token total, and the page draws what it is handed. A harness that cannot report a step
says so, because idle and unreportable render identically on a flow diagram and mean opposite
things. The one number the figures ask for and the harness does not expose is the percentage of a
context window, so it is refused with its reason rather than estimated.

Two collectors feed that tab, split on cost the way `mcp` already was. `adapters/claude_code.py`
folds the transcript TAIL into steps, hooks, subagents and the tokens of the last message.
`collect_usage.py` reads transcripts END TO END for the week total, so it carries its own TTL and
its own floor: a viewer may shorten a section's TTL through the refresh control, and the floor is
what stops that becoming a way to run the expensive scans continuously.

Hover detail is a registry rather than a feature of each panel: an object carries
`data-detail="<kind>"`, a provider returns the pairs, and one renderer draws them. That is a
correctness decision more than a tidiness one - the matrix cell and the fan-out edge describe the
same mirror, and two implementations are two chances to describe it differently.

The launchers do the one thing Python cannot do for itself, which is find an interpreter;
everything else - the port probe, the two refusals about a port already in use, the bind, the
session token - lives in Python where the offline suite reaches it. That is the same split
`run-drill.ps1` and `tune-new-model.ps1` already use, and it is why `rt-dashboard.ps1`,
`rt-dashboard.sh`, `rt-dashboard.bat` and the VS Code task can all be thin.

**The write half.** One route, `POST /api/action`, gated on the session token, behind a closed
whitelist held as data in `actions.json`: an id maps to a fixed argv, and no field of the request
ever reaches a command line, so there is no injection surface to review. A `{token}` inside an
argv entry resolves from a closed server-side table - the interpreter through `shutil.which`, the
repository root, the active profile read from `.claude/CLAUDE.md` - and an unknown token is a
refusal rather than a passthrough. Availability is decided before anything is offered, so an
action whose interpreter is absent renders as a reason rather than a button. Judgement is by
effect (R9): the runner drops the section the action claims to change from the TTL cache and
collects it again through the same builders the page reads, so an action that exits 0 while the
matrix still reports three lost mirrors is reported failed. Every attempt appends a JSON record
to `~/.claude/rt-state-actions.jsonl` (R17), which is the vault journal's shape one layer up.

Session messaging is deliberately three separate mechanisms rather than one: an inbox the page
writes atomically, a `UserPromptSubmit` hook that drains it at the target's next turn, and one
whitelisted action that spawns a NEW headless session. Nothing injects into a running session,
because no mechanism for that exists. A target with no delivery hook is reported unreachable
rather than delivered, and the hook exits 0 in silence whenever its config, its inbox or its
skill is absent - a `UserPromptSubmit` hook that exits non-zero refuses the prompt itself, which
is the 2026-08-27 hook failure with a wider blast radius than the one that caused it.

The page itself is one self-contained file: no CDN, no npm, no build step, both themes
first-class, and every number it uses injected from `observe-config.json` so the markup carries
no configured value. Its tokens are extracted to `assets/rt-tokens.css`, the first shared token
file in this repository, which the three other HTML emitters here (`paper2talk`'s web deck,
`geolocalisation`'s map, and the graph page graphify writes) may adopt later; a test asserts the
page and that file cannot drift apart.

## Layer 7 - Deployment (form-service HTTP API)

`deploy/form-service/` wraps the `form-service` skill scripts (RT-1 through RT-4: PDF
ingest, widget dump, filling, PAdES signing) in a FastAPI application so ThesisTracker calls
one service instead of shelling out to Python. RT-6 adds `GET /publications`, importing
`scopus_api.py` from the *scopus* skill (a second COPY into the image, `SCOPUS_SCRIPTS_DIR`),
cached on disk with a TTL and rate limited with a token bucket sized for the Elsevier quota:
a cohort report over an already-seen roster costs no Scopus call at all, and the quota is a
property of the key rather than of the caller, so the bucket is shared per process rather than
per request. `deploy/docker-compose.yml` runs it alongside a `pgvector/pgvector` Postgres
(needed by RT-7's corpus index, unrelated to the form path) and a Caddy front door whose
hostname is read from the environment. RT-8 adds `POST /cv/build`, importing `cv_build.py` /
`cv_common.py` from the *narrative-cv* skill (a third COPY into the image,
`NARRATIVE_CV_SCRIPTS_DIR`): a stateless narrative-CV render with consenting HQP rows, no LaTeX
compiled on the service (C2) and nothing stored (C3).

```mermaid
flowchart LR
  TT["ThesisTracker<br/>Express API"] -->|"X-Form-Service-Key<br/>PDF bytes plus values"| CADDY["Caddy<br/>reverse proxy"]
  CADDY --> FS["form-service<br/>FastAPI, :8080<br/>stateless"]
  FS --> CERT[("certs volume<br/>signing material only")]
  FS -->|"GET /publications<br/>cached, rate limited"| SCOPUS[("Elsevier Scopus API<br/>key never leaves here")]
  FS --> PUBCACHE[("publications cache volume<br/>TTL, hashed key")]
  FS -->|"/cv/build -> narrative-cv cv_build.py"| CVBUILD["narrative-cv skill<br/>cv_build.py (pure render)"]
  RT7["RT-7 corpus index<br/>(unrelated to the form path)"] --> DB[("db<br/>Postgres 17 + pgvector")]

  classDef svc fill:#D6F0ED,stroke:#1F9E8F,color:#10243E
  classDef store fill:#FBE9D9,stroke:#C9762F,color:#10243E
  class TT,CADDY,FS,RT7,CVBUILD svc
  class CERT,DB,SCOPUS,PUBCACHE store
```

Two properties matter more than the rest of the diagram. The service is reached only over a
private network, behind a shared secret compared in constant time, and the service refuses to
start when that secret is unset or too short. The image carries no AGPL dependency: `pypdf`
(BSD-3) and `pyHanko` (MIT) are the only PDF libraries here, and PyMuPDF (AGPL-3.0) stays
isolated in the `extract-statistic` skill, never installed in this image. `SCOPUS_API_KEY` is
optional at the compose level: an unset key degrades `GET /publications` to `503` with a named
reason, and every other route works without it, unlike `FORM_SERVICE_KEY`, which is required
to start at all.

The dependency runs one way only: ThesisTracker calls the form service, never the reverse.
ThesisTracker itself is a separate system and does not belong in the Layer 1 graph above;
`NEW_ARCHITECTURE.md` is where the two projects meet.

## Notes

- **Instruction files, one owner per topic (Issue #129).** What Claude Code loads at session start is budgeted (150k characters): the cross-project contract is written once in [.claude/contract/rt-contract.md](.claude/contract/rt-contract.md) (not auto-loaded) and spliced into `CLAUDE.template.md` by `scripts/lib/rt-contract.ps1`, the rule files hold rules and one justification, evidence is in [docs/reference/rule-rationale.md](docs/reference/rule-rationale.md), the per-script inventory in [docs/reference/script-inventory.md](docs/reference/script-inventory.md). `scripts/docs/instruction_budget.py` and `script_inventory_check.py` check it; see `docs/contributor-notes.md`, section 8.
- **Agent file format.** Each agent is one flat markdown file [agents/](agents)`<name>.md` whose line 1 opens YAML frontmatter (`name:`, `description:`) — the layout Claude Code's subagent discovery scans. Skills are the opposite: folder-based (`skills/<name>/SKILL.md`). The `.claude/agents/` files are canonical; `install.ps1` (repo root) regenerates the GitHub Copilot (`.github/agents/*.agent.md`), OpenCode, Continue, and Aider mirrors from them, and `install-junctions.ps1` links them per-file into `~/.claude/agents/` for global availability. Skills additionally get a Codex mirror, `.agents/skills/<name>/SKILL.md` — a pointer carrying only the frontmatter, since Codex is the sole harness that discovers skills natively (it scans `.agents/skills` from the working directory up to the repo root); its description is trimmed to whole sentences to fit Codex's skill-list budget, and `.claude/skills/AGENTS.md` is the nested instruction file Codex appends to the root `AGENTS.md` when the working directory sits inside that tree.
- The [deliberation](skills/deliberation) skill is itself a composite step: it runs a two-round Gemini + GitHub Copilot debate, enriches with Consensus and optional Scopus.AI evidence, then re-validates every newly proposed reference through the [scopus](skills/scopus) gate before any suggestion is merged into the plan. It is MANDATORY in all six academic agents and enforced by a completion gate that blocks "done" until a populated `## Deliberation Log` exists; it also actively surfaces missing references to add (gap probe + Scopus-validated `coverage_gap` routing), not only counter-evidence on existing claims.
- Reference enrichment and PDF retrieval share one script set under [skills/scopus/scripts/](skills/scopus/scripts): `scopus_api.py` (Elsevier API first) and `download_pdf.py` (Elsevier, then Semantic Scholar open-access fallback).
- The [extract-statistic](skills/extract-statistic) skill has two modes. `audit` ([paper-auditor](agents/paper-auditor.md) Step 5.7, [thesis-auditor](agents/thesis-auditor.md) Step 8b) reviews a manuscript's own statistics and routes `[STATS …]` flags into the host plan's Results section. `mine` ([scopus-researcher](agents/scopus-researcher.md) Step 3b-stats) extracts the reported statistics of the corpus PDFs and feeds a corpus statistics table plus an improvement-opportunity list into the gap map (9b), Pareto matrix (9d), and hypotheses (10). Its `extract_text.py` is the first text-extraction consumer of `download_pdf.py` output (which it reuses for retrieval rather than reimplementing); it adds PyMuPDF (`pymupdf4llm` for LLM-ready Markdown with tables inline, `pymupdf` for structured `find_tables`), which are AGPL-3.0 and isolated in `read_pdf()` so an MIT parser can be swapped back if the repo is ever distributed. The skill never runs a deliberation panel itself — its findings are critiqued by the host agent's single mandatory [deliberation](skills/deliberation) step, keeping one panel per run. It has engineering-default domain checks with a selectable cosmetic profile ([domain-profiles.md](skills/extract-statistic/references/domain-profiles.md)). `parse_cache.py` (RT-7) caches the parse behind `read_pdf`/`read_textlike` keyed on the source SHA-256, so every one of the above consumers — `audit`, `mine`, and `extract-futureworks`'s section scan — gets faster on a re-run for free; the cache is additive and a miss behaves exactly as before.
- `corpus_index.py` (RT-7, opt-in, [extract-statistic](skills/extract-statistic)) is an ad-hoc cross-corpus retrieval index, never a feed into the statistics or future-works pipelines above. Four rules bound it: strictly additive (`scan_sections()`/`scan_stats()` untouched); every hit carries citekey, page, and the verbatim passage for human verification (the [geolocalisation](skills/geolocalisation) provenance contract); the build never runs implicitly inside another skill; and a retrieval hit is never a citation — it still passes the normal Scopus validation gate before entering any document. The embedder is an injected callable defaulting to the local Ollama HTTP endpoint on `127.0.0.1` (the same daemon `local-writer`/`local-coder` already use), so no corpus text leaves the machine and there is no cloud embedding vendor. The vector store is the `pgvector/pgvector:pg17` Postgres RT-5's compose already runs (`db` service, `deploy/docker-compose.yml`); no separate vector vendor is introduced.
- ScholarEval scoring is standardized across the three auditors ([paper-auditor](agents/paper-auditor.md), [thesis-auditor](agents/thesis-auditor.md), [thesis-proposal-auditor](agents/thesis-proposal-auditor.md)): each invokes `calculate_scores.py` **before** writing its plan, embeds the score section in the plan, and emits a standalone `_scholareval_report.txt` plus the `_scholareval_scores.json` it was computed from. A final completion gate blocks "done" until all three artifacts exist. The `thesis-proposal-auditor` passes a custom `--weights` file (proposal weights differ); the script defaults already match `thesis-auditor`/`paper-auditor`, so only the proposal needs one.
- The [latex-writer](agents/latex-writer.md) agent is the academic LaTeX authoring helper (papers, Beamer slides, TiKZ figures, theses), invoked by context from the top-level session — when it authors a section fresh or executes an auditor's improvement plan — rather than by a slash command. Its definition carries no inline rule copies: on every authoring or revision task it reads [skills/scientific-writing/SKILL.md](skills/scientific-writing/SKILL.md) in full, treats that skill's **"LaTeX Academic Writing (ResearchTools)"** section as authoritative (the LaTeX option), and loads all six `references/` files on demand — `float_authoring_rules.md`, `citation_styles.md`, `imrad_structure.md`, `figures_tables.md`, `reporting_guidelines.md`, `writing_principles.md`. The skill is therefore the single source of truth; the agent never relies on a memorized subset. Figure conversion from draw.io routes through the [drawio2tikz](skills/drawio2tikz) skill; its absolute-coordinate, non-TiKZiT output is the sanctioned exception to the relative-positioning rule and still obeys the float citation/label/caption rules.
- **How every academic agent consumes `scientific-writing` (single source of truth).** The four auditors ([scopus-auditor](agents/scopus-auditor.md), [paper-auditor](agents/paper-auditor.md), [thesis-auditor](agents/thesis-auditor.md), [thesis-proposal-auditor](agents/thesis-proposal-auditor.md)) and the two author agents ([scopus-researcher](agents/scopus-researcher.md), [reviewer-response](agents/reviewer-response.md)) each open with a **"Skill consultation (mandatory first step)"** that reads `SKILL.md` in full, treats the LaTeX Academic Writing section as authoritative, and loads the six `references/` files on demand — not just `float_authoring_rules.md` as before. The inline float checklist each agent keeps is now explicitly the float slice of that skill, and the anti-AI-style reminders point to `writing_principles.md` as canonical.
- **Where authoring happens — the rule that avoids nested-subagent spawning.** Top-level authoring (writing a section, or *executing* an auditor's plan) delegates to [latex-writer](agents/latex-writer.md), which loads the full skill; a top-level spawn is reliable. The six academic agents above run as subagents, so they cannot reliably spawn another subagent — they read `SKILL.md` directly and author/check themselves, and must not call `latex-writer`. Accordingly, each auditor's plan footer and execution mode route plan execution through `latex-writer` so every `\added`/`\replaced` float and paragraph follows the full skill.
- **thesis-to-paper orchestrator.** [thesis-to-paper](agents/thesis-to-paper.md) integrates a thesis and its conference papers into one journal manuscript through a 12-task pipeline (pandoc reference conversion into a read-only `reference_latex/`, a figure pipeline, a content-delta matrix measured against the published baseline, then `/litreview`, `scientific-writing`, `/bibclean`, `/submitcheck`, and `/auditpaper`). Because it runs as a top-level workflow, it executes those deliberation-dependent pipelines INLINE (a subagent cannot reliably spawn another), including their sanctioned pauses and exit checklists. It survives usage limits via a `PROGRESS.md` + plan-doc checkpoint protocol and journals to Obsidian (global CLAUDE.md Case 1). Invoked by name.
- **paper2talk / talk-builder — the deliverable after acceptance.** [talk-builder](agents/talk-builder.md) is the one academic agent whose input is an accepted paper rather than a draft, so it consumes none of the audit skills. Its pipeline is fixed by [skills/paper2talk/SKILL.md](skills/paper2talk/SKILL.md): six opening questions as the first two actions (audience, duration, output target, aspect ratio, PDF format, deck ending), an echoed build contract, one `talk_model.json`, then a renderer chosen by the target — `talk_pptx.py`, which opens the lab gabarit (`gabarit_these_maitrise_DSA_UQAC/src/slides/Gabarit169.pptx` for 16:9, `Gabarit43.pptx` for 4:3 and for an A4 handout) and adds slides on ITS eighteen named layouts rather than imitating them, `beamer_skeleton.tex.j2` on the `main.tex` theme in the same folder, or a self-contained `web_skeleton.html.j2` (`assets/deck_skeleton.js` remains the pptxgenjs fallback when there is no gabarit at all). The model exists so that the action titles, the numbers and the speaker notes are written once instead of three times; a renderer that cannot draw a block raises rather than dropping it. Three rules are mechanical rather than advisory: the cadence formula `n_content = floor(minutes - 0.5*(title+thanks) - 0.33*dividers)`, the 130 wpm budget aimed at `(minutes - 1.5) x 130`, and the audience font floor (16 / 16 / 20 pt) that replaces the reference skills' bullet cap. On Windows the render loop is PowerPoint COM `SaveAs(..., 32)` then `pdftoppm`, because the `document-skills` `soffice.py` wrapper assumes a POSIX socket and fails with `AF_UNIX`.
- **Local-delegation agents.** [local-writer](agents/local-writer.md) and [local-coder](agents/local-coder.md) each run on a Haiku wrapper whose `model:`, `tools:`, and `skills:` live in YAML frontmatter (Claude Code honours them; `install.ps1` reads only `name`/`description`, so the extra keys are ignored by the mirror generation). Their sole cloud cost is the wrapper framing the task; the heavy generation runs on the local Ollama model via the Bash bridge. They are consumed by the [loop-engineer](skills/loop-engineer) skill (Layer 5). `local-writer` never authors LaTeX prose — `%` comments only — so LaTeX authoring stays with [latex-writer](agents/latex-writer.md) on the latest cloud model. `local-writer` is also the keeper of BOTH memories, which is the part most easily missed: the Obsidian vault holds what was LEARNED across every project, and the graphify knowledge graph in `graphify-out/` holds what this repository's code IS right now. A question about this code goes to the graph first (`query`, `path`, `explain` are deterministic traversals and cost no model at all), a question about a failure mode, a misbehaving tool or a past decision goes to the vault first, and many tasks want both in that order. Neither is touched by hand: consulting or refreshing the graph outside `local-writer` is the same breach as reading the vault outside it, the graph is refreshed by writing the file and then pointing `graphify update <path>` at it rather than by editing `graph.json`, and the one thing a session may read directly is the graph's own METADATA, through the read-only `scripts/audit/check-graph-health.ps1` (contents, coverage, staleness by modification time; exit 0 where a project has no graph at all).
- **opt-local-vram-llm.** The [opt-local-vram-llm](skills/opt-local-vram-llm) skill tunes a base
  Ollama tag for the machine's own GPU before it is ever handed to `local-writer` or
  `local-coder`: `vram_probe.py` reads the manifest and the daemon's current settings read-only,
  `vram_modelfile.py` renders the tuned Modelfile, `vram_daemon.py` owns the
  `OLLAMA_KV_CACHE_TYPE` axis (a daemon-wide variable read only at start, so each swept value
  costs a restart, verified from `server.log` and reverted on failure), and
  `vram_optimizer.py` drives the search and calls `optimize_ollama.evaluate_rung`, imported
  from [loop-engineer](skills/loop-engineer) rather than reimplemented, so the two skills never
  measure a rung two different ways. It declares the tuned tag a role candidate in
  `local-models.json` and stops there; qualification stays a separate, deliberate step run
  through `model_resolver.py --qualify`. A second, optional method lives in its `scripts/engine/`:
  engines faster than Ollama for a card with much memory. What belongs to one computer (engines,
  models, settings, results) sits outside the repository, in the folder named by `RT_ENGINE_HOME`.
  The link with the other skills is made of files only: the tab Models & Resolver of
  [rt-observe](skills/rt-observe) writes the choice there (`model_choice.py`), and
  [aider-setup](skills/aider-setup), [work-ugs-audit](skills/work-ugs-audit) and the bridge of
  [loop-engineer](skills/loop-engineer) read it when it exists, else keep their Ollama settings.
- **opt-local-stt-vram.** The [opt-local-stt-vram](skills/opt-local-stt-vram) skill is the same
  measure-then-stop discipline for the [rt-observe](skills/rt-observe) voice panel's
  speech-to-text engine. `stt_bench.py` runs each named model in its own child process beside
  the resident writer-role LLM (a candidate measured after another in one process inherits its
  reserved CUDA memory), `gpu_memory.py` reads the per-process WDDM counters for both processes
  (the only source that can say the LLM, not the new model, was pushed out of VRAM), and
  `stt_score.py` scores word error against the operator's own reference words and speed against
  the panel's live refresh budget, gating out a model that demotes too much of the LLM. Engines
  are adapters declared as data (`faster-whisper`, plus a `nemo` seam that refuses until it is
  implemented). It prints the two `observe-config.json` keys to change and never changes them; the dashboard can
  write the choice of one computer in `.claude/local-voice-stt.json`.
- **obsidian-cli.** The skill behind every vault touch in Layer 5's knowledge-capture loop: it names the allowed read command surface (`read`, `search`, `files`, `folders`, `property:read`/`property:set`, `tasks`, `links`, `tags`, `move`, `rename`) and the outbox as the single write path, and forbids `create`/`append`/`prepend` (with `eval`, `dev:*`, `plugin:install`, `theme:install`, `sync*` except read-only `sync:history`) for a measured reason: the write fails on the whole JSON header size, not the content, between a 3850-byte header that passes and a 4343-byte one that does not (4096, a Windows named-pipe buffer, falls between the two), the CLI exits 0 on that failure too, and `create` on an existing file writes a numbered duplicate instead of failing. `scripts/vault_consolidate.py` is the deterministic half of note consolidation (shared tags/`domaine`/term overlap, proposed links, no decisions); `--mode links` reports dead wiki-links read-only, and `--apply <map.json> --yes` is the one guarded exception to the outbox-only write rule, a dry-run-by-default, map-validated, single-pass rewrite of existing links that refuses any entry not shaped `[[...]]` and any path outside the vault, run only by `local-writer`. No dedicated agent or command; consumed by [local-writer](agents/local-writer.md) and [local-coder](agents/local-coder.md) wherever they touch the vault. Since 2026-08-28 the skill also carries the UNATTENDED path, `scripts/vault_daemon.py`: a raw, unrouted drop in `~/.claude/obsidian-outbox/raw/` is classified and drafted by the LOCAL model and filed by Python, so the cloud wrapper pushes knowledge rather than deciding where it goes, and what the model is not confident about is parked in `needs-review/` for the wrapper's full judgment. The filesystem is the queue, which keeps the skill free of any pip dependency; three separate mechanisms hold it together and are not interchangeable - a write lock so a file is never corrupted, a singleton lock admitting one daemon per machine (without it two daemons classify and draft every drop twice, which serializing the writes does not prevent), and an atomic claim by rename. Producers are unlimited, the consumer is one, because the card holds one resident model. Consolidation and graphify are drained in batch off the event path, since judging fifteen pairs inline would pin the GPU for about ten minutes per drop.
- **authoring-loop orchestrator.** [authoring-loop](agents/authoring-loop.md) is the ScholarEval-gated writing counterpart of the code loop (Layer 5, "Authoring loop"): it runs author (Fable 5) -> `scholar-evaluation` audit (Sonnet/Haiku) -> loop to `min_score`/`max_budget` -> memory via `local-writer`. Like [thesis-to-paper](agents/thesis-to-paper.md) it runs at the top level (inline execution of the authoring/audit pipelines) and keeps a `PROGRESS.md` + ledger; its budget is advisory unless wrapped in the loop-engineer SDK driver. Invoked by name.
- **pdf2md.** The [pdf2md](skills/pdf2md) skill is the input side of the auditors for a work that exists only as a PDF: no agent drives it, the operator runs `pdf2md.py` by stage. It drives mineru through its installed `mineru-kit` CLI (pinned versions, `pdf2md-pipeline.json`), cleans the running-header defect mineru leaves behind, and writes either the UQAC thesis layout (`--layout thesis`, the default: `main.md`, `content/` chapters, `assets/`) or one document for an article or a talk source (`--layout single`: `main.md`, `assets/bibliography.md`). Validation compares the output with an independent reader of the PDF (stages 7 and 7b). Repair (7d) and the local-vision correction loop (7e) work chapter by chapter and refuse a single layout. No auditor discovers the output on its own: [thesis-auditor](agents/thesis-auditor.md) resolves `src/main.tex` only, so the markdown is fed by hand.
- The non-academic agents in [agents/](agents) (analysis-engine, blazor-dev, cost-tester, flask-api, react-dev, security-auditor, word-to-latex) serve the CostEstimator software project and are out of scope for this diagram.

## Student report grading (work-ugs-audit)

The `/work-ugs-audit` command dispatches the `work-ugs-audit` agent, a cheap cloud wrapper that reads only the rubric and
the step ledger of the work folder and the driver's JSON lines, never a report. The driver `ugs_driver.py` runs the steps of
each report with local roles resolved by `model_resolver.py`, using the `language-review` table and the `figure-review`
criteria (scope `undergraduate`). The same `language-review` and `figure-review` serve the four research auditors (scope
`research`), which keep their LaTeX track-change markup.

```mermaid
flowchart LR
    cmd["/work-ugs-audit"] --> agent["work-ugs-audit agent<br/>reads rubric and ledger only"]
    agent --> driver["ugs_driver.py<br/>prepare · run · batch · status"]
    driver --> roles["local roles<br/>ugs-grader · ugs-auditor · ugs-vision"]
    driver --> lang["language-review<br/>correction table"]
    driver --> fig["figure-review<br/>scope undergraduate"]
    lang -.-> aud["research auditors<br/>scope research"]
    fig -.-> aud
```
