# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis, Claude (co-author)
# Created: 2026-12-27

"""file_replace - puts a finished temporary file in place of the old one, on Windows too.

Windows refuses the replacement (PermissionError) while another program, such as the antivirus or the indexer, reads the old
file for a few milliseconds. Measured 2026-12-27: one run of eight reports out of about ten lost a step that way."""

import os
import time

import ugs_config


def replace(source, target) -> None:
    """
    Purpose: os.replace, tried again for a short time when Windows refuses it.
    Inputs:
        source (str or Path): the finished temporary file.
        target (str or Path): the file to replace.
    Outputs:
        None.
    Raises:
        PermissionError: still refused after files.replace_attempts attempts. Any other OSError at the first attempt.
    """
    config = ugs_config.load(ugs_config.default_path())
    attempts = config["files.replace_attempts"]
    for attempt in range(1, attempts + 1):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == attempts:
                raise
            time.sleep(config["files.replace_pause_s"])
