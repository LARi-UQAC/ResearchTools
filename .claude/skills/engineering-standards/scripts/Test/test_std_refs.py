# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-10

"""
Offline tests of std_refs: verdict validation, BibTeX, the LaTeX tables (first creation and
iteration with changes marks) and the report check. Fictitious standards only (R34).
"""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import std_common  # noqa: E402
import std_refs  # noqa: E402

CFG = std_common.load_config()
WHY = "La portée couvre les convoyeurs à bande fixes installés dans l'atelier du projet."


def record(key, designation, base, year, status="current", title="Titre fictif"):
    return {"schema": "engineering-standard/1", "provider": "csa", "key": key,
            "designation": designation, "base": base, "french": ":F" in designation,
            "edition": str(year)[2:], "title": title, "languages": "Français", "year": year,
            "publisher": "CSA", "pages": [10], "status": status, "edition_history": [],
            "preface_scope": "Cette norme s'applique aux convoyeurs fictifs.", "related": [],
            "url": "https://store.csastandards.org/fr/store/product/%s/" % key,
            "retrieved": "2026-12-10", "attempt": "background"}


def records():
    return {"csa2024z999": record("csa2024z999", "CSA Z999:F24", "Z999", 2024,
                                  title="Convoyeurs & 100 % sûrs"),
            "csa2018z999": record("csa2018z999", "Z999-18 (R2023)", "Z999", 2018, "withdrawn"),
            "csa2020z998": record("csa2020z998", "CSA Z998:F20", "Z998", 2020)}


def verdicts(**overrides):
    v = {"language": "fr", "standards": [
        {"key": "csa2024z999", "verdict": "required", "justification": WHY},
        {"key": "csa2020z998", "verdict": "not_required",
         "justification": "La portée exclut les convoyeurs mobiles, absents de ce projet."}]}
    v.update(overrides)
    return v


class ValidateTests(unittest.TestCase):
    def test_valid_set_has_no_error(self):
        self.assertEqual(std_refs.validate(records(), verdicts(), CFG), [])

    def test_each_defect_is_named(self):
        bad = verdicts(standards=[
            {"key": "csa2024z999", "verdict": "required", "justification": "court"},
            {"key": "csa2024z999", "verdict": "maybe", "justification": WHY},
            {"key": "csa1999z111", "verdict": "required", "justification": WHY},
            {"key": "csa2018z999", "verdict": "required", "justification": WHY}])
        errors = " | ".join(std_refs.validate(records(), bad, CFG))
        for part in ("shorter than", "given twice", "required or not_required",
                     "no evidence record", "withdrawn edition"):
            self.assertIn(part, errors)

    def test_withdrawn_edition_may_be_listed_as_not_required(self):
        v = verdicts(standards=[{"key": "csa2018z999", "verdict": "not_required",
                                 "justification": WHY}])
        self.assertEqual(std_refs.validate(records(), v, CFG), [])

    def test_unknown_language_is_refused(self):
        self.assertTrue(std_refs.validate(records(), verdicts(language="de"), CFG))


class BibTests(unittest.TestCase):
    def test_entries_are_complete_and_escaped(self):
        bib = std_refs.bib_entries(records(), verdicts(), CFG)
        self.assertIn("@techreport{csa2024z999,", bib)
        self.assertIn("@techreport{csa2020z998,", bib)
        self.assertIn(r"Convoyeurs \& 100 \% sûrs", bib)
        for field in ("author = {{Groupe CSA}}", "number = {CSA Z999:F24}", "year = {2024}",
                      "url = {https://store.csastandards.org/", "type = {Norme}",
                      "en vigueur"):
            self.assertIn(field, bib)
        self.assertNotIn("doi", bib.lower())


class RenderTests(unittest.TestCase):
    def test_first_creation_has_plain_rows_and_the_table_rules(self):
        tex = std_refs.render(records(), verdicts(), CFG)
        self.assertIn(r"\textbf{CSA Z999:F24}~\cite{csa2024z999}", tex)
        self.assertIn(r"\label{tab:normes-requises-projet}", tex)
        self.assertIn(r"\label{tab:normes-exclues-projet}", tex)
        self.assertIn(r"\rowcolor{black!10}", tex)
        self.assertNotIn(r"\added", tex)
        self.assertNotIn(r"\deleted", tex)

    def test_iteration_marks_added_and_deleted_rows(self):
        old = verdicts(standards=[{"key": "csa2020z998", "verdict": "required",
                                   "justification": WHY}])
        tex = std_refs.render(records(), verdicts(), CFG, previous=old)
        self.assertIn(r"\added{\textbf{CSA Z999:F24}~\cite{csa2024z999}}", tex)
        self.assertIn(r"\deleted{\textbf{CSA Z998:F20}~\cite{csa2020z998}}", tex)  # left required
        self.assertIn(r"\added{\textbf{CSA Z998:F20}~\cite{csa2020z998}}", tex)  # now excluded
        self.assertIn("changes", tex.splitlines()[1])

    def test_unchanged_row_is_not_marked_in_an_iteration(self):
        tex = std_refs.render(records(), verdicts(), CFG, previous=verdicts())
        self.assertNotIn(r"\added", tex)
        self.assertNotIn(r"\deleted", tex)


