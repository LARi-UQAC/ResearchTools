# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""
tuning_history - keep every finished optimization (Issue #154).

The optimizer writes one report per campaign. This module copies each finished one into
results/tuning-history.jsonl of the data folder, and into PostgreSQL when observe-config.json has a
`postgres` block (rt_store.py). Without a database the file is the history. A database that does not
answer never loses a line: the file has it, and the database gets it at the next start.

Called by the server of the dashboard, never by the one-shot report, which only reads.
"""
import json
from pathlib import Path

import rt_store

FILE = "results/tuning-history.jsonl"
KEEP = ("model", "profile", "campaign", "started", "finished", "context", "accepted", "unchanged",
        "reasons", "settings", "best", "fastest")


def read(data):
    """Purpose: the history of the file. Inputs: data (Path): the data folder. Outputs: list[dict],
    oldest first, without the lines that do not parse."""
    found = []
    try:
        text = (Path(data) / FILE).read_text(encoding="utf-8-sig")
    except OSError:
        return found
    for line in text.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            found.append(record)
    return found


def key(record):
    """Purpose: what makes an optimization unique. Inputs: record (dict). Outputs: str."""
    return "%s|%s|%s" % (record.get("model"), record.get("campaign"), record.get("finished"))


def keep(data, store=None, everything=False):
    """
    --------------------------------------------------------------------------
    Purpose:
        Add the finished optimizations that the history does not have yet.

    Inputs:
        data (Path): the data folder
        store (rt_store.PostgresStore | rt_store.NullStore | None): the database
        everything (bool): send the whole history to the database, for the start of the dashboard

    Outputs:
        report (dict): `added` (int), `total` (int), `database` ("ok", or the reason it was not
        written).
    --------------------------------------------------------------------------
    """
    data = Path(data)
    known = read(data)
    seen, new = {key(record) for record in known}, []
    for path in sorted((data / "results" / "tuning").glob("*/report.json")):
        try:
            report = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue  # being written: the next call takes it
        if not isinstance(report, dict) or not report.get("model") or not report.get("finished"):
            continue
        record = dict({name: report[name] for name in KEEP if name in report})
        record.setdefault("campaign", path.parent.name)
        if key(record) not in seen:
            seen.add(key(record))
            new.append(record)
    if new:
        new.sort(key=lambda record: str(record["finished"]))
        with open(data / FILE, "a", encoding="utf-8", newline="\n") as out:
            out.write("".join(json.dumps(record, ensure_ascii=False) + "\n" for record in new))
    send = known + new if everything else new
    database = "not configured"
    if store is not None and store.available:
        database = "ok"
        if send:
            try:
                store.keep_tuning([(key(record), record) for record in send])
            except rt_store.StoreUnavailable as exc:
                database = str(exc)
    return {"added": len(new), "total": len(known) + len(new), "database": database}
