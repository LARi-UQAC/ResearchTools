# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude (Anthropic)
# Created: 2026-12-28

"""
collect_meters - the measures shown by the tab `Models & Resolver`: the summary of a finished
measurement, and the values of the last seconds of the one that runs.

It only reads the files that the measuring scripts write: `LABEL-requests.csv` (one line per
request), `LABEL-card.csv` (power, usage, temperature, memory of the card, ten times a second),
`LABEL-mem.csv` (RAM and shared memory, once a second) and `LABEL-live.csv` (time, phase and tokens
written, several times a second). A file that is absent gives no value, never a zero.
"""
import csv
import io
import os
from datetime import datetime
from pathlib import Path

_SUMMARIES = {}  # summaries already computed: path -> ((time, size), summary)
WRITING = "writing"  # the phase of LABEL-live.csv during which tokens are written


def tail(path, size):
    """
    --------------------------------------------------------------------------
    Purpose:
        The complete lines at the end of a file that another program is writing.

    Inputs:
        path (Path): the file
        size (int): bytes to read at most

    Outputs:
        lines (list[str]): without the first when it is cut and the last when it is not finished;
        empty when the file cannot be read.
    --------------------------------------------------------------------------
    """
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            start = max(0, handle.tell() - size)
            handle.seek(start)
            data = handle.read(size)
    except OSError:
        return []
    lines = data.decode("utf-8", errors="replace").split("\n")
    return [line.strip() for line in lines[1 if start else 0:-1] if line.strip()]


def _numbers(rows, key):
    """Purpose: the values of one column. Inputs: rows (list[dict]), key (str). Outputs: list[float]."""
    out = []
    for row in rows:
        try:
            out.append(float(row[key]))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _mean(values, digits=1):
    """Purpose: rounded mean. Inputs: values (list[float]), digits (int). Outputs: float, None when empty."""
    return round(sum(values) / len(values), digits) if values else None


def _top(values):
    """Purpose: highest value. Inputs: values (list[float]). Outputs: float, None when empty."""
    return max(values) if values else None


def summarize(rows, short_tokens, long_tokens):
    """
    --------------------------------------------------------------------------
    Purpose:
        One line of the table, from the requests of one measurement.

    Inputs:
        rows (list[dict]): lines of LABEL-requests.csv, one request alone at a time
        short_tokens (int): a prompt up to this size gives the latency
        long_tokens (int): a prompt from this size, really read and not reused, gives the reading
            speed and the time to the first answer

    Outputs:
        summary (dict): writing_max, writing_mean (tok/s), reading (tok/s), first_answer_s,
        long_prompt (mean size of these prompts), temp_max, temp_mean (C), power_max, power_mean
        (W), latency_ms, jitter_ms, joules_per_token, vram_mib. None for what was not measured.

    Details:
        A mean speed is all the tokens over all the time, not the mean of the speeds: a short
        answer must not weigh as much as a long one. Power and temperature are weighted by time.
    --------------------------------------------------------------------------
    """
    def weighted(key, weight, digits=1):
        """Purpose: mean of a column weighted by another one, None when either is missing."""
        pairs = [(_numbers([r], key), _numbers([r], weight)) for r in rows]
        pairs = [(a[0], b[0]) for a, b in pairs if a and b]
        whole = sum(b for _, b in pairs)
        return round(sum(a * b for a, b in pairs) / whole, digits) if whole else None

    written, spent = sum(_numbers(rows, "output_tokens")), sum(_numbers(rows, "decode_ms"))
    size = {id(r): (_numbers([r], "prompt_tokens") or [0])[0] for r in rows}
    fresh = [r for r in rows if size[id(r)] >= long_tokens
             and size[id(r)] - (_numbers([r], "reused_tokens") or [0])[0] >= long_tokens]
    read = sum(size[id(r)] - (_numbers([r], "reused_tokens") or [0])[0] for r in fresh)
    read_ms = sum(_numbers(fresh, "prompt_ms"))
    first = _mean(_numbers(fresh, "first_token_ms"))
    return {
        "writing_max": _top(_numbers(rows, "decode_tok_s")),
        "writing_mean": round(written / spent * 1000, 1) if spent else None,
        "reading": round(read / read_ms * 1000) if read_ms else None,
        "first_answer_s": round(first / 1000, 1) if first is not None else None,
        "long_prompt": round(sum(size[id(r)] for r in fresh) / len(fresh)) if fresh else None,
        "temp_max": _top(_numbers(rows, "temp_max_c")),
        "temp_mean": weighted("temp_mean_c", "total_ms"),
        "power_max": _top(_numbers(rows, "power_max_w")),
        "power_mean": weighted("power_mean_w", "total_ms"),
        "latency_ms": _mean(_numbers([r for r in rows if 0 < size[id(r)] <= short_tokens],
                                     "first_token_ms"), 0),
        "jitter_ms": weighted("jitter_ms", "decode_ms"),
        "joules_per_token": weighted("joules_per_token", "output_tokens", 2),
        "vram_mib": _top(_numbers(rows, "vram_max_mib"))}


def requests(path):
    """
    --------------------------------------------------------------------------
    Purpose:
        The lines of LABEL-requests.csv.

    Inputs:
        path (Path): the file

    Outputs:
        rows (list[dict]): empty when the file is absent. A last line half written is left out.
    --------------------------------------------------------------------------
    """
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return list(csv.DictReader(io.StringIO(text[:text.rfind("\n") + 1])))


