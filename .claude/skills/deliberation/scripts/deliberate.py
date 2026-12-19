# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-06-11

"""
deliberate.py — Deliberation panel (debate stage of the audit / research pipeline).

Runs a two-round debate between Gemini and a second reviewer over a question or a short draft,
then merges their critiques into a single ranked, consensus-tagged suggestion list for Claude to
arbitrate. The second reviewer is GitHub Copilot, with a local Ollama model (named at run time by model_resolver.py)
as the fallback when Copilot does not answer, chosen by --second-reviewer. The panel's answers are INPUTS to Claude's own
judgement: Claude decides which are relevant, which are off topic, and says why for each.
The script performs ONLY the model API calls; Consensus (MCP) and
Scopus.AI evidence are gathered by the calling agent and passed in via --evidence-file. The
script never calls Scopus, never scores, and never aborts the host pipeline.

See ../references/deliberation-protocol.md for the arbitration table, provenance markers, the
Scopus validation gate, and the deliberation-log format.

Output: a JSON envelope to stdout (or --out path). Diagnostics to stderr.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

# The two reviewer cores live in the sibling scopus skill; import them from there so the API
# clients stay single-sourced. parents[2] == .claude/skills, then scopus/scripts.
_SCOPUS_SCRIPTS = Path(__file__).resolve().parents[2] / "scopus" / "scripts"
if str(_SCOPUS_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCOPUS_SCRIPTS))

from reviewer_schema import error_object, expand_schema

try:
    from gemini_reviewer import (run_gemini, gemini_available, count_gemini_tokens,
                                 resolve_gemini_model)
except Exception:  # pragma: no cover - defensive: missing file/dep must not crash the panel
    run_gemini = None

    def resolve_gemini_model(preference: str = "pro") -> str:
        return "gemini-flash-latest"

    def gemini_available() -> bool:
        return False

    def count_gemini_tokens(prompt: str, model: str = "gemini-2.0-flash") -> int:
        return -1

try:
    from github_reviewer import run_copilot, copilot_available
    from copilot_providers import resolve_latest_model as resolve_copilot_model
except Exception:  # pragma: no cover
    run_copilot = None

    def copilot_available() -> bool:
        return False

    def resolve_copilot_model(publisher: str = "openai") -> tuple:
        return ("gpt-4o", "")


try:
    from ollama_reviewer import run_ollama, ollama_available, ollama_unavailable_reason, resolve_ollama_model
except ImportError as _ollama_import_error:
    # Only a missing module or dependency means "no local leg". Any other error raised while
    # importing is a defect and propagates, so a bug is not reported as an absent model (R8).
    # The cause is kept and shown wherever the leg is reported unavailable.
    run_ollama = None
    _OLLAMA_IMPORT_ERROR = str(_ollama_import_error)

    def ollama_available() -> bool:
        return False

    def ollama_unavailable_reason() -> str:
        return f"ollama_reviewer could not be imported: {_OLLAMA_IMPORT_ERROR}"

    def resolve_ollama_model(role=None) -> str:
        return ""


# The panel always has Gemini as its first voice; the SECOND voice is one of these. Each name is
# used verbatim as the envelope key, the merge source and the agreement prefix (R5: one table).
SECOND_REVIEWERS = ("copilot", "ollama")

_CONF_RANK = {"high": 3, "medium": 2, "low": 1}

_SCHEMA_HINTS = {
    "auditor": "A1, B2, C, E, N, general",
    "researcher": "a theme name, G1 (gap), H1 (hypothesis), references, general",
    "reviewer-response": "R1-2, R2-3, general (reviewer comment IDs)",
    "generic": "a section id or general",
}

_SCHEMA = """{
  "overall_assessment": "<2-3 sentence global critique>",
  "suggestions": [
    {
      "target_section": "<SECTION>",
      "type": "<text_improvement | reference_issue | coverage_gap | style | structure>",
      "suggestion": "<specific actionable text>",
      "confidence": "<high | medium | low>",
      "requires_scopus_validation": true or false
    }
  ]
}"""

_R2_EXTRA = """Also add a top-level array describing your stance on the other reviewer:
  "responses_to_other": [
    { "target_section": "<id>", "stance": "agree | disagree | partial", "reason": "<short>" }
  ]"""

# --- Compression (RTK / Caveman analogues) ---------------------------------------------------
# Caveman is prompt-injection only (no text transformer), so we port its terse directive into the
# reviewer prompt. Applies to free-text VALUES only — never to JSON keys or structure.
_TERSE_DIRECTIVE = (
    "Write every free-text value caveman-terse: drop articles, filler, hedging, pleasantries. "
    "Fragments OK. Keep technical terms exact. <=2 sentences per suggestion."
)

# Coded schema: short keys + 1-2 char enum codes cut output tokens (keys repeat per suggestion).
# Claude expands back to canonical form via _expand_schema before _merge, so the protocol markers
# and the rest of the pipeline are untouched.
_SCHEMA_CODED = """{
  "a": "<2-3 sentence global critique>",
  "x": [
    { "s": "<SECTION>", "t": "<ti|ri|cg|sy|sc>", "m": "<actionable text>",
      "c": "<h|m|l>", "v": true or false }
  ]
}
Legend: a=overall_assessment x=suggestions s=target_section t=type m=suggestion c=confidence
v=requires_scopus_validation. type: ti=text_improvement ri=reference_issue cg=coverage_gap
sy=style sc=structure. confidence: h=high m=medium l=low."""

_R2_EXTRA_CODED = """Also add a top-level array "r" (responses_to_other):
  "r": [ { "s": "<id>", "st": "<a|d|p>", "rs": "<short>" } ]
