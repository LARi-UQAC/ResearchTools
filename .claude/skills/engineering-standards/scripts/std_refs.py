# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-10

"""
std_refs - turn the evidence records (docs/refs/<key>.json) and the model's verdicts
(normes.json) into BibTeX, a LaTeX table, and a check of the standards a report cites.

Subcommands:
    validate --refs DIR [--verdicts F]   records and verdicts well formed
    bib      --refs DIR --verdicts F --out normes.bib [--dry-run]
    render   --refs DIR --verdicts F --out generated/normes.tex [--previous OLD.json] [--dry-run]
    check    <report.tex> --refs DIR [--verdicts F] [--strict]

The verdicts file is written by the model, never by this script:
    {"language": "fr", "standards": [{"key": "csa2023z432", "verdict": "required",
      "justification": "..."}]}

render writes plain rows on a first creation. With --previous (the verdicts of the last
version) a row new since then is wrapped in \\added{} and a row that left its table in
\\deleted{} (changes package), for an improvement iteration.

Exit codes (R12): 0 done (check: no finding, or findings without --strict), 1 findings with
--strict or a validation error, 2 refusal (missing file, bad argument, missing config).
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import sys
from pathlib import Path
from typing import Any

from std_common import (ConfigError, check_key, configure_streams, load_config,
                        write_text_atomic)

_RECORD_KEYS = ("schema", "provider", "key", "designation", "base", "title", "year", "status",
                "edition_history", "preface_scope", "related", "url", "retrieved", "attempt")
VERDICTS = ("required", "not_required")


class RefsError(Exception):
    """A record or the verdicts file cannot be read."""


def load_records(refs_dir: str | Path) -> dict[str, dict[str, Any]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read every <key>.json evidence record of a folder.

    Inputs:
        refs_dir (str | Path): evidence folder.

    Outputs:
        dict: key -> record. Files that are not engineering-standard records
            (other JSON in the folder) are skipped.

    Raises:
        RefsError: the folder does not exist or a record is not valid JSON.
    --------------------------------------------------------------------------
    """
    folder = Path(refs_dir)
    if not folder.is_dir():
        raise RefsError("refs folder %s does not exist" % folder)
    out = {}
    for path in sorted(folder.glob("*.json")):
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            raise RefsError("%s is not valid JSON" % path.name) from None
        if isinstance(rec, dict) and str(rec.get("schema", "")).startswith("engineering-standard/"):
            out[rec.get("key", path.stem)] = rec
    return out


def load_verdicts(path: str | Path) -> dict[str, Any]:
    """Read the verdicts file; RefsError when missing or not JSON."""
    p = Path(path)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except OSError:
        raise RefsError("verdicts file %s cannot be read" % p) from None
    except ValueError:
        raise RefsError("verdicts file %s is not valid JSON" % p) from None
    if not isinstance(data, dict):
        raise RefsError("verdicts file %s must hold a JSON object, not a list or a value" % p)
    return data