class CheckTests(unittest.TestCase):
    def test_findings_of_a_report(self):
        tex = "\n".join([
            r"La cellule respecte la norme CSA Z999-18 \cite{csa2018z999}.",
            r"% La norme CSA Z555:20 est en commentaire et ignorée.",
            r"Le convoyeur suit CSA Z777:22.",
            r"Voir aussi \cite{csa2020z998,otis2024diagnosis}.",
            r"Une clé inconnue \cite{csa2021z123}."])
        out = std_refs.check(tex, records(), verdicts(), CFG)
        kinds = sorted(f["kind"] for f in out["findings"])
        self.assertEqual(kinds, ["cited_not_required", "missing_citation", "not_fetched",
                                 "unknown_key", "withdrawn_edition"])
        withdrawn = next(f for f in out["findings"] if f["kind"] == "withdrawn_edition")
        self.assertEqual(withdrawn["current"], "CSA Z999:F24")
        self.assertFalse(any(m["base"] == "Z555" for m in out["mentions"]))
        self.assertFalse(any(c["key"] == "otis2024diagnosis" for c in out["cites"]))
        first = out["mentions"][0]
        self.assertIn("respecte la norme", first["sentence"])
        self.assertTrue(first["preface_scope"])

    def test_clean_report_has_no_finding(self):
        tex = r"La norme CSA Z999:F24 \cite{csa2024z999} s'applique."
        out = std_refs.check(tex, records(), verdicts(), CFG)
        self.assertEqual(out["findings"], [])

    def test_malformed_verdicts_are_reported_not_raised(self):
        # Review round 2, finding 7: a verdict with no key, a list as key and a verdicts
        # file that is a JSON list ended in a traceback instead of the documented exits.
        bad = verdicts(standards=[{"verdict": "required", "justification": WHY},
                                  {"key": ["csa2024z999"], "verdict": "required",
                                   "justification": WHY}])
        errors = " | ".join(std_refs.validate(records(), bad, CFG))
        self.assertIn("verdicts[0]: key must be a string", errors)
        self.assertIn("verdicts[1]: key must be a string", errors)
        out = std_refs.check("La norme CSA Z999:F24 s'applique.", records(), bad, CFG)
        self.assertEqual([f for f in out["findings"] if f["kind"] == "missing_citation"], [])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "normes.json"
            path.write_text("[1, 2]", encoding="utf-8")
            with self.assertRaises(std_refs.RefsError):
                std_refs.load_verdicts(path)

    def test_current_edition_published_a_year_later_is_not_withdrawn(self):
        # Review round 1, finding 1: the catalogue publication year (2025) differs from
        # the edition year written in the designation (:F24). Citing the current
        # edition by its designation must match the record, not flag it as withdrawn.
        recs = {"csa2024z999": record("csa2024z999", "CSA Z999:F24", "Z999", 2025)}
        tex = r"La norme CSA Z999:F24 \cite{csa2024z999} s'applique."
        out = std_refs.check(tex, recs, None, CFG)
        self.assertEqual(out["findings"], [])
        self.assertEqual(out["mentions"][0]["key"], "csa2024z999")

    def test_cited_withdrawn_edition_is_flagged_without_a_current_record(self):
        # Spec-vs-code finding C1: only the withdrawn edition was fetched, and the
        # report cites it. There is no current record to compare with, and the
        # finding must still be raised, with no current designation to name.
        recs = {"csa2018z999": record("csa2018z999", "Z999-18 (R2023)", "Z999", 2018,
                                      "withdrawn")}
        out = std_refs.check("La norme CSA Z999-18 s'applique.", recs, None, CFG)
        found = [f for f in out["findings"] if f["kind"] == "withdrawn_edition"]
        self.assertEqual(len(found), 1)
        self.assertIsNone(found[0]["current"])


class CliTests(unittest.TestCase):
    def _run(self, argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = std_refs.main(argv)
        return code, json.loads(buf.getvalue())

    def _tree(self, tmp):
        refs = Path(tmp) / "refs"
        refs.mkdir()
        for key, rec in records().items():
            (refs / (key + ".json")).write_text(json.dumps(rec), encoding="utf-8")
        (refs / "other.json").write_text("{}", encoding="utf-8")  # not a record, skipped
        v = Path(tmp) / "normes.json"
        v.write_text(json.dumps(verdicts()), encoding="utf-8")
        return refs, v

    def test_render_and_bib_write_only_without_dry_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            refs, v = self._tree(tmp)
            out = Path(tmp) / "generated" / "normes.tex"
            code, rep = self._run(["render", "--refs", str(refs), "--verdicts", str(v),
                                   "--out", str(out), "--dry-run"])
            self.assertEqual((code, out.exists()), (0, False))
            code, rep = self._run(["bib", "--refs", str(refs), "--verdicts", str(v),
                                   "--out", str(Path(tmp) / "normes.bib")])
            self.assertEqual(code, 0)
            self.assertTrue((Path(tmp) / "normes.bib").exists())

    def test_invalid_verdicts_exit_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            refs, v = self._tree(tmp)
            v.write_text(json.dumps(verdicts(language="de")), encoding="utf-8")
            code, rep = self._run(["validate", "--refs", str(refs), "--verdicts", str(v)])
            self.assertEqual(code, 1)
            self.assertFalse(rep["ok"])

    def test_check_strict_and_missing_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            refs, v = self._tree(tmp)
            report = Path(tmp) / "r.tex"
            report.write_text("Rien ici.", encoding="utf-8")
            code, rep = self._run(["check", str(report), "--refs", str(refs),
                                   "--verdicts", str(v), "--strict"])
            self.assertEqual(code, 1)  # the required standard is never cited
            code, rep = self._run(["check", str(report), "--refs", str(refs)])
            self.assertEqual(code, 0)
            code, rep = self._run(["validate", "--refs", str(Path(tmp) / "absent")])
            self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