Legend: r=responses_to_other st=stance(a=agree d=disagree p=partial) rs=reason."""

# The expansion itself lives in reviewer_schema.py alongside the two reviewer cores, because
# both cores now run it on every response and importing it from here would make them import
# their own caller. This alias keeps the module-local name the panel and its tests use.
_expand_schema = expand_schema


# --- Input compression: format-aware strip, structural digest, evidence trim -----------------


_TAG_ATTRIBUTES = r"""(?:\s+[A-Za-z_:][\w:.-]*=(?:"[^"<>]*"|'[^'<>]*'|[^\s"'<>=]+))*"""
_strip_pattern_cache: dict = {}


def _markup_pattern() -> "re.Pattern":
    """Compiled pattern of the markup _strip_source removes: HTML comments and the tag names of
    deliberation-config.json's strip_markup_tags, with no attribute or name=value attributes.
    An inequality such as 'a<b and c>d' is never a tag."""
    if "pattern" not in _strip_pattern_cache:
        names, _ratio = load_strip_settings()
        alternatives = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
        _strip_pattern_cache["pattern"] = re.compile(
            r"<!--.*?-->|</?(?:" + alternatives + r")" + _TAG_ATTRIBUTES + r"\s*/?>",
            re.IGNORECASE | re.DOTALL)
    return _strip_pattern_cache["pattern"]


def _strip_source(draft: str) -> str:
    """RTK-analogue: drop format noise (LaTeX preamble/comments, markdown code fences, markup tags
    and HTML comments) while keeping prose, claims and every inequality. Returns the original
    draft if stripping empties it."""
    if not draft:
        return draft or ""
    text = draft
    if "\\begin{document}" in text:
        text = text.split("\\begin{document}", 1)[1]
    if "\\end{document}" in text:
        text = text.split("\\end{document}", 1)[0]
    text = "\n".join(re.sub(r"(?<!\\)%.*$", "", line) for line in text.splitlines())  # LaTeX comments
    text = re.sub(r"```.*?```", "", text, flags=re.DOTALL)                            # md code fences
    text = _markup_pattern().sub("", text)                                            # markup tags only
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)                                     # collapse blanks
    return text.strip() or draft


_SIGNAL_RE = re.compile(r"^([A-Z]\d|#|\[|-|\*|\\section|\\subsection|\\item|issue)", re.IGNORECASE)


def _digest_draft(draft: str) -> str:
    """Last-resort over-budget reduction: keep only signal lines (headings, ids, list items,
    issue/suggestion lines, label lines). Returns the original draft if nothing matches."""
    if not draft:
        return draft or ""
    keep = [
        s for s in (ln.strip() for ln in draft.splitlines())
        if s and (_SIGNAL_RE.match(s) or "suggestion" in s.lower() or s.endswith(":"))
    ]
    digest = "\n".join(keep)
    return digest if digest.strip() else draft


def _trim_evidence(evidence: str, max_items: int) -> str:
    """Cap the evidence blob to the top-K items and reduce each to title + first claim line,
    dropping abstracts/DOIs/URLs (the models are told not to cite specific papers anyway)."""
    if not evidence or not evidence.strip():
        return evidence or ""
    blocks = [b.strip() for b in re.split(r"\n\s*\n", evidence.strip()) if b.strip()]
    if len(blocks) <= 1:
        blocks = [ln.strip() for ln in evidence.strip().splitlines() if ln.strip()]
    kept = []
    for block in blocks[: max(1, max_items)]:
        lines = [ln for ln in block.splitlines() if ln.strip()]
        kept.append(" ".join(lines[:2]).strip())
    return "\n".join(kept)


