---
description: "Convert a PDF to UQAC-shaped markdown, maximum accuracy"
---

<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-10-10
-->


Thin wrapper over the `pdf2md` skill. Read `.claude/skills/pdf2md/SKILL.md`
first, then follow it exactly.

Option contract:

```
/pdf2md <pdf-path> -o <output-dir> [--tier flash|basic|standard|advanced]
                   [--port 30000] [--yes] [--layout thesis|single]
```

`run` is a DRY RUN without `--yes` (reports the bootstrap plan, launches
nothing; a failed bootstrap stops it, never launching the server or the
conversion). `--layout` (default `thesis`) decides what `postprocess`
writes: `thesis` is the UQAC multi-chapter layout below; `single` keeps
an article or a talk source as ONE `main.md` plus `assets/bibliography.md`
-- `repair`, `fix`, and `validate --vlm-check` all refuse a single layout
(exit 2), while `validate` and `--fidelity` accept it.

Procedure:

1. Parse `the file(s) or topic given after the command in the chat message (if none was given, use the file currently open in the editor)`. The PDF path and `-o/--output-dir` are both required;
   refuse to start without either, naming which one is missing.
2. Run bootstrap first, report-only, so the user sees what is missing
   before anything is installed or downloaded. Every `python` below is the
   interpreter of `.venv-pdf2md` in the main clone
   (`.venv-pdf2md\Scripts\python.exe`, built by `setup.ps1 -InstallPython`),
   never `.venv-skills`: bootstrap installs mineru into the interpreter that
   runs it, and mineru's gradio would pull `.venv-skills`' pillow back below
   13 (owner decision D9, 2026-10-22). If `.venv-pdf2md` is missing, stop and
   name `setup.ps1 -InstallPython`.
   ```bash
   python .claude/skills/pdf2md/scripts/pdf2md.py bootstrap --server-url http://127.0.0.1:<port>/v1
   ```
   If it reports missing packages, a missing model, or config issues, ask
   the user before passing `--yes` to apply them -- a model download can
   be several GB and the config rewrite discards any hand-written comments
   in `~/.mineru/config.yaml` (it regenerates the file; see
   `pdf2md_config.py`'s own docstring for why).
3. Run the full pipeline:
   ```bash
   python .claude/skills/pdf2md/scripts/pdf2md.py run <pdf-path> -o <output-dir> --tier advanced --yes --json
   ```
   This starts the VLM server and the conversion, both detached, and
   returns immediately with a PID and a log path -- it does NOT wait for
   the conversion to finish, which can take a long time at `--tier
   advanced` on a long document. Tell the user this up front.
4. Poll progress on request with:
   ```bash
   python .claude/skills/pdf2md/scripts/pdf2md.py convert status --log <convert_log> --json
   ```
   Report `routed_via_vlm_server` explicitly if it is `false` -- that
   means the config/server wiring regressed and the run is using the
   slow, warning-prone in-process engine instead of the fixed server.
5. Once `finished` is true, run the two remaining stages. `<output-dir>` IS
   the project's own `src/` (never nest an extra "src" segment under it).
   `postprocess` writes `<output-dir>/main.md` directly,
   `<output-dir>/content/frontmatter.md` plus one file per chapter (first
   chapter -> `Introduction.md`, last -> `Conclusion.md`, middle ones ->
   `chapitreN.md`), and `<output-dir>/assets/bibliography.md` when a
   bibliography is found. This does NOT make `thesis-auditor`'s own
   directory resolution auto-discover the output -- it looks for a real
   `src/main.tex` and reads LaTeX `\input{}`/`\include{}` macros only, with
   no markdown support at all; the layout is a human/manual-feed
   convenience. Feed `bibliography.md` to `refs` (its own report says
   `bibliography_path`):
   ```bash
   python .claude/skills/pdf2md/scripts/pdf2md.py postprocess <mineru's markdown output> -o <output-dir> --json
   python .claude/skills/pdf2md/scripts/pdf2md.py refs <output-dir>/assets/bibliography.md -o <output-dir>/assets/ref.md --json
   ```
6. Report: splice headings removed, chapter files written (and their
   Introduction/Conclusion/chapitreN names), reference count, and the known
   limits from SKILL.md (no real `.tex`, mixed French/English inside a
   chapter is normal for a thèse-par-articles).
7. On request, run `validate [--fidelity] [--vlm-check --vlm-check-model TAG]`
   to measure accuracy, `repair --yes` for mechanical fixes (images, lost
   headings, displaced paragraphs), and `fix --model TAG --yes` for a
   bounded local-vision correction loop over lost numbered equations. `fix`
   recovers ONLY lost equations by default; pass `--rewrite-formulas` to
   also let it rewrite a formula whose meaning may be wrong -- a measured
   run once changed the meaning of an already-correct formula, so this
   stays opt-in. All three refuse a `single` layout except `validate`
   without `--vlm-check`.

the file(s) or topic given after the command in the chat message (if none was given, use the file currently open in the editor)