def summary(path, short_tokens, long_tokens):
    """
    --------------------------------------------------------------------------
    Purpose:
        `summarize` of a file, computed again only when the file changed.

    Inputs:
        path (Path): LABEL-requests.csv
        short_tokens, long_tokens (int): as in summarize

    Outputs:
        summary (dict | None): None when the file is absent or empty.
    --------------------------------------------------------------------------
    """
    try:
        info = os.stat(path)
    except OSError:
        return None
    mark = (info.st_mtime_ns, info.st_size, short_tokens, long_tokens)
    if _SUMMARIES.get(str(path), (None,))[0] != mark:
        rows = requests(path)
        _SUMMARIES[str(path)] = (mark, summarize(rows, short_tokens, long_tokens) if rows else None)
    return _SUMMARIES[str(path)][1]


def _stamp(text):
    """Purpose: time of a line of the card or memory file. Inputs: text (str). Outputs: datetime or None."""
    for form in ("%Y/%m/%d %H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S.%f"):
        try:
            return datetime.strptime(text.strip(), form)
        except ValueError:
            continue
    return None


def _recent(path, now, seconds, bytes_read):
    """
    --------------------------------------------------------------------------
    Purpose:
        The lines of the last seconds of a file whose first column is a time.

    Inputs:
        path (Path): the file
        now (datetime): injected (R19)
        seconds (float): length of the window
        bytes_read (int): end of the file to read

    Outputs:
        rows (list[tuple]): (time, [other columns as text]), oldest first.
    --------------------------------------------------------------------------
    """
    rows = []
    for line in tail(path, bytes_read):
        cells = [cell.strip() for cell in line.split(",")]
        at = _stamp(cells[0])
        if at is not None and 0 <= (now - at).total_seconds() <= seconds:
            rows.append((at, cells[1:]))
    return rows


def writing_speed(rows):
    """
    --------------------------------------------------------------------------
    Purpose:
        Tokens per second while the model writes, from the lines of LABEL-live.csv.

    Inputs:
        rows (list[tuple]): (time, [phase, tokens written since the start of the server])

    Outputs:
        speed (float | None): None when nothing was written in these lines. The time spent
        reading a prompt or waiting is not counted.
    --------------------------------------------------------------------------
    """
    made = spent = 0.0
    for (before, old), (after, new) in zip(rows, rows[1:]):
        if old[0] == new[0] == WRITING:
            made += float(new[1]) - float(old[1])
            spent += (after - before).total_seconds()
    return round(made / spent, 1) if spent > 0 and made > 0 else None


def live(folder, now, settings):
    """
    --------------------------------------------------------------------------
    Purpose:
        What the card and the model do now, from the newest files of a measurement in progress.

    Inputs:
        folder (Path): folder of the measurement
        now (datetime): injected (R19)
        settings (dict): window_s (means), instant_s (value `now` of the speed), tail_bytes,
            silent_s (older readings are not shown), short_tokens, long_tokens

    Outputs:
        live (dict | None): label, at, phase, `now` {writing, power, temp, vram_mib, shared_mib,
        ram_mib}, `mean` over the window {writing, power, temp}, `run` (summary of the finished
        requests of this label). None when no reading is recent.
    --------------------------------------------------------------------------
    """
    try:
        cards = sorted(Path(folder).glob("*-card.csv"), key=lambda p: p.stat().st_mtime)
    except OSError:
        return None
    if not cards:
        return None
    base = str(cards[-1])[:-len("-card.csv")]
    window, size = settings["window_s"], settings["tail_bytes"]
    card = []
    for at, cells in _recent(Path(base + "-card.csv"), now, window, size):
        try:
            card.append((at, float(cells[0]), float(cells[3]), float(cells[5])))
        except (IndexError, ValueError):
            continue
    if not card or (now - card[-1][0]).total_seconds() > settings["silent_s"]:
        return None
    memory = [cells for _, cells in _recent(Path(base + "-mem.csv"), now, window, size)
              if len(cells) > 1 and cells[0].isdigit() and cells[1].isdigit()]
    # The last phase counts at any age: reading a long prompt writes no line for many seconds.
    phases = [(at, cells) for at, cells in _recent(
        Path(base + "-live.csv"), now, float("inf"), size)
        if len(cells) > 1 and cells[1].isdigit()]
    steps = [row for row in phases if (now - row[0]).total_seconds() <= window]
    instant = [row for row in steps
               if (now - row[0]).total_seconds() <= settings["instant_s"]]
    return {
        "label": os.path.basename(base), "at": card[-1][0].isoformat(timespec="milliseconds"),
        "phase": phases[-1][1][0] if phases else None,
        "now": {"writing": writing_speed(instant), "power": card[-1][1], "temp": card[-1][2],
                "vram_mib": card[-1][3],
                "shared_mib": float(memory[-1][1]) if memory else None,
                "ram_mib": float(memory[-1][0]) if memory else None},
        "mean": {"writing": writing_speed(steps), "power": _mean([c[1] for c in card]),
                 "temp": _mean([c[2] for c in card])},
        "run": summary(base + "-requests.csv", settings["short_tokens"], settings["long_tokens"])}