def _token_count(text: str, model: str) -> int:
    """Token count via Gemini count_tokens, falling back to a chars/4 heuristic when unavailable."""
    n = count_gemini_tokens(text, model)
    return n if n >= 0 else max(1, len(text) // 4)


# --------------------------------------------------------------------------- prompts


def _round1_prompt(draft: str, topic: str, evidence: str, schema_hint: str,
                   terse: bool = True, coded: bool = True, max_suggestions: int = 10) -> str:
    schema = _SCHEMA_CODED if coded else _SCHEMA
    terse_line = (_TERSE_DIRECTIVE + "\n") if terse else ""
    return f"""Senior IEEE/Elsevier peer reviewer. Critique this near-final draft: weak suggestions,
missed issues, structural problems, coverage gaps. Do NOT invent paper references; flag the need
without naming a paper. Return at most {max_suggestions} suggestions, highest-severity first.
Respond ONLY with valid JSON.
{terse_line}
Topic: {topic or 'not specified'}

Evidence (unverified candidates from external literature engines; do not assert a specific paper
exists unless listed):
---
{evidence or 'none'}
---

Draft:
---
{draft}
---

JSON schema (target_section examples: {schema_hint}):
{schema}
"""


def _round2_prompt(
    topic: str, schema_hint: str, own_r1: dict, other_r1: dict, other_name: str,
    terse: bool = True, coded: bool = True, max_suggestions: int = 10,
    draft: str = "", evidence: str = "",
) -> str:
    schema = _SCHEMA_CODED if coded else _SCHEMA
    extra = _R2_EXTRA_CODED if coded else _R2_EXTRA
    terse_line = (_TERSE_DIRECTIVE + "\n") if terse else ""
    # Default round 2 is slim: the rebuttal needs the two critiques, not the whole draft again.
    body_draft = f"\nDraft:\n---\n{draft}\n---\n" if draft else ""
    body_ev = f"\nEvidence:\n---\n{evidence}\n---\n" if evidence else ""
    return f"""Revise your peer review after seeing a second reviewer's critique.
{terse_line}
Topic: {topic or 'not specified'}
{body_draft}{body_ev}
Your first-round critique (JSON):
{json.dumps(own_r1, ensure_ascii=False)}

Other reviewer ({other_name}) critique (JSON):
{json.dumps(other_r1, ensure_ascii=False)}

For each point: keep, withdraw, or strengthen it given the other reviewer and the evidence. Where
you disagree, say so with a reason. Return at most {max_suggestions} suggestions. Respond ONLY with
valid JSON (target_section examples: {schema_hint}).
{schema}

{extra}
"""


# --------------------------------------------------------------------------- merge


def _norm(value: str) -> str:
    return (value or "").strip().lower()


def _best_conf(a: str, b: str) -> str:
    ra, rb = _CONF_RANK.get(_norm(a), 2), _CONF_RANK.get(_norm(b), 2)
    if ra == rb:
        return (a or "medium")
    return a if ra > rb else b


def _disagreed_sections(final_obj: dict) -> set:
    out = set()
    for r in (final_obj or {}).get("responses_to_other", []) or []:
        if isinstance(r, dict) and _norm(r.get("stance")) == "disagree":
            out.add(_norm(r.get("target_section")))
    return out


def _collect(final_obj: dict) -> list:
    return [s for s in (final_obj or {}).get("suggestions", []) or [] if isinstance(s, dict)]


def _mk_item(gs: dict, cs: dict, sources: list, agreement: str, confidence: str,
             second: str = "copilot") -> dict:
    primary = gs or cs or {}
    item = {
        "rank": 0,
        "target_section": (primary.get("target_section") or "").strip(),
        "type": (primary.get("type") or "").strip(),
        "suggestion": (primary.get("suggestion") or "").strip(),
        "confidence": (confidence or "medium"),
        "requires_scopus_validation": bool(primary.get("requires_scopus_validation", False)),
        "agreement": agreement,
        "sources": sources,
        "conflict_notes": None,
    }
    if agreement == "conflict":
        notes = []
        if gs:
            notes.append("gemini: " + (gs.get("suggestion") or "").strip())
        if cs:
            notes.append(f"{second}: " + (cs.get("suggestion") or "").strip())
        item["conflict_notes"] = " | ".join(notes)
    return item


def _tier(item: dict) -> int:
    agreement, conf = item["agreement"], _norm(item["confidence"])
    if agreement == "consensus":
        return 0
    single = agreement.endswith("_only")
    if single and conf == "high":
        return 1
    if agreement == "conflict":
        return 2
    if single and conf == "medium":
        return 3
    return 4


def _merge(gem_final: dict, cop_final: dict, second: str = "copilot") -> list:
    """
    --------------------------------------------------------------------------
    Purpose:
        Pair the two models' final suggestions by (target_section, type), tag each
        merged item with an agreement value (consensus | conflict | gemini_only |
        copilot_only), and rank the list per the protocol tiers.

    Inputs:
        gem_final (dict): Gemini's final-round critique (or None).
        cop_final (dict): Copilot's final-round critique (or None).

    Outputs:
        merged (list): ranked merged suggestion dicts (see _mk_item).
    --------------------------------------------------------------------------
    """
    gem_sugs, cop_sugs = _collect(gem_final), _collect(cop_final)
    disagreed = _disagreed_sections(gem_final) | _disagreed_sections(cop_final)

    def key(s: dict) -> tuple:
        return (_norm(s.get("target_section")), _norm(s.get("type")))

    cop_index: dict = {}
    for i, s in enumerate(cop_sugs):
        cop_index.setdefault(key(s), []).append(i)

    used_cop: set = set()
    merged: list = []

    for gs in gem_sugs:
        match_idx = next((i for i in cop_index.get(key(gs), []) if i not in used_cop), None)
        if match_idx is not None:
            used_cop.add(match_idx)
            cs = cop_sugs[match_idx]
            agreement = "conflict" if key(gs)[0] in disagreed else "consensus"
            conf = _best_conf(gs.get("confidence"), cs.get("confidence"))
            merged.append(_mk_item(gs, cs, ["gemini", second], agreement, conf, second))
        else:
            merged.append(_mk_item(gs, None, ["gemini"], "gemini_only", gs.get("confidence"), second))

    for i, cs in enumerate(cop_sugs):
        if i not in used_cop:
            merged.append(_mk_item(None, cs, [second], f"{second}_only", cs.get("confidence"), second))

    merged.sort(key=_tier)  # stable sort preserves original order within a tier
    for idx, item in enumerate(merged):
        item["rank"] = idx + 1
        # A stable id so the Deliberation Log can account for EVERY item (none silently dropped).
        item["id"] = f"M{idx + 1}"
    return merged


# --------------------------------------------------------------------------- orchestration


def _safe_call(fn, *args):
    """Call a reviewer core; return (result_dict_or_None, error_or_None). Never raises. The
    exception object is returned rather than its text so the caller can read the `raw`
    attribute a parse failure carries."""
    try:
        return fn(*args), None
    except Exception as exc:  # ReviewerError or any API/runtime failure
        return None, exc


def _failure_log(err) -> dict:
    """Schema-shaped record of a failed leg, carrying the model's unparsable text under `_raw`
    when there was one. A panel that silently drops a critique reads as agreement, which is
    worse than a panel that says the critique could not be read."""
    return error_object(str(err), getattr(err, "raw", "") or "")


def _synthesis(merged: list) -> str:
    total = len(merged)
    cons = sum(1 for m in merged if m["agreement"] == "consensus")
    conflict = sum(1 for m in merged if m["agreement"] == "conflict")
    single = total - cons - conflict
    return (f"Panel produced {total} merged suggestions: {cons} consensus, "
            f"{single} single-model, {conflict} conflict.")


def _fit_round1_prompt(draft: str, topic: str, evidence: str, schema_hint: str, model: str,
                       max_input_tokens: int, max_evidence_items: int, terse: bool, coded: bool,
                       max_suggestions: int, report_tokens: bool, trace: dict | None = None) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the shared round-1 prompt and progressively trim it under a token
        budget: strip source noise, cap evidence, then (only if still over)
        squeeze evidence harder and digest the draft. The prompt is identical for
        every reviewer, so budgeting it once covers them all.

    Details:
        Every reduction that touches the CONTEXT the reviewers receive is
        recorded in `trace` so the caller can say so: a reviewer given a
        digested draft answers a different question from the one asked, and
        that must never happen without a trace.

    Inputs:
        draft, topic, evidence, schema_hint (str): prompt parts.
        model (str): Gemini model id used for count_tokens.
        max_input_tokens (int): budget ceiling.
        max_evidence_items (int): evidence cap.
        terse, coded (bool) / max_suggestions (int): compression knobs.
        report_tokens (bool): print a raw-vs-compressed reduction to stderr.
        trace (dict | None): filled with draft_chars_in/out, evidence_chars_in/out,
            evidence_squeezed, draft_digested, prompt_tokens, budget.

    Outputs:
        prompt (str): the trimmed round-1 prompt.
    --------------------------------------------------------------------------
    """
    if report_tokens:
        raw = _round1_prompt(draft, topic, evidence, schema_hint,
                             terse=False, coded=False, max_suggestions=max_suggestions)
        raw_n = _token_count(raw, model)

    draft_eff = _strip_source(draft)
    evidence_eff = _trim_evidence(evidence, max_evidence_items)

    def build(d, e):
        return _round1_prompt(d, topic, e, schema_hint,
                              terse=terse, coded=coded, max_suggestions=max_suggestions)

    stripped_chars = len(draft_eff or "")   # size after format cleaning, before any digest
    squeezed = digested = False
    prompt = build(draft_eff, evidence_eff)
    if _token_count(prompt, model) > max_input_tokens:           # 1) squeeze evidence to top-3
        evidence_eff = _trim_evidence(evidence, min(3, max_evidence_items))
        squeezed = True
        prompt = build(draft_eff, evidence_eff)
    if _token_count(prompt, model) > max_input_tokens:           # 2) digest the draft
        draft_eff = _digest_draft(draft_eff)
        digested = True
        prompt = build(draft_eff, evidence_eff)

    if trace is not None:
        trace.update({
            "draft_chars_in": len(draft or ""), "draft_chars_out": len(draft_eff or ""),
            "draft_chars_stripped": stripped_chars,
            "evidence_chars_in": len(evidence or ""), "evidence_chars_out": len(evidence_eff or ""),
            "evidence_squeezed": squeezed, "draft_digested": digested,
            "prompt_tokens": _token_count(prompt, model), "budget": max_input_tokens,
        })
    if report_tokens:
        final_n = _token_count(prompt, model)
        pct = round(100 * (raw_n - final_n) / raw_n) if raw_n > 0 else 0
        print(f"TOKENS: raw~{raw_n} compressed~{final_n} (-{pct}%)", file=sys.stderr)
    return prompt


def _context_warnings(topic: str, evidence: str, context: dict) -> list:
    """
    --------------------------------------------------------------------------
    Purpose:
        Say, in words, every way the context the reviewers receive is thinner
        than what the caller supplied or than a valid answer needs. Nothing is
        refused here: the arbitrating agent decides, but it is told.

    Inputs:
        topic (str): the --topic text.
        evidence (str): the evidence blob.
        context (dict): the trace filled by _fit_round1_prompt.

    Outputs:
        list[str]: one sentence per finding (empty when the context is intact).
    --------------------------------------------------------------------------
    """
    findings = []
    size_in = context.get("draft_chars_in") or 0
    size_clean = context.get("draft_chars_stripped")
    if size_in and size_clean is not None:
        _tags, warn_ratio = load_strip_settings()
        if (size_in - size_clean) / size_in > warn_ratio:
            findings.append(
                f"format cleaning removed {size_in - size_clean} of {size_in} draft characters "
                f"({size_in} to {size_clean}; preamble, comments, code fences or markup tags): "
                "check that nothing the reviewers need was dropped, or submit plain text.")
    if context.get("draft_digested"):
        findings.append(
            f"the draft was DIGESTED to its signal lines ({context['draft_chars_in']} to {context['draft_chars_out']} characters) "
            f"to fit {context['budget']} tokens: the reviewers did not see the full text. Submit a smaller object with its "
            "full context, or raise --max-input-tokens.")
    if context.get("evidence_squeezed"):
        findings.append("the evidence was cut to its top 3 items to fit the budget.")
    if not (topic or "").strip():
        findings.append("no --topic was given: the reviewers know only the draft's own words.")
    if not (evidence or "").strip():
        findings.append("no evidence was given: the reviewers cannot ground their opinion in the literature.")
    return findings


def deliberate(draft: str, topic: str, evidence: str, rounds: int,
               gemini_model: str, copilot_model: str, temperature: float,
               plan_schema: str, *,
               max_input_tokens: int = 12000, max_output_tokens: int = 4096,
               max_suggestions: int = 10, max_evidence_items: int = 6,
               round2_include_draft: bool = False, terse: bool = True,
               coded_schema: bool = True, report_tokens: bool = False,
               second: str = "copilot", fallback: str | None = None,
               ollama_model: str = "auto") -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Run the two-round debate between Gemini and a second reviewer (GitHub
        Copilot, or a local Ollama model) and merge the result. Degrades
        gracefully: a missing key or failing model is marked unavailable and the
        survivor still deliberates; both missing yields an empty no-op envelope.

    Details:
        The second reviewer is tried first; when `fallback` is given and the
        second reviewer is unavailable or fails its round-1 call, the fallback
        is tried at that moment (Copilot refusing a personal token fails at the
        call, not at the availability check). The reviewer that answered names
        the envelope keys, the merge sources and the agreement values; the one
        that did not is listed as unavailable and its failure is kept under
        `fallback`.

    Inputs:
        draft (str): the question or near-final draft to critique.
        topic (str): topic context for the reviewers.
        evidence (str): orchestrator-gathered evidence blob (may be "").
        rounds (int): 1 (independent only) or 2 (with rebuttal).
        gemini_model / copilot_model (str): model ids.
        temperature (float): sampling temperature.
        plan_schema (str): selects the target_section example vocabulary.
        max_input_tokens / max_output_tokens (int): per-call budget caps.
        max_suggestions (int): cap on suggestions requested per model.
        max_evidence_items (int): cap on evidence items sent.
        round2_include_draft (bool): re-send draft+evidence in round 2 (default off
            keeps round 2 slim - the rebuttal only needs the two critiques).
        terse (bool): inject the caveman terse directive into the prompts.
        coded_schema (bool): use short-key/coded-enum schema, expanded after parse.
        report_tokens (bool): print a raw-vs-compressed token reduction to stderr.
        second (str): the first-choice second reviewer, one of SECOND_REVIEWERS.
        fallback (str | None): the reviewer tried when `second` does not answer,
            one of SECOND_REVIEWERS, or None for no fallback.
        ollama_model (str): a tag, or "auto" to let model_resolver.py name the
            local model at run time (never named in code).

    Outputs:
        envelope (dict): the deliberation result (see module docstring / protocol).

    Raises:
        ValueError: second or fallback is not one of SECOND_REVIEWERS.
    --------------------------------------------------------------------------
    """
    if second not in SECOND_REVIEWERS or (fallback is not None and fallback not in SECOND_REVIEWERS):
        raise ValueError(f"second and fallback must be one of {SECOND_REVIEWERS}, not {second!r} and {fallback!r}")
    candidates = [second] + ([fallback] if fallback and fallback != second else [])
    schema_hint = _SCHEMA_HINTS.get(plan_schema, _SCHEMA_HINTS["generic"])

    # Every leg resolves 'auto' at run time, from its own source: Gemini via ListModels, GitHub
    # via the provider chain in copilot_providers.py, the local model via model_resolver.py. A
    # hardcoded default is what retired the Gemini leg (gemini-2.0-flash, 404 NOT_FOUND) and what
    # froze the GitHub leg on gpt-4o long after newer models shipped. Resolving here, not only
    # inside the cores, keeps token counting and the envelope log on the same concrete ids.
    if gemini_model in ("", "auto", None):
        gemini_model = resolve_gemini_model()

    setups: dict = {}

    def get_setup(name: str) -> dict:
        """Readiness and concrete model of one candidate, computed once and only when reached:
        a fallback that is never needed is never probed (no `ollama list`, no resolver call)."""
        if name in setups:
            return setups[name]
        if name == "copilot":
            model, source = copilot_model, ""
            if copilot_model in ("", "auto", None):
                model, source = resolve_copilot_model()
            setups[name] = {"ready": copilot_available() and run_copilot is not None, "model": model, "provider": source}
        else:
            ready = ollama_available() and run_ollama is not None
            model = ollama_model
            if ready and ollama_model in ("", "auto", None):
                model = resolve_ollama_model()
            setups[name] = {"ready": ready, "model": model, "provider": ""}
        return setups[name]

    reasons: dict = {}

    def _unavailable_reason(name: str) -> str:
        """Why a second-reviewer candidate is not ready, as a sentence."""
        if name == "copilot":
            return "no Copilot credentials or the Copilot core could not be imported"
        if "ollama" not in reasons:  # asked once per panel and reused for every later mention
            reasons["ollama"] = ollama_unavailable_reason() or "the local reviewer reported itself unavailable"
        return reasons["ollama"]

    gem_ready = gemini_available() and run_gemini is not None
    envelope = {
        "mode": "deliberation",
        "topic": topic,
        "rounds_executed": 0,
        "second_reviewer": candidates[0],
        "reviewers_available": [],
        "reviewers_unavailable": [],
        "unavailable_markers": [],
        # The concrete ids that ran, so a log shows which models produced the critique instead
        # of leaving 'auto' to be guessed at afterwards.
        "models": {},
        "overall_assessment": "",
        "round1": {"gemini": None, candidates[0]: None},
        "round2": {"gemini": None, candidates[0]: None},
        "merged": [],
    }

    def fill_models(name: str) -> None:
        envelope["models"] = {"gemini": gemini_model, name: get_setup(name)["model"]}
        if name == "copilot":
            envelope["models"]["copilot_provider"] = get_setup(name)["provider"]

    fill_models(candidates[0])
    if not gem_ready and not any(get_setup(n)["ready"] for n in candidates):
        envelope["reviewers_unavailable"] = ["gemini", *candidates]
        envelope["unavailable_markers"] = ["[REVIEWER UNAVAILABLE: Gemini]"] + [
            f"[REVIEWER UNAVAILABLE: {name.capitalize()}]" for name in candidates]
        envelope["overall_assessment"] = "Deliberation skipped - no reviewer credentials available."
        return envelope

    unavailable_markers = [] if gem_ready else ["[REVIEWER UNAVAILABLE: Gemini]"]

    context = {}
    r1_prompt = _fit_round1_prompt(draft, topic, evidence, schema_hint, gemini_model, max_input_tokens,
                                   max_evidence_items, terse, coded_schema, max_suggestions, report_tokens, context)
    context["warnings"] = _context_warnings(topic, evidence, context)
    for warning in context["warnings"]:
        print(f"WARN: {warning}", file=sys.stderr)
    envelope["context"] = context
    gem_r1 = gem_r1_log = None
    if gem_ready:
        gem_r1, err = _safe_call(run_gemini, r1_prompt, gemini_model, temperature, max_output_tokens)
        if gem_r1 is None:
            gem_ready = False
            unavailable_markers.append("[REVIEWER UNAVAILABLE: Gemini]")
            gem_r1_log = _failure_log(err)
            print(f"WARN: Gemini round 1 failed: {err}", file=sys.stderr)
        else:
            gem_r1 = gem_r1_log = _expand_schema(gem_r1)

    # The second reviewer: first candidate that is ready AND answers. A candidate that fails keeps
    # its log so a panel that lost a voice says so instead of looking like agreement.
    cop_r1 = cop_r1_log = None
    chosen = None
    failures: dict = {}
    for name in candidates:
        label = name.capitalize()
        if not get_setup(name)["ready"]:
            # The cause is kept, not just the fact: "unavailable" alone cannot tell an absent
            # model from a refusing daemon or a broken import.
            reason = _unavailable_reason(name)
            failures[name] = {"overall_assessment": "", "suggestions": [], "_error": "unavailable", "_reason": reason}
            unavailable_markers.append(f"[REVIEWER UNAVAILABLE: {label}]")
            print(f"WARN: {label} is unavailable: {reason}", file=sys.stderr)
            continue
        # Every reviewer gets the SAME prompt, context intact. The local fallback has a smaller
        # window, and when the prompt does not fit it refuses with the numbers (run_ollama) instead
        # of receiving a digest: a reviewer given less context answers a different question.
        run_this = run_copilot if name == "copilot" else run_ollama
        result, err = _safe_call(run_this, r1_prompt, get_setup(name)["model"], temperature, max_output_tokens)
        if result is None:
            failures[name] = _failure_log(err)
            unavailable_markers.append(f"[REVIEWER UNAVAILABLE: {label}]")
            print(f"WARN: {label} round 1 failed: {err}", file=sys.stderr)
            continue
        cop_r1 = cop_r1_log = _expand_schema(result)
        chosen = name
        break

    second = chosen or candidates[0]
    second_label = second.capitalize()
    run_second = run_copilot if second == "copilot" else run_ollama
    second_model = get_setup(second)["model"]
    if chosen is None:
        cop_r1_log = failures.get(second)
    envelope["second_reviewer"] = second
    fill_models(second)
    envelope["round1"] = {"gemini": gem_r1_log, second: cop_r1_log}
    envelope["round2"] = {"gemini": None, second: None}
    if chosen is not None and chosen != candidates[0]:
        envelope["fallback"] = {"from": candidates[0], "to": chosen, "reason": failures[candidates[0]].get("_error", ""),
                                "detail": failures[candidates[0]].get("_reason", ""),
                                "log": failures[candidates[0]]}

    gem_r2 = cop_r2 = None
    gem_r2_log = cop_r2_log = None
    if rounds >= 2:
        empty = {"overall_assessment": "(other reviewer unavailable)", "suggestions": []}
        # Slim round 2 by default: send the two critiques only, not the draft again.
        r2_draft = _strip_source(draft) if round2_include_draft else ""
        r2_ev = _trim_evidence(evidence, max_evidence_items) if round2_include_draft else ""
        if gem_r1 is not None:
            p = _round2_prompt(topic, schema_hint, gem_r1, cop_r1 or empty, second_label,
                               terse=terse, coded=coded_schema, max_suggestions=max_suggestions,
                               draft=r2_draft, evidence=r2_ev)
            gem_r2, err = _safe_call(run_gemini, p, gemini_model, temperature, max_output_tokens)
            if gem_r2 is None:
                gem_r2_log = _failure_log(err)
                print(f"WARN: Gemini round 2 failed, keeping round 1: {err}", file=sys.stderr)
            else:
                gem_r2 = gem_r2_log = _expand_schema(gem_r2)
        if cop_r1 is not None:
            p = _round2_prompt(topic, schema_hint, cop_r1, gem_r1 or empty, "Gemini",
                               terse=terse, coded=coded_schema, max_suggestions=max_suggestions,
                               draft=r2_draft, evidence=r2_ev)
            cop_r2, err = _safe_call(run_second, p, second_model, temperature, max_output_tokens)
            if cop_r2 is None:
                cop_r2_log = _failure_log(err)
                print(f"WARN: {second_label} round 2 failed, keeping round 1: {err}", file=sys.stderr)
            else:
                cop_r2 = cop_r2_log = _expand_schema(cop_r2)

    envelope["round2"] = {"gemini": gem_r2_log, second: cop_r2_log}
    envelope["rounds_executed"] = 2 if (rounds >= 2 and (gem_r2 or cop_r2)) else 1

    gem_final = gem_r2 or gem_r1
    cop_final = cop_r2 or cop_r1
    envelope["merged"] = _merge(gem_final, cop_final, second)

    envelope["reviewers_available"] = (["gemini"] if gem_ready else []) + ([chosen] if chosen else [])
    envelope["reviewers_unavailable"] = (["gemini"] if not gem_ready else []) + [n for n in candidates if n != chosen]
    # Deduplicate markers while preserving order.
    envelope["unavailable_markers"] = list(dict.fromkeys(unavailable_markers))
    envelope["overall_assessment"] = _synthesis(envelope["merged"])
    return envelope


# --------------------------------------------------------------------------- CLI


CONFIG_PATH = Path(__file__).resolve().parent / "deliberation-config.json"


def load_second_reviewer_order(path: Path | None = None) -> list:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the preference order of the second reviewer from
        deliberation-config.json (R0: not a literal in the code).

    Inputs:
        path (Path | None): the file, defaulting to the one beside this module.

    Outputs:
        list[str]: reviewer names from SECOND_REVIEWERS, in order of preference.

    Raises:
        ValueError: the file is missing or unreadable, lacks the key, or names
            a reviewer outside SECOND_REVIEWERS (the message names the file and
            the key, R3).
    --------------------------------------------------------------------------
    """
    target = path or CONFIG_PATH
    try:
        order = json.loads(target.read_text(encoding="utf-8"))["second_reviewer_order"]["value"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"{target} must hold second_reviewer_order.value: {exc}") from exc
    unknown = [name for name in order if name not in SECOND_REVIEWERS]
    if not order or unknown:
        raise ValueError(f"{target}: second_reviewer_order holds {unknown or 'nothing'}; allowed: {SECOND_REVIEWERS}")
    return list(order)


def load_strip_settings(path: Path | None = None) -> tuple:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the cleaning settings from deliberation-config.json (R0): the
        markup tag names _strip_source may remove and the share of removed
        characters above which the envelope warns.

    Inputs:
        path (Path | None): the file, defaulting to the one beside this module.

    Outputs:
        tuple[list[str], float]: (tag names, warning ratio in (0, 1)).

    Raises:
        ValueError: the file is missing or unreadable, lacks strip_markup_tags
            or strip_loss_warn_ratio, or holds an empty list or a ratio outside
            (0, 1) (the message names the file and the key, R3).
    --------------------------------------------------------------------------
    """
    target = path or CONFIG_PATH
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        names = data["strip_markup_tags"]["value"]
        ratio = float(data["strip_loss_warn_ratio"]["value"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"{target} must hold strip_markup_tags.value and strip_loss_warn_ratio.value: {exc}") from exc
    if not names or not all(isinstance(n, str) and n.isalnum() for n in names):
        raise ValueError(f"{target}: strip_markup_tags.value must be a non-empty list of tag names")
    if not 0 < ratio < 1:
        raise ValueError(f"{target}: strip_loss_warn_ratio.value must lie between 0 and 1, got {ratio}")
    return list(names), ratio


def pick_second_reviewer(requested: str, order: list) -> tuple:
    """
    --------------------------------------------------------------------------
    Purpose:
        Turn --second-reviewer into (second reviewer, fallback). An explicit
        name is honoured as given with NO fallback (the panel then reports it
        unavailable rather than silently using the other). "auto" takes the
        first of `order` as the second reviewer and the next one as the
        fallback: whether the first answers is only known when it is called,
        so deliberate() decides at that moment, not here.

    Inputs:
        requested (str): "auto" or one of SECOND_REVIEWERS.
        order (list[str]): preference order from load_second_reviewer_order.

    Outputs:
        tuple[str, str | None]: (second, fallback).
    --------------------------------------------------------------------------
    """
    if requested != "auto":
        return requested, None
    return order[0], (order[1] if len(order) > 1 else None)


def _read_evidence(args) -> str:
    if args.evidence_file:
        try:
            return Path(args.evidence_file).read_text(encoding="utf-8")
        except OSError as exc:
            print(f"ERROR: cannot read --evidence-file: {exc}", file=sys.stderr)
            sys.exit(1)
    return args.evidence_context or ""


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # JSON may carry non-ASCII from the models

    parser = argparse.ArgumentParser(
        description="Two-round Gemini<->Copilot deliberation panel for the academic agents")
    parser.add_argument("draft", nargs="?", default=None, help="Draft text (or use --stdin)")
    parser.add_argument("--stdin", action="store_true", help="Read the draft from stdin")
    parser.add_argument("--topic", default="", help="Topic context for the reviewers")
    parser.add_argument("--evidence-file", default=None,
                        help="Path to the orchestrator evidence blob (Consensus / Scopus.AI)")
    parser.add_argument("--evidence-context", default=None,
                        help="Inline evidence blob (prefer --evidence-file for large text)")
    parser.add_argument("--rounds", type=int, default=2, help="1 (independent) or 2 (debate)")
    parser.add_argument("--gemini-model", default="auto",
                    help="Gemini model id, or 'auto' (default) to resolve the most "
                         "recent PRO model via ListModels at run time")
    parser.add_argument("--copilot-model", default="auto",
                        help="GitHub model id, or 'auto' (default) to resolve the newest entry "
                             "of the first answering provider catalog at run time")
    parser.add_argument("--second-reviewer", default="auto", choices=["auto", *SECOND_REVIEWERS],
                        help="Second voice beside Gemini: 'auto' (default) uses deliberation-config.json's "
                             "order, GitHub Copilot first and the local model as the fallback when "
                             "Copilot does not answer; 'copilot' or 'ollama' forces one, with no fallback")
    parser.add_argument("--ollama-model", default="auto",
                        help="Ollama tag, or 'auto' (default) to let model_resolver.py name the local "
                             "model at run time, as for local-writer and local-coder")
    parser.add_argument("--temperature", type=float, default=0.3)
    parser.add_argument("--plan-schema", default="generic",
                        choices=["auditor", "researcher", "reviewer-response", "generic"])
    parser.add_argument("--out", default="-", help="Output path, or '-' for stdout")
    # Token budget (free-tier safe defaults)
    parser.add_argument("--max-input-tokens", type=int, default=12000,
                        help="Trim the prompt below this many tokens")
    parser.add_argument("--max-output-tokens", type=int, default=4096,
                        help="Hard cap on each model's response")
    parser.add_argument("--max-suggestions", type=int, default=10,
                        help="Cap on suggestions requested per model")
    parser.add_argument("--max-evidence-items", type=int, default=6,
                        help="Cap on evidence items sent")
    parser.add_argument("--round2-include-draft", action="store_true",
                        help="Re-send draft+evidence in round 2 (default: slim, critiques only)")
    # Compression (RTK / Caveman analogues), all on by default
    parser.add_argument("--terse", dest="terse", action="store_true", default=True,
                        help="Caveman terse directive on output values (default on)")
    parser.add_argument("--no-terse", dest="terse", action="store_false")
    parser.add_argument("--coded-schema", dest="coded_schema", action="store_true", default=True,
                        help="Short-key/coded-enum schema, expanded after parse (default on)")
    parser.add_argument("--no-coded-schema", dest="coded_schema", action="store_false")
    parser.add_argument("--report-tokens", action="store_true",
                        help="Print raw-vs-compressed token counts to stderr")
    args = parser.parse_args()

    if args.rounds not in (1, 2):
        print("ERROR: --rounds must be 1 or 2.", file=sys.stderr)
        sys.exit(1)

    if args.stdin:
        draft = sys.stdin.read().strip()
    elif args.draft:
        draft = args.draft.strip()
    else:
        parser.error("Provide draft text as an argument or use --stdin")

    if not draft:
        print("ERROR: Draft text is empty.", file=sys.stderr)
        sys.exit(1)

    evidence = _read_evidence(args)
    try:
        second, fallback = pick_second_reviewer(args.second_reviewer, load_second_reviewer_order())
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    envelope = deliberate(
        draft=draft, topic=args.topic, evidence=evidence, rounds=args.rounds,
        gemini_model=args.gemini_model, copilot_model=args.copilot_model,
        temperature=args.temperature, plan_schema=args.plan_schema,
        max_input_tokens=args.max_input_tokens, max_output_tokens=args.max_output_tokens,
        max_suggestions=args.max_suggestions, max_evidence_items=args.max_evidence_items,
        round2_include_draft=args.round2_include_draft, terse=args.terse,
        coded_schema=args.coded_schema, report_tokens=args.report_tokens,
        second=second, fallback=fallback, ollama_model=args.ollama_model,
    )

    out_text = json.dumps(envelope, ensure_ascii=False, indent=2)
    if args.out and args.out != "-":
        Path(args.out).write_text(out_text, encoding="utf-8")
    else:
        print(out_text)


if __name__ == "__main__":
    main()
