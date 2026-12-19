# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
project_plan - command line of the project-plan skill.

Pipeline: data file (JSON) -> validate (pp_model) -> compute (pp_compute)
-> render LaTeX fragments (pp_render).

Subcommands:
  validate DATA                 check the data file, print a JSON report
  compute  DATA [--json]        print the computed totals, risks and prices
  render   DATA --out DIR [--dry-run]
                                write the .tex fragments (dry run writes nothing)

Exit codes (R12): 0 done, 2 refusal (invalid data file), 1 unexpected failure.
Every run prints a JSON report on stdout (R17).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pp_compute import compute  # noqa: E402
from pp_model import ProjectPlanError, load  # noqa: E402
from pp_render import skipped_links, write_all  # noqa: E402


def _configure_streams() -> None:
    """Put stdout and stderr on UTF-8 so French text never crashes a cp1252 console."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def summary(model: dict) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Reduce a computed model to the figures a caller reads (R17).

    Inputs:
        model (dict): output of pp_compute.compute().

    Outputs:
        report (dict): totals, level counts, sessions, pricing, assessment.
    --------------------------------------------------------------------------
    """
    return {
        "totals": model["totals"],
        "level_counts": model["level_counts"],
        "lots": [{k: lot[k] for k in ("id", "base", "mitigation", "cont_before", "cont_after",
                                       "total_after", "buffer_start", "buffer_end")}
                 for lot in model["lots"]],
        "sessions": [{k: s[k] for k in ("name", "hours", "peak_week", "banks", "blended_hours", "cost")}
                     for s in model["sessions"]],
        "pricing": model["pricing"],
        "assessment": {k: v for k, v in model["assessment"].items() if k != "rows"},
    }


def main(argv: list[str] | None = None) -> int:
    """
    --------------------------------------------------------------------------
    Purpose:
        Parse the command line and run one subcommand.

    Inputs:
        argv (list[str] | None): arguments, sys.argv[1:] when None.

    Outputs:
        code (int): 0 done, 2 refusal, 1 failure. Side effect: render writes
            fragment files unless --dry-run.
    --------------------------------------------------------------------------
    """
    _configure_streams()
    parser = argparse.ArgumentParser(prog="project_plan", description=__doc__.split("\n")[1])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_val = sub.add_parser("validate", help="check a data file")
    p_val.add_argument("data")
    p_cmp = sub.add_parser("compute", help="print computed figures")
    p_cmp.add_argument("data")
    p_cmp.add_argument("--json", action="store_true", help="print the full summary as JSON only")
    p_ren = sub.add_parser("render", help="write LaTeX fragments")
    p_ren.add_argument("data")
    p_ren.add_argument("--out", required=True, help="output folder for the fragments")
    p_ren.add_argument("--dry-run", action="store_true", help="render without writing")
    args = parser.parse_args(argv)

    try:
        data = load(args.data)
        if args.cmd == "validate":
            print(json.dumps({"ok": True, "data": args.data, "tasks": len(data["tasks"]),
                              "risks": len(data["risks"])}, ensure_ascii=False))
            return 0
        model = compute(data)
        if args.cmd == "compute":
            report = summary(model)
            if not args.json:
                p = model["pricing"]
                print(f"Hours: base {model['totals']['base']}, total {model['totals']['total_after']}",
                      file=sys.stderr)
                print(f"Cost: method 1 {p['method1']['cost']}, method 2 {p['method2']['cost']}, "
                      f"hybrid {p['hybrid']['cost']}", file=sys.stderr)
            print(json.dumps({"ok": True, **report}, ensure_ascii=False, indent=None if args.json else 1))
            return 0
        names = write_all(model, Path(args.out), dry_run=args.dry_run)
        print(json.dumps({"ok": True, "dry_run": args.dry_run, "out": args.out, "files": names,
                          "skipped_links": skipped_links(model),
                          "total_hours": model["totals"]["total_after"],
                          "hybrid_cost": model["pricing"]["hybrid"]["cost"]}, ensure_ascii=False))
        return 0
    except ProjectPlanError as exc:
        print(json.dumps({"ok": False, "refused": str(exc)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.exit(main())