def validate(records: dict[str, dict[str, Any]], verdicts: dict[str, Any] | None,
             cfg: dict[str, Any]) -> list[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        List every defect of the records and of the verdicts.

    Details:
        A required standard whose cited edition is withdrawn is a defect: the
        contract would name an edition the catalogue no longer issues.

    Inputs:
        records (dict): key -> record.
        verdicts (dict | None): parsed verdicts file, None to check records only.
        cfg (dict): configuration (justification_min_chars, table languages).

    Outputs:
        list[str]: one sentence per defect, empty when everything is valid.
    --------------------------------------------------------------------------
    """
    errors = []
    for key, rec in records.items():
        missing = [k for k in _RECORD_KEYS if k not in rec]
        if missing:
            errors.append("%s: missing %s" % (key, ", ".join(missing)))
        try:
            check_key(key)
        except ValueError as exc:
            errors.append(str(exc))
        if not str(rec.get("preface_scope") or "").strip():
            errors.append("%s: empty preface_scope, nothing to justify a verdict with" % key)
    if verdicts is None:
        return errors
    if verdicts.get("language") not in cfg["table"]:
        errors.append("verdicts: language must be one of %s" % ", ".join(sorted(cfg["table"])))
    items = verdicts.get("standards")
    if not isinstance(items, list) or not items:
        return errors + ["verdicts: 'standards' must be a non-empty list"]
    seen = set()
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append("verdicts[%d]: not an object" % i)
            continue
        key = item.get("key")
        if not isinstance(key, str):
            # Also keeps an unhashable value out of the `seen` set below.
            errors.append("verdicts[%d]: key must be a string" % i)
            continue
        if key in seen:
            errors.append("verdicts[%d]: key %s given twice" % (i, key))
        seen.add(key)
        if key not in records:
            errors.append("verdicts[%d]: no evidence record for %s" % (i, key))
        if item.get("verdict") not in VERDICTS:
            errors.append("verdicts[%d]: verdict must be required or not_required" % i)
        why = str(item.get("justification") or "").strip()
        if len(why) < cfg["justification_min_chars"]:
            errors.append("verdicts[%d]: justification shorter than %d characters"
                          % (i, cfg["justification_min_chars"]))
        rec = records.get(key)
        # A contract that requires a withdrawn edition asks the supplier for a
        # document the catalogue no longer issues: refused, cite the current one.
        if rec and item.get("verdict") == "required" and rec.get("status") == "withdrawn":
            errors.append("verdicts[%d]: %s is a withdrawn edition, cite the current one"
                          % (i, rec.get("designation")))
    return errors


_TEX_SPECIAL = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#",
                "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}",
                "^": r"\textasciicircum{}"}


def tex_escape(text: str) -> str:
    """Escape the LaTeX special characters of a plain string."""
    return "".join(_TEX_SPECIAL.get(ch, ch) for ch in str(text))


def _bib_value(text: str) -> str:
    return tex_escape(text).replace("\n", " ")


def bib_entries(records: dict[str, dict[str, Any]], verdicts: dict[str, Any],
                cfg: dict[str, Any]) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build one @techreport entry per standard of the verdicts, required or
        not (both tables cite them).

    Inputs:
        records (dict): key -> record.
        verdicts (dict): parsed verdicts.
        cfg (dict): configuration (bib, table, providers).

    Outputs:
        str: the BibTeX text, entries in the verdicts order.
    --------------------------------------------------------------------------
    """
    lang = verdicts.get("language", "fr")
    words = cfg["table"][lang]
    out = ["% Generated by engineering-standards std_refs.py bib. Do not edit by hand:",
           "% edit the evidence records or the verdicts and regenerate.", ""]
    for item in verdicts["standards"]:
        rec = records[item["key"]]
        pcfg = cfg["providers"][rec["provider"]]
        if rec.get("kind") == "law":
            out.append(_law_entry(item["key"], rec, cfg, lang))
            continue
        status = words.get("status_" + rec.get("status", "unknown"), words["status_unknown"])
        note = cfg["bib"]["note_" + lang].format(date=rec["retrieved"], status=status)
        fields = [("author", pcfg["institution"]),
                  ("title", "{%s}" % _bib_value(rec["title"])),
                  ("type", cfg["bib"]["type_" + lang]),
                  ("number", _bib_value(rec["designation"])),
                  ("institution", pcfg["institution"]),
                  ("address", _bib_value(pcfg["address"])),
                  ("year", str(rec["year"])),
                  # The page the standard is cited from: the IEEE store link when the
                  # record has one (the owner's choice over IEEE Xplore), else the
                  # catalogue page read.
                  ("url", rec.get("cite_url") or rec["url"]),
                  ("note", _bib_value(note))]
        body = ",\n".join("  %s = {%s}" % (k, v) for k, v in fields)
        out.append("@techreport{%s,\n%s\n}\n" % (check_key(item["key"]), body))
    return "\n".join(out)


def _law_entry(key: str, rec: dict[str, Any], cfg: dict[str, Any], lang: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        BibTeX entry of a law in the legal citation format the owner approved:
        a @misc whose howpublished is the citation (RLRQ, c. P-39.1 or LQ 2021,
        c. 25), with the consolidation or assent date in the note.

    Inputs:
        key (str): citation key.
        rec (dict): law record.
        cfg (dict): configuration (bib notes).
        lang (str): report language.

    Outputs:
        str: the entry.
    --------------------------------------------------------------------------
    """
    if rec.get("law_kind") == "annual":
        note = cfg["bib"]["law_annual_" + lang].format(assented=rec.get("assented") or "?",
                                                       date=rec["retrieved"])
    else:
        note = cfg["bib"]["law_consolidated_" + lang].format(
            consolidated=rec.get("consolidated_to") or "?", date=rec["retrieved"])
    fields = [("title", "{%s}" % _bib_value(rec["title"])),
              ("howpublished", _bib_value(rec["designation"])),
              ("year", str(rec["year"])),
              ("url", rec["url"]),
              ("note", _bib_value(note))]
    body = ",\n".join("  %s = {%s}" % (k, v) for k, v in fields)
    return "@misc{%s,\n%s\n}\n" % (check_key(key), body)


def _row(rec: dict[str, Any], why: str, mark: str | None) -> str:
    cells = [r"\textbf{%s}~\cite{%s}" % (tex_escape(rec["designation"]), rec["key"]),
             tex_escape(rec["title"]), tex_escape(why)]
    if mark:
        cells = [r"\%s{%s}" % (mark, c) for c in cells]
    return " & ".join(cells) + r" \\ \hline"


def _table(caption: str, label: str, words: dict[str, str], rows: list[str],
           first_col: str) -> list[str]:
    # The header row is repeated on every page of a long table (\endhead), bold on
    # a 10 percent grey background, as CLAUDE.md asks for tables.
    header = (r"\rowcolor{black!10}\textbf{%s} & \textbf{%s} & \textbf{%s} \\ \hline"
              % (first_col, words["col_title"], words["col_why"]))
    head = [r"\begin{longtable}{|>{\raggedright\arraybackslash}p{0.22\linewidth}"
            r"|>{\raggedright\arraybackslash}p{0.26\linewidth}"
            r"|>{\raggedright\arraybackslash}p{0.40\linewidth}|}",
            r"\caption{%s}\label{%s}\\" % (tex_escape(caption), label),
            r"\hline", header, r"\endfirsthead", r"\hline", header, r"\endhead"]
    return head + rows + [r"\end{longtable}", ""]


def render(records: dict[str, dict[str, Any]], verdicts: dict[str, Any], cfg: dict[str, Any],
           previous: dict[str, Any] | None = None) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build generated/normes.tex: a table of required standards and a table
        of standards examined and not required, each row citing its standard.

    Details:
        Without previous, rows are plain (first creation). With previous, a
        row whose key is new to its table is wrapped in \\added{}, and a row
        of the previous version that left its table is kept in \\deleted{}.
        The document needs longtable, array and xcolor with the table option,
        and the changes package for an iteration.

    Inputs:
        records (dict): key -> record.
        verdicts (dict): current verdicts.
        cfg (dict): configuration (table).
        previous (dict | None): verdicts of the last version.

    Outputs:
        str: the LaTeX fragment.
    --------------------------------------------------------------------------
    """
    lang = verdicts.get("language", "fr")
    words = cfg["table"][lang]
    out = ["% Generated by engineering-standards std_refs.py render. Do not edit by hand.",
           "% Needs \\usepackage{longtable,array} and \\usepackage[table]{xcolor}"
           + (", and \\usepackage{changes} for the marks." if previous else "."), ""]
    def kind_of(key: str) -> str:
        return records.get(key, {}).get("kind", "standard")

    # Four tables at most: standards then laws, each split into required and not
    # required; an empty table is not written.
    plan = (("standard", "required", words["required"], words["label_required"], words["col_std"]),
            ("standard", "not_required", words["not_required"], words["label_not_required"],
             words["col_std"]),
            ("law", "required", words["law_required"], words["label_law_required"],
             words["col_law"]),
            ("law", "not_required", words["law_not_required"], words["label_law_not_required"],
             words["col_law"]))
    for kind, verdict, cap, label, first_col in plan:
        now = [i for i in verdicts["standards"]
               if i["verdict"] == verdict and kind_of(i["key"]) == kind]
        before = {i["key"]: i for i in (previous or {}).get("standards", [])
                  if i.get("verdict") == verdict and kind_of(i["key"]) == kind}
        rows = []
        # First creation (no previous): plain rows. Iteration: a row new to this
        # table is marked added; a standard that moved between the two tables
        # appears as deleted in one and added in the other.
        for item in now:
            mark = "added" if previous is not None and item["key"] not in before else None
            rows.append(_row(records[item["key"]], item["justification"], mark))
        if previous is not None:
            current_keys = {i["key"] for i in now}
            for key, item in before.items():
                if key not in current_keys and key in records:
                    rows.append(_row(records[key], item.get("justification", ""), "deleted"))
        if rows:
            out += _table(cap, label, words, rows, first_col)
    return "\n".join(out)


_CITE_RE = re.compile(r"\\(?:cite|citep|citet|parencite|textcite|autocite)\*?"
                      r"(?:\[[^\]]*\]){0,2}\{([^}]*)\}")


def _strip_comment(line: str) -> str:
    m = re.search(r"(?<!\\)%", line)
    return line[:m.start()] if m else line


def _sentence(lines: list[str], idx: int, col: int) -> str:
    text = " ".join(lines[max(0, idx - 2): idx + 3])
    offset = sum(len(l) + 1 for l in lines[max(0, idx - 2): idx]) + col
    start = max(text.rfind(". ", 0, offset), text.rfind("\n", 0, offset))
    end = text.find(". ", offset)
    return re.sub(r"\s+", " ", text[start + 1: end + 1 if end >= 0 else len(text)]).strip()


def _edition_year(adapter: Any, pcfg: dict[str, Any], rec: dict[str, Any]) -> int | None:
    """
    --------------------------------------------------------------------------
    Purpose:
        The edition year a record is cited by, as written in its designation.

    Details:
        The record's `year` is the catalogue publication year, which can differ
        from the edition year of the designation (IEEE 802.11-2020 published in
        2021). A report cites the designation, so that is what is compared.

    Inputs:
        adapter (module): the provider parser, with normalize.
        pcfg (dict): the provider block.
        rec (dict): an evidence record.

    Outputs:
        int | None: the edition year of the designation, else the record's
            `year` when the designation carries none.
    --------------------------------------------------------------------------
    """
    norm = adapter.normalize(rec.get("designation") or "", pcfg)
    year = norm.get("edition_year") if norm else None
    return year if year is not None else rec.get("year")


def check(tex: str, records: dict[str, dict[str, Any]], verdicts: dict[str, Any] | None,
          cfg: dict[str, Any]) -> dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find the standards a report names or cites and compare them with the
        evidence records and the verdicts, so the model can judge each citing
        sentence against the Préface / Portée.

    Details:
        Findings: not_fetched (no record with that base), withdrawn_edition (the
        edition written is not the current one), unknown_key (a \\cite key of a
        standards body with no record), missing_citation (a required standard
        the report never cites), cited_not_required (a standard judged not
        required that the report cites). Commented lines are ignored.

    Inputs:
        tex (str): report source.
        records (dict): key -> record.
        verdicts (dict | None): parsed verdicts, None to skip the two
            verdict findings.
        cfg (dict): configuration (providers).

    Outputs:
        dict: mentions (line, written designation, sentence, matched key,
            current designation), cites, findings.
    --------------------------------------------------------------------------
    """
    lines = [_strip_comment(l) for l in tex.splitlines()]
    # A \cite key belongs to this skill when a provider's cite_key_pattern matches
    # it (csa2023z432, rlrqp391, lq2021c25, ccq1991); a scientific key such as
    # otis2024diagnosis matches none and is left to the scopus tools.
    key_res = [re.compile(p["cite_key_pattern"]) for p in cfg["providers"].values()]
    mentions, cites, findings = [], [], []
    by_base: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for rec in records.values():
        by_base.setdefault((rec["provider"], rec["base"]), []).append(rec)
    # Records indexed by (provider, base): a report may write any edition of a
    # standard, and the comparison is on the base first, the year second.
    for idx, line in enumerate(lines):
        for name, pcfg in cfg["providers"].items():
            adapter = importlib.import_module(pcfg["parser"])
            for m in adapter.mentions(line, pcfg):
                recs = by_base.get((name, m["base"]), [])
                current = next((r for r in recs if r.get("status") == "current"), None)
                # The edition a report writes is the one in the designation, which is
                # not always the catalogue publication year (an edition 24 may be
                # published in 2025), so records are compared by designation year.
                hit = next((r for r in recs
                            if m["edition_year"] in (None, _edition_year(adapter, pcfg, r))),
                           None)
                entry = {"line": idx + 1, "written": m["designation"], "provider": name,
                         "base": m["base"], "key": hit["key"] if hit else None,
                         "current": current["designation"] if current else None,
                         "sentence": _sentence(lines, idx, m["start"]),
                         "preface_scope": (hit or current or {}).get("preface_scope", "")}
                # An IP code carries the meaning of its digits, so the model can
                # judge whether the sentence claims what the code says; a code of
                # another standard (IP69K) carries the note saying so.
                for extra in ("ip", "note"):
                    if m.get(extra):
                        entry[extra] = m[extra]
                mentions.append(entry)
                if not recs:
                    finding = {"kind": "not_fetched", "line": idx + 1,
                               "written": m["designation"]}
                    if m.get("note"):
                        finding["note"] = m["note"]
                    findings.append(finding)
                elif (m["edition_year"] and current
                      and _edition_year(adapter, pcfg, current) != m["edition_year"]):
                    findings.append({"kind": "withdrawn_edition", "line": idx + 1,
                                     "written": m["designation"],
                                     "current": current["designation"]})
                elif (m["edition_year"] and not current and hit
                      and hit.get("status") == "withdrawn"):
                    # Only the withdrawn edition was fetched: there is no current
                    # designation to name, and the cited edition is still withdrawn.
                    findings.append({"kind": "withdrawn_edition", "line": idx + 1,
                                     "written": m["designation"], "current": None})
                elif (m.get("issue") and current and current.get("issue")
                      and current["issue"] != m["issue"]):
                    # An ICES is identified by its issue number, not its year.
                    findings.append({"kind": "withdrawn_edition", "line": idx + 1,
                                     "written": m["designation"],
                                     "current": current["designation"]})
        for m in _CITE_RE.finditer(line):
            for key in (k.strip() for k in m.group(1).split(",")):
                if key not in records and not any(r.match(key) for r in key_res):
                    continue
                cites.append({"line": idx + 1, "key": key})
                if key not in records:
                    findings.append({"kind": "unknown_key", "line": idx + 1, "key": key})
    if verdicts:
        cited = {c["key"] for c in cites}
        for item in verdicts.get("standards", []):
            # check does not validate: an entry without a usable key is `validate`'s to name.
            if not isinstance(item, dict) or not isinstance(item.get("key"), str):
                continue
            if item.get("verdict") == "required" and item["key"] not in cited:
                findings.append({"kind": "missing_citation", "key": item["key"]})
            if item.get("verdict") == "not_required" and item["key"] in cited:
                findings.append({"kind": "cited_not_required", "key": item["key"]})
    return {"mentions": mentions, "cites": cites, "findings": findings}


def main(argv: list[str] | None = None) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Command line entry. Prints one JSON report on stdout (R17).

    Inputs:
        argv (list[str] | None): arguments, sys.argv[1:] when None.

    Outputs:
        int: 0 done, 1 validation errors or findings with --strict, 2 refusal.
    --------------------------------------------------------------------------
    """
    configure_streams()
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--config", default=None, help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("validate", "bib", "render", "check"):
        p = sub.add_parser(name)
        if name == "check":
            p.add_argument("report")
            p.add_argument("--strict", action="store_true")
        p.add_argument("--refs", required=True)
        p.add_argument("--verdicts", required=name in ("bib", "render"))
        if name in ("bib", "render"):
            p.add_argument("--out", required=True)
            p.add_argument("--dry-run", action="store_true")
        if name == "render":
            p.add_argument("--previous", default=None)
    args = ap.parse_args(argv)

    try:
        cfg = load_config(args.config)
        records = load_records(args.refs)
        verdicts = load_verdicts(args.verdicts) if args.verdicts else None
        previous = load_verdicts(args.previous) if getattr(args, "previous", None) else None
        tex = (Path(args.report).read_text(encoding="utf-8", errors="replace")
               if args.cmd == "check" else None)
    except (ConfigError, RefsError, OSError) as exc:
        print(json.dumps({"ok": False, "refused": str(exc)}, ensure_ascii=False))
        return 2

    report: dict[str, Any] = {"command": args.cmd, "records": len(records)}
    if args.cmd == "check":
        report.update(check(tex, records, verdicts, cfg))
        report["ok"] = not report["findings"]
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if (args.strict and report["findings"]) else 0

    errors = validate(records, verdicts, cfg)
    report["errors"] = errors
    if errors:
        report["ok"] = False
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1
    if args.cmd in ("bib", "render"):
        text = (bib_entries(records, verdicts, cfg) if args.cmd == "bib"
                else render(records, verdicts, cfg, previous))
        out = Path(args.out).resolve()
        if not args.dry_run:
            write_text_atomic(out, text)
        report.update(out=str(out), dry_run=args.dry_run, chars=len(text))
    report["ok"] = True
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
