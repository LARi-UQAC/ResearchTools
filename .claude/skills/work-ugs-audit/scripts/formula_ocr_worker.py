"""
formula_ocr_worker - reads the LaTeX of equation crops with MinerU, in the pdf2md environment (Issue #126, plan 44).

Run by formula_ocr.recognise with the interpreter of `.venv-pdf2md`, the only place that holds `mineru_vl_utils`. It builds MinerU's
own client on the llama-server given by --server-url and asks `content_extract(image, type="equation")` for each crop: the prompt,
the image preparation and the sampling are MinerU's defaults, not ours. It prints one JSON object on its last stdout line, crop
path to LaTeX; a crop MinerU cannot read is left out. Exit 0 done, 1 the client could not be built.
"""

import argparse
import json
import sys


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server-url", required=True)
    parser.add_argument("images", nargs="+")
    args = parser.parse_args(argv)
    try:
        from mineru_vl_utils import MinerUClient
        from PIL import Image
        client = MinerUClient(backend="http-client", server_url=args.server_url, use_tqdm=False)
    except Exception as exc:  # noqa: BLE001 - reported to the caller, which names it (R8)
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    found = {}
    for path in args.images:
        try:
            with Image.open(path) as image:
                text = client.content_extract(image.convert("RGB"), type="equation")
        except Exception as exc:  # noqa: BLE001 - one unreadable crop must not lose the others
            print(f"{path}: {type(exc).__name__}", file=sys.stderr)
            continue
        if isinstance(text, str) and text.strip():
            found[path] = text.strip()
    print(json.dumps(found, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
