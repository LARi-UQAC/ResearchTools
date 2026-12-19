# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-12

"""
Offline tests of formula_ocr.py (Issue #126, plan 44, owner 2026-12-12): every equation is read by an independent specialised model
(MinerU2.5, as pdf2md does). The processes are injected, so no server, no model and no second environment are needed. A missing
piece is a named refusal, never a silent skip (R8, R20). Fictitious files only (R34).
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import formula_ocr
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "pdf2md" / "scripts"))

import pdf2md_formula_worker as formula_ocr_worker  # noqa: E402
from formula_ocr import OcrUnavailable


def done(stdout="", stderr="", code=0):
    return SimpleNamespace(stdout=stdout, stderr=stderr, returncode=code)


class MainCloneTests(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def test_a_clone_is_its_own_main_clone_and_a_worktree_points_to_the_real_git_folder(self):
        main = self.tmp / "clone"
        (main / ".git" / "worktrees" / "w1").mkdir(parents=True)
        (main / ".git" / "worktrees" / "w1" / "commondir").write_text("../..", encoding="utf-8")
        worktree = main / ".worktrees" / "w1"
        (worktree / "sub").mkdir(parents=True)
        (worktree / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'w1'}", encoding="utf-8")
        self.assertEqual(formula_ocr.main_clone(worktree / "sub"), main.resolve())
        self.assertEqual(formula_ocr.main_clone(main / "x" if (main / "x").mkdir() is None else main), main.resolve())

    def test_a_folder_with_no_git_entry_is_refused(self):
        with self.assertRaises(OcrUnavailable):
            formula_ocr.main_clone(self.tmp / "nowhere")

    def test_the_interpreter_comes_from_the_environment_variable_or_the_main_clone_and_a_missing_one_is_named(self):
        python = self.tmp / "py.exe"
        python.write_text("", encoding="utf-8")
        self.assertEqual(formula_ocr.pdf2md_python({formula_ocr.ENV_PYTHON: str(python)}), python)
        with self.assertRaises(OcrUnavailable) as caught:
            formula_ocr.pdf2md_python({formula_ocr.ENV_PYTHON: str(self.tmp / "absent.exe")})
        self.assertIn("RT_PDF2MD_PYTHON", str(caught.exception))
        clone = self.tmp / "c"
        (clone / ".git").mkdir(parents=True)
        (clone / ".venv-pdf2md" / "Scripts").mkdir(parents=True)
        (clone / ".venv-pdf2md" / "Scripts" / "python.exe").write_text("", encoding="utf-8")
        self.assertEqual(formula_ocr.pdf2md_python({}, here=clone / "f.py"), clone.resolve() / ".venv-pdf2md" / "Scripts" / "python.exe")


class CropTests(unittest.TestCase):

    def setUp(self):
        import fitz
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        pdf = fitz.open()
        page = pdf.new_page()
        page.insert_text((100, 100), "y = k x", fontsize=14)
        self.pdf = self.tmp / "r.pdf"
        pdf.save(str(self.pdf))
        pdf.close()

    def test_an_equation_is_cut_by_its_rectangle_with_a_margin_at_the_resolution_asked(self):
        small = formula_ocr.crop_equation(self.pdf, 1, [95, 85, 150, 105], self.tmp / "a.png", 72, 0)
        big = formula_ocr.crop_equation(self.pdf, 1, [95, 85, 150, 105], self.tmp / "b.png", 144, 10)
        import fitz
        self.assertTrue(small.is_file())
        self.assertEqual(fitz.Pixmap(str(small)).width, 55)
        self.assertGreater(fitz.Pixmap(str(big)).width, 2 * 55)  # twice the dpi and a margin

    def test_a_page_outside_the_pdf_or_a_rectangle_outside_the_page_is_refused(self):
        with self.assertRaises(OcrUnavailable):
            formula_ocr.crop_equation(self.pdf, 9, [0, 0, 10, 10], self.tmp / "c.png", 72, 0)
        with self.assertRaises(OcrUnavailable):
            formula_ocr.crop_equation(self.pdf, 1, [900, 900, 950, 950], self.tmp / "d.png", 72, 0)


class ServerTests(unittest.TestCase):

    def test_the_health_route_says_whether_a_server_answers(self):
        class Answer:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
        seen = []
        self.assertTrue(formula_ocr.server_up("http://127.0.0.1:30000/", 1, get=lambda url, wait: seen.append(url) or Answer()))
        self.assertEqual(seen, ["http://127.0.0.1:30000/health"])
        def refuse(url, wait):
            raise OSError("down")
        self.assertFalse(formula_ocr.server_up("http://127.0.0.1:30000", 1, get=refuse))

    def test_the_launcher_report_gives_the_pid_and_every_failure_is_named(self):
        ok = done(json.dumps({"ok": True, "pid": 4242}))
        self.assertEqual(formula_ocr.start_server(Path("py"), 30000, Path("l.log"), 5, runner=lambda *a, **k: ok), 4242)
        bad = done(json.dumps({"ok": False, "error": "no model"}))
        with self.assertRaises(OcrUnavailable) as caught:
            formula_ocr.start_server(Path("py"), 30000, Path("l.log"), 5, runner=lambda *a, **k: bad)
        self.assertIn("no model", str(caught.exception))
        with self.assertRaises(OcrUnavailable):
            formula_ocr.start_server(Path("py"), 30000, Path("l.log"), 5, runner=lambda *a, **k: done("not json"))
        def timeout(*a, **k):
            raise subprocess.TimeoutExpired("x", 5)
        with self.assertRaises(OcrUnavailable):
            formula_ocr.start_server(Path("py"), 30000, Path("l.log"), 5, runner=timeout)

    def test_only_the_pid_given_is_stopped(self):
        seen = []
        formula_ocr.stop_server(4242, runner=lambda argv, **k: seen.append(argv) or done())
        self.assertIn("4242", seen[0])
        self.assertEqual(len(seen), 1)


class RecogniseTests(unittest.TestCase):

    def test_the_worker_json_gives_the_latex_of_each_crop_and_leaves_out_an_unread_one(self):
        out = json.dumps({"a.png": "y = k x", "b.png": "  ", "c.png": 3})
        found = formula_ocr.recognise(Path("py"), "http://127.0.0.1:30000", [Path("a.png"), Path("b.png"), Path("c.png")], 5,
                                      runner=lambda *a, **k: done(out))
        self.assertEqual(found, {"a.png": "y = k x"})

    def test_the_worker_output_is_read_whatever_code_page_the_worker_wrote_it_in(self):
        # Measured 2026-12-12 on R01 page 16: LaTeX with an accented letter went through the cp1252 pipe of the worker and the
        # parent's strict utf-8 decode died in its reader thread ("printed no JSON"), losing the page.
        seen = {}

        def runner(argv, **kwargs):
            seen.update(kwargs)
            return done(json.dumps({"a.png": "\\text{Temp\u00e9rature}"}))
        found = formula_ocr.recognise(Path("py"), "u", [Path("a.png")], 5, runner=runner)
        self.assertEqual(seen["errors"], "replace")
        self.assertEqual(found, {"a.png": "\\text{Temp\u00e9rature}"})

    def test_no_crop_makes_no_call(self):
        def never(*a, **k):
            raise AssertionError("called")
        self.assertEqual(formula_ocr.recognise(Path("py"), "u", [], 5, runner=never), {})

    def test_a_worker_that_fails_times_out_or_prints_no_json_is_named(self):
        with self.assertRaises(OcrUnavailable) as caught:
            formula_ocr.recognise(Path("py"), "u", [Path("a.png")], 5, runner=lambda *a, **k: done("", "ImportError: mineru_vl_utils", 1))
        self.assertIn("ImportError", str(caught.exception))
        with self.assertRaises(OcrUnavailable):
            formula_ocr.recognise(Path("py"), "u", [Path("a.png")], 5, runner=lambda *a, **k: done("garbage"))
        def timeout(*a, **k):
            raise subprocess.TimeoutExpired("x", 5)
        with self.assertRaises(OcrUnavailable):
            formula_ocr.recognise(Path("py"), "u", [Path("a.png")], 5, runner=timeout)


class ServiceTests(unittest.TestCase):
    SETTINGS = {"ocr_dpi": 300, "ocr_pad_pt": 4, "ocr_timeout_s": 9, "ocr_start_timeout_s": 7}

    def make(self, up=False, found=None, **extra):
        self.calls = []
        crop = lambda pdf, page, rect, dst, dpi, pad: self.calls.append(("crop", page, tuple(rect), dpi, pad)) or dst  # noqa: E731
        return formula_ocr.Service(self.SETTINGS, 30000, Path("py"), Path("l.log"), probe=lambda url, wait: up,
                                   start=lambda *a: self.calls.append(("start", a[1], a[3])) or 77,
                                   stop=lambda pid: self.calls.append(("stop", pid)),
                                   read=lambda python, url, images, timeout: self.calls.append(("read", url, timeout)) or (
                                       found if found is not None else {str(image): "x = 1" for image in images}),
                                   crop=crop, **extra)

    def test_the_server_starts_on_the_first_equation_and_the_reader_gives_the_latex_by_index(self):
        service = self.make()
        reader = service.reader_for(Path("r.pdf"), Path("rep"))
        self.assertEqual(self.calls, [])  # nothing starts until an equation is read
        found = reader(13, [{"index": 1, "rect": [1, 2, 3, 4]}, {"index": 2, "rect": [5, 6, 7, 8]}])
        self.assertEqual(found, {1: "x = 1", 2: "x = 1"})
        self.assertEqual(self.calls[0], ("start", 30000, 7))
        self.assertIn(("crop", 13, (1, 2, 3, 4), 300, 4), self.calls)
        self.assertIn(("read", "http://127.0.0.1:30000", 9), self.calls)

    def test_a_page_with_no_equation_rectangle_starts_nothing(self):
        service = self.make()
        self.assertEqual(service.reader_for(Path("r.pdf"), Path("rep"))(1, [{"index": 1, "rect": None}]), {})
        self.assertEqual(self.calls, [])

    def test_a_server_already_running_is_used_and_never_stopped(self):
        service = self.make(up=True)
        service.reader_for(Path("r.pdf"), Path("rep"))(1, [{"index": 1, "rect": [1, 2, 3, 4]}])
        service.close()
        self.assertNotIn("start", [call[0] for call in self.calls])
        self.assertNotIn("stop", [call[0] for call in self.calls])

    def test_close_stops_the_server_this_service_started_once(self):
        service = self.make()
        service.reader_for(Path("r.pdf"), Path("rep"))(1, [{"index": 1, "rect": [1, 2, 3, 4]}])
        service.close()
        service.close()
        self.assertEqual([call for call in self.calls if call[0] == "stop"], [("stop", 77)])

    def test_an_equation_with_no_rectangle_is_not_cropped_and_a_crop_the_worker_did_not_read_is_left_out(self):
        service = self.make(found={})
        found = service.reader_for(Path("r.pdf"), Path("rep"))(1, [{"index": 1, "rect": None}, {"index": 2, "rect": [1, 2, 3, 4]}])
        self.assertEqual(found, {})
        self.assertEqual([call for call in self.calls if call[0] == "crop"], [("crop", 1, (1, 2, 3, 4), 300, 4)])


class WorkerTests(unittest.TestCase):
    """Measured 2026-12-12 on R01: the MinerU server died on the first crop (Vulkan device lost) and the worker, which skipped
    every crop it could not read, answered an empty result: every equation of the page then read as unread, with no error."""

    def test_crops_that_read_are_kept_and_one_that_fails_does_not_lose_the_others(self):
        def extract(path):
            if path == "b":
                raise ConnectionError("down")
            return " x = 1 " if path == "a" else ""
        found, failed = formula_ocr_worker.read_crops(extract, ["a", "b", "c"])
        self.assertEqual((found, failed), ({"a": "x = 1"}, ["b"]))

    def test_every_crop_failing_is_an_exit_code_and_not_an_empty_answer(self):
        def extract(path):
            raise ConnectionError("down")
        found, failed = formula_ocr_worker.read_crops(extract, ["a", "b"])
        self.assertEqual((found, failed), ({}, ["a", "b"]))
        self.assertEqual(formula_ocr_worker.exit_code(found, failed, 2), formula_ocr_worker.EXIT_ALL_FAILED)
        self.assertEqual(formula_ocr_worker.exit_code({"a": "x"}, ["b"], 2), 0)
        self.assertEqual(formula_ocr_worker.exit_code({}, [], 2), 0)  # MinerU read nothing and nothing broke


class WorkerOutputTests(unittest.TestCase):
    def test_the_worker_prints_ascii_json_so_no_code_page_can_change_a_letter(self):
        line = formula_ocr_worker.format_output({"a.png": "\\text{Temp\u00e9rature}"})
        self.assertTrue(line.isascii())
        self.assertEqual(json.loads(line), {"a.png": "\\text{Temp\u00e9rature}"})


class UnloadTests(unittest.TestCase):
    """MinerU and an Ollama model cannot share the card (Vulkan ErrorDeviceLost, measured 2026-12-12): the loaded models are
    unloaded before the MinerU server starts, and the server is stopped after each page so the next model can load."""

    def test_every_loaded_model_is_unloaded_and_the_count_is_returned(self):
        posted = []
        get = lambda url, timeout: json.dumps({"models": [{"name": "a:1"}, {"name": "b:2"}]})  # noqa: E731
        post = lambda url, body, timeout: posted.append((url, body))  # noqa: E731
        self.assertEqual(formula_ocr.unload_ollama("http://h:1", 5, get=get, post=post), 2)
        self.assertEqual(posted, [("http://h:1/api/generate", {"model": "a:1", "keep_alive": 0}),
                                  ("http://h:1/api/generate", {"model": "b:2", "keep_alive": 0})])

    def test_no_daemon_means_nothing_to_unload_but_a_refused_unload_is_named(self):
        def down(url, timeout):
            raise OSError("refused")
        self.assertEqual(formula_ocr.unload_ollama("http://h:1", 5, get=down, post=lambda *a: None), 0)
        get = lambda url, timeout: json.dumps({"models": [{"name": "a:1"}]})  # noqa: E731

        def refuse(url, body, timeout):
            raise OSError("no")
        with self.assertRaises(OcrUnavailable):
            formula_ocr.unload_ollama("http://h:1", 5, get=get, post=refuse)

    def test_the_gpu_is_freed_before_the_server_starts_and_only_then(self):
        calls = []
        service = formula_ocr.Service(ServiceTests.SETTINGS, 30000, Path("py"), Path("l.log"), probe=lambda url, wait: False,
                                      start=lambda *a: calls.append("start") or 77, stop=lambda pid: calls.append("stop"),
                                      read=lambda python, url, images, timeout: {str(i): "x" for i in images},
                                      crop=lambda pdf, page, rect, dst, dpi, pad: dst, free_gpu=lambda: calls.append("free"))
        service.reader_for(Path("r.pdf"), Path("rep"))(1, [{"index": 1, "rect": [1, 2, 3, 4]}])
        service.reader_for(Path("r.pdf"), Path("rep"))(2, [{"index": 1, "rect": [1, 2, 3, 4]}])
        self.assertEqual(calls, ["free", "start"])  # one server and one unload for every page read, not one each (review round 1)
        service.close()
        self.assertEqual(calls, ["free", "start", "stop"])  # the driver stops it before any model runs again

    def test_a_server_already_running_is_left_and_nothing_is_unloaded(self):
        calls = []
        service = formula_ocr.Service(ServiceTests.SETTINGS, 30000, Path("py"), Path("l.log"), probe=lambda url, wait: True,
                                      read=lambda python, url, images, timeout: {str(i): "x" for i in images},
                                      crop=lambda pdf, page, rect, dst, dpi, pad: dst, free_gpu=lambda: calls.append("free"))
        service.reader_for(Path("r.pdf"), Path("rep"))(1, [{"index": 1, "rect": [1, 2, 3, 4]}])
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
