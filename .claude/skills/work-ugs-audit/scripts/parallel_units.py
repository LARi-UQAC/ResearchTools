# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# SPDX-FileContributor: Claude (Anthropic)
# Created: 2026-12-27

"""parallel_units - asks independent questions together (items of a grade, of an audit, of a review).

The number of questions sent together is `driver.parallel_calls` in assets/ugs_config.json. With 1, the questions run one after
the other, as before. The answers are saved by the calling thread only, so no file has two writers.
"""

from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Optional

import ugs_config

OPTION = "driver.parallel_calls"


def workers(path: Optional[Path] = None) -> int:
    """
    Purpose: Read how many questions may be asked together.
    Inputs: path (Path | None): the configuration; None reads assets/ugs_config.json.
    Outputs: int: 1 or more.
    Raises: ugs_config.ConfigError: the key is missing, or is not a whole number of 1 or more, or asks for several questions
        while the models share the card one at a time (`driver.keep_models_loaded` false): each question could unload the model
        of another one.
    """
    config = ugs_config.load(path or ugs_config.default_path())
    value = config[OPTION]
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ugs_config.ConfigError(f"'{OPTION}' must be a whole number of 1 or more")
    if value > 1 and config["driver.keep_models_loaded"] is not True:
        raise ugs_config.ConfigError(f"'{OPTION}' above 1 needs 'driver.keep_models_loaded' true")
    return value


def run(units: Iterable[Any], work: Callable[[Any], Any], done: Callable[[Any, Any], None], count: int) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Do `work(unit)` for every unit, `count` at a time, and give each result to `done(unit, result)`.

    Details:
        `done` runs in the calling thread, one call at a time, in the order the answers arrive. When a unit fails, no new unit
        starts, the ones already running are waited for and saved, then the first error is raised: a resumed run has nothing to
        ask twice.

    Inputs:
        units (iterable): the units.
        work (callable): asks the model; it must not change shared data.
        done (callable): saves one result.
        count (int): units at the same time; 1 is the plain loop.

    Outputs:
        None.

    Raises:
        Exception: the first error of `work` or of `done`, unchanged.
    --------------------------------------------------------------------------
    """
    if count == 1:
        for unit in units:
            done(unit, work(unit))
        return
    left, running, error = iter(units), {}, None  # type: Any, Dict[Future, Any], Optional[BaseException]
    with ThreadPoolExecutor(count) as pool:
        while True:
            while error is None and len(running) < count:
                try:
                    unit = next(left)
                except StopIteration:
                    break
                running[pool.submit(work, unit)] = unit
            if not running:
                break
            for future in wait(running, return_when=FIRST_COMPLETED).done:
                unit = running.pop(future)
                try:
                    done(unit, future.result())
                except BaseException as exc:  # kept, not hidden: raised below once the running questions are saved
                    error = error or exc
    if error is not None:
        raise error
