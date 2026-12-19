# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-12

"""
pdf2md_formula_worker - reads the LaTeX of equation crops with MinerU, in the pdf2md environment (Issue #126, plan 44).

Run by work-ugs-audit formula_ocr.recognise with the interpreter of `.venv-pdf2md`, the only place that holds `mineru_vl_utils` (so the worker lives in this skill, whose scope runs in that environment, python_libs.py). It builds MinerU's
own client on the llama-server given by --server-url and asks `content_extract(image, type="equation")` for each crop: the prompt,
the image preparation and the sampling are MinerU's defaults, not ours. It prints one JSON object on its last stdout line, crop
path to LaTeX; a crop MinerU returns nothing for is left out. Exit 0 done, 1 the client could not be built, 3 every crop raised
(the server is down or died: measured 2026-12-12 on R01, a Vulkan device lost, which an empty answer would have hidden).
"""

import argparse
import importlib
import json
import sys

EXIT_CLIENT = 1
EXIT_ALL_FAILED = 3


def read_crops(extract, paths):
    """
    Purpose: Read each crop with `extract`, keeping what it reads and naming the crops that raised.
    Inputs:
        extract (callable): extract(path) -> LaTeX text; an exception means the crop could not be asked.
        paths (list): the crop paths.
    Outputs:
        tuple: (path to LaTeX for the crops with a non-empty reading, the paths whose call raised).
    """
    found, failed = {}, []
    for path in paths:
        try:
            text = extract(path)
        except Exception as exc:  # noqa: BLE001 - one failing crop must not lose the others
            print(f"{path}: {type(exc).__name__}", file=sys.stderr)
            failed.append(path)
            continue
        if isinstance(text, str) and text.strip():
            found[path] = text.strip()
    return found, failed


def format_output(found):
    """The JSON line the worker prints: plain ASCII, so the code page of the pipe (cp1252 on Windows) cannot turn a letter into bytes
    the parent cannot decode (measured 2026-12-12 on R01 page 16)."""
    return json.dumps(found, ensure_ascii=True)


def exit_code(found, failed, total):
    """The exit code of a run over `total` crops: EXIT_ALL_FAILED when every one raised, 0 otherwise (R8: a dead server is loud)."""
    return EXIT_ALL_FAILED if total and len(failed) == total else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-url", required=True)
    parser.add_argument("images", nargs="+")
    args = parser.parse_args(argv)
    try:
        from mineru_vl_utils import MinerUClient
        # Pillow comes with mineru_vl_utils (it takes a PIL image). It is loaded by name because the repository allows one pinned
        # version of a library across its requirements files and this environment cannot take the 13.0.0 of the others (gradio
        # caps pillow below 13), so declaring it here would be a second pin.
        Image = importlib.import_module("PIL.Image")
        client = MinerUClient(backend="http-client", server_url=args.server_url, use_tqdm=False)
    except Exception as exc:  # noqa: BLE001 - reported to the caller, which names it (R8)
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_CLIENT
    def extract(path):
        with Image.open(path) as image:
            return client.content_extract(image.convert("RGB"), type="equation")

    found, failed = read_crops(extract, args.images)
    print(format_output(found))
    return exit_code(found, failed, len(args.images))


if __name__ == "__main__":
    raise SystemExit(main())
