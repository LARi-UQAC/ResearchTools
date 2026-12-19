# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-12

"""
formula_ocr - an independent, specialised read of every equation of a report (Issue #126, plan 44, owner 2026-12-12).

The vision role transcribes the equations of a page, but the same model cannot confirm its own transcription. The owner asked
that every equation be validated by an OCR or a specialised local model, as pdf2md does with mineru. This module crops each
equation from the PDF page by its rectangle and has MinerU2.5 (the formula model of the pdf2md skill, served by llama-server)
read it: the crop goes to `mineru_vl_utils.MinerUClient.content_extract(image, type="equation")`, MinerU's own call, run in
the pdf2md environment by a small worker because that package lives only there. The module starts the server when none runs
and stops only the one it started. Nothing here names a model file: pdf2md_models resolves them (R2). A missing environment,
model or server is a named error, never a silent skip (R8). Stage: equations, before the sections.
"""

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

SKILLS_DIR = Path(__file__).resolve().parents[2]
PDF2MD_SCRIPTS = SKILLS_DIR / "pdf2md" / "scripts"
WORKER = PDF2MD_SCRIPTS / "pdf2md_formula_worker.py"  # it imports mineru_vl_utils, which only the pdf2md environment holds
ENV_PYTHON = "RT_PDF2MD_PYTHON"  # the interpreter of the pdf2md environment, when it is not the default place
PDF2MD_ENV = ".venv-pdf2md"
HEALTH_PATH = "/health"


class OcrUnavailable(RuntimeError):
    """Raised when the formula OCR cannot be used: no environment, no model, no server, a crash; the message says which (R8)."""


def main_clone(start: Path) -> Path:
    """
    Purpose: Find the main clone of the repository from any worktree, from git's own files and with no git command: the
        environments live there and are never linked into a worktree (R37).
    Inputs:
        start (Path): a file or folder inside the clone or one of its worktrees.
    Outputs:
        Path: the folder that holds the real `.git` directory.
    Raises:
        OcrUnavailable: no `.git` entry is found above `start`.
    """
    for folder in [start.resolve(), *start.resolve().parents]:
        git = folder / ".git"
        if git.is_dir():
            return folder
        if git.is_file():
            text = git.read_text(encoding="utf-8").strip()
            if text.startswith("gitdir:"):
                gitdir = (folder / text.split(":", 1)[1].strip()).resolve()
                common = gitdir / "commondir"
                root = (gitdir / common.read_text(encoding="utf-8").strip()).resolve() if common.is_file() else gitdir
                return root.parent
    raise OcrUnavailable("no .git found above " + str(start))


def pdf2md_python(environ: Optional[Dict[str, str]] = None, here: Optional[Path] = None) -> Path:
    """
    Purpose: Name the interpreter of the pdf2md environment, where mineru_vl_utils is installed.
    Inputs:
        environ (dict | None): the environment; None reads os.environ. RT_PDF2MD_PYTHON wins when set.
        here (Path | None): where to start looking for the main clone; None is this file.
    Outputs:
        Path: the interpreter, which exists.
    Raises:
        OcrUnavailable: the interpreter is not there; the message names the path and the command that builds it.
    """
    environ = os.environ if environ is None else environ
    named = environ.get(ENV_PYTHON)
    candidate = Path(named) if named else main_clone(here or Path(__file__)) / PDF2MD_ENV / "Scripts" / "python.exe"
    if not candidate.is_file():
        raise OcrUnavailable(f"the pdf2md interpreter is missing at {candidate}: run `setup.ps1 -InstallPython` in the main clone "
                             f"or set {ENV_PYTHON}")
    return candidate


def crop_equation(pdf_path: Path, page_number: int, rect: Sequence[float], dst: Path, dpi: int, pad_pt: float) -> Path:
    """
    Purpose: Cut one equation out of its PDF page by its rectangle, with a margin, at the given resolution.
    Inputs:
        pdf_path (Path): the report PDF.
        page_number (int): the 1-based page.
        rect (Sequence[float]): x0, y0, x1, y1 in points.
        dst (Path): the PNG to write; its folder is created.
        dpi (int): the resolution of the crop.
        pad_pt (float): the margin added on every side, in points, kept inside the page.
    Outputs:
        Path: dst.
    Raises:
        OcrUnavailable: PyMuPDF is missing, the page does not exist or the rectangle is empty.
    """
    try:
        import fitz
    except ImportError as exc:
        raise OcrUnavailable("PyMuPDF is missing from this environment") from exc
    with fitz.open(str(pdf_path)) as pdf:
        if not 1 <= page_number <= pdf.page_count:
            raise OcrUnavailable(f"page {page_number} is not in the PDF")
        page = pdf[page_number - 1]
        area = fitz.Rect(rect[0] - pad_pt, rect[1] - pad_pt, rect[2] + pad_pt, rect[3] + pad_pt) & page.rect
        if area.is_empty:
            raise OcrUnavailable(f"the rectangle of an equation on page {page_number} is empty")
        dst.parent.mkdir(parents=True, exist_ok=True)
        page.get_pixmap(dpi=dpi, clip=area).save(str(dst))
    return dst


def server_up(url: str, timeout_s: float, get: Optional[Callable] = None) -> bool:
    """Say whether a llama-server answers its health route at `url` within the timeout (no retry: the caller decides)."""
    opener = get or (lambda target, wait: urllib.request.urlopen(target, timeout=wait))
    try:
        with opener(url.rstrip("/") + HEALTH_PATH, timeout_s) as answer:
            return 200 <= getattr(answer, "status", 200) < 300
    except (urllib.error.URLError, OSError, ValueError):
        return False


def start_server(python: Path, port: int, log_path: Path, timeout_s: float, runner: Optional[Callable] = None) -> int:
    """
    Purpose: Start the MinerU llama-server with the pdf2md skill's own launcher, which resolves the model files and checks the
        server log for the grounding fix (pdf2md_server.py --json).
    Inputs:
        python (Path): the pdf2md interpreter.
        port (int): the port.
        log_path (Path): where the server logs.
        timeout_s (float): the bound on the launcher, which itself waits for the server to listen (R10).
        runner (Callable | None): subprocess.run, injected by tests.
    Outputs:
        int: the pid of the server, to stop it later.
    Raises:
        OcrUnavailable: the launcher fails, times out or reports an unhealthy server; the cause is named.
    """
    run = runner or subprocess.run
    argv = [str(python), str(PDF2MD_SCRIPTS / "pdf2md_server.py"), "--json", "--port", str(port), "--log", str(log_path)]
    try:
        done = run(argv, capture_output=True, text=True, timeout=timeout_s, cwd=str(PDF2MD_SCRIPTS), check=False)
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise OcrUnavailable(f"the MinerU server did not start: {type(exc).__name__}") from exc
    try:
        report = json.loads((done.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise OcrUnavailable("the MinerU server launcher printed no report") from None
    if not report.get("ok"):
        raise OcrUnavailable("the MinerU server is not healthy: " + str(report.get("error") or "see " + str(log_path)))
    return int(report["pid"])


def stop_server(pid: int, runner: Optional[Callable] = None) -> None:
    """Stop the server this module started, by its pid and nothing else; a server already gone is no error."""
    run = runner or subprocess.run
    run(["taskkill", "/PID", str(pid), "/T", "/F"] if sys.platform == "win32" else ["kill", str(pid)],
        capture_output=True, text=True, timeout=30, check=False)


def unload_ollama(host: str, timeout_s: float, get: Optional[Callable] = None, post: Optional[Callable] = None) -> int:
    """
    Purpose: Unload every model the Ollama daemon holds, so the MinerU server has the graphics card to itself. Measured 2026-12-12 on
        R01: the MinerU server (Vulkan) died with `vk::Queue::submit: ErrorDeviceLost` while a 35B model sat in the same 6 GB card.
        The daemon reloads its model on the next call, so nothing is lost but the load time.
    Inputs:
        host (str): the daemon base URL, for example http://127.0.0.1:11434.
        timeout_s (float): the bound of each request (R10).
        get, post (Callable | None): get(url, timeout) -> text and post(url, body dict, timeout), injected by tests.
    Outputs:
        int: how many models were unloaded; 0 when the daemon does not answer (nothing is loaded then).
    Raises:
        OcrUnavailable: the daemon holds a model and refuses to unload it.
    """
    def _get(url: str, timeout: float) -> str:
        with urllib.request.urlopen(url, timeout=timeout) as answer:  # nosec - the daemon of this machine, from the bridge
            return answer.read().decode("utf-8")

    def _post(url: str, body: dict, timeout: float) -> None:
        request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=timeout):  # nosec
            return None

    reader, sender = get or _get, post or _post
    try:
        names = [m["name"] for m in json.loads(reader(f"{host}/api/ps", timeout_s)).get("models", []) if m.get("name")]
    except (OSError, ValueError, urllib.error.URLError):
        return 0
    for name in names:
        try:
            sender(f"{host}/api/generate", {"model": name, "keep_alive": 0}, timeout_s)
        except (OSError, urllib.error.URLError) as exc:
            raise OcrUnavailable(f"the Ollama daemon would not unload a model before the MinerU server started ({type(exc).__name__})") from exc
    return len(names)


def recognise(python: Path, server_url: str, images: List[Path], timeout_s: float, runner: Optional[Callable] = None) -> Dict[str, str]:
    """
    Purpose: Read the LaTeX of each equation crop with MinerU, through the worker in the pdf2md environment.
    Inputs:
        python (Path): the pdf2md interpreter.
        server_url (str): the llama-server base URL (without /v1).
        images (List[Path]): the crops.
        timeout_s (float): the bound on the whole call (R10).
        runner (Callable | None): subprocess.run, injected by tests.
    Outputs:
        Dict[str, str]: crop path (as text) to LaTeX; a crop MinerU could not read is absent from it.
    Raises:
        OcrUnavailable: the worker fails, times out or prints something that is not its JSON.
    """
    if not images:
        return {}
    run = runner or subprocess.run
    argv = [str(python), str(WORKER), "--server-url", server_url, *[str(image) for image in images]]
    try:
        done = run(argv, capture_output=True, text=True, timeout=timeout_s, check=False, encoding="utf-8", errors="replace")
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise OcrUnavailable(f"the formula worker did not finish: {type(exc).__name__}") from exc
    if done.returncode != 0:
        lines = (done.stderr or "").strip().splitlines()
        raise OcrUnavailable(f"the formula worker failed (exit {done.returncode})" + (": " + lines[-1] if lines else ""))
    try:
        found = json.loads((done.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise OcrUnavailable("the formula worker printed no JSON") from None
    return {path: text for path, text in found.items() if isinstance(text, str) and text.strip()}


class Service:
    """
    --------------------------------------------------------------------------
    Purpose:
        The formula OCR as the equation step uses it: a MinerU server started on the first equation to read (and only when none
        runs), a reader per report that crops each equation of a page and has it read, and a close that stops the server this
        object started and no other.

    Inputs:
        settings (dict): ocr_dpi, ocr_pad_pt, ocr_timeout_s and ocr_start_timeout_s of ugs_equations.load_settings.
        port (int): the llama-server port of the pdf2md pipeline.
        python (Path | None): the pdf2md interpreter; None names it with pdf2md_python on first use.
        log_path (Path | None): the server log; None puts it in the temporary folder.
        probe, start, stop, read, crop (Callable | None): server_up, start_server, stop_server, recognise and crop_equation,
            injected by tests.

    Outputs:
        A service whose `reader_for(pdf_path, report_dir)` gives the callable `reader(page, equations) -> {index: latex}`.

    Raises:
        OcrUnavailable: (from the reader) the environment, the model, the server or the worker is not usable.
    --------------------------------------------------------------------------
    """

    def __init__(self, settings: dict, port: int, python: Optional[Path] = None, log_path: Optional[Path] = None, *,
                 probe: Optional[Callable] = None, start: Optional[Callable] = None, stop: Optional[Callable] = None,
                 read: Optional[Callable] = None, crop: Optional[Callable] = None, free_gpu: Optional[Callable] = None):
        self.settings = settings
        self.port = port
        self.python = python
        self.log_path = log_path
        self._probe, self._start, self._stop = probe or server_up, start or start_server, stop or stop_server
        self._read, self._crop = read or recognise, crop or crop_equation
        self._free_gpu = free_gpu  # called before a server is started by this service; None frees nothing
        self._pid: Optional[int] = None

    @property
    def url(self) -> str:
        """The base URL of the llama-server."""
        return f"http://127.0.0.1:{self.port}"

    def _ensure(self) -> Path:
        """Name the interpreter and make sure a server answers, starting one only when none does; returns the interpreter."""
        if self.python is None:
            self.python = pdf2md_python()
        if self._pid is None and not self._probe(self.url, 5):
            if self._free_gpu is not None:
                self._free_gpu()
            log = self.log_path or Path(os.environ.get("TEMP", ".")) / f"ugs-formula-ocr-{self.port}.log"
            self._pid = self._start(self.python, self.port, log, self.settings["ocr_start_timeout_s"])
        return self.python

    def reader_for(self, pdf_path: Path, report_dir: Path) -> Callable[[int, List[dict]], Dict[int, str]]:
        """Give the reader of one report: it crops the equations of a page from the PDF and returns their LaTeX by index."""
        def reader(page: int, equations: List[dict]) -> Dict[int, str]:
            if not any(equation.get("rect") for equation in equations):
                return {}  # nothing to read: no server is started for a page with no equation rectangle
            python = self._ensure()
            crops: Dict[str, int] = {}
            for equation in equations:
                if not equation.get("rect"):
                    continue
                target = report_dir / "model_images" / "ocr" / f"eq_p{page:03d}_{equation['index']}.png"
                crops[str(self._crop(pdf_path, page, equation["rect"], target, self.settings["ocr_dpi"], self.settings["ocr_pad_pt"]))] = equation["index"]
            found = self._read(python, self.url, [Path(path) for path in crops], self.settings["ocr_timeout_s"])
            return {crops[path]: text for path, text in found.items() if path in crops}
        return reader

    def close(self) -> None:
        """Stop the server this service started; one it found already running is left alone."""
        if self._pid is not None:
            self._stop(self._pid)
            self._pid = None
