# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-10-02

"""
test_render.py - offline tests for render.py.

Proves: RenderSettings validation (D10 - no hardcoded ref_year/window),
window_caption, the financement cumul driven by settings, non-mutation of
caller data, extras read only from the data folder (never WP_SKILL_DIR),
section exclusions covering every section including services and
distinctions (fixing the defect where only financement/implications could
be excluded), the D2 phq refusal inside render_entry, the D12 media-link
placement fix, and the render_phq contract (numbering, six-year window,
alumni ordering, owner_name parameter, required-key refusal).
"""
import copy
import tempfile
import unittest
from pathlib import Path

import _fixtures  # noqa: F401
from _fixtures import (
    make_data_dir,
    settings as _settings,
    grant as _grant,
    implication as _implication,
    media as _media,
    entreprise as _entreprise,
    evenement as _evenement,
    prix as _prix,
    contribution_cle as _contribution_cle,
    student as _student,
)

import wp_errors
import render


class TestRenderSettings(unittest.TestCase):
    def test_settings_required(self):
        mapping = {
            "ref_year": 2026,
            "recent_window": 6,
            "recent_label": "Six dernières années",
            "excluded_funding_statuses": [],
        }
        for key in list(mapping.keys()):
            partial = {k: v for k, v in mapping.items() if k != key}
            with self.assertRaises(wp_errors.WpRefusal) as ctx:
                render.load_render_settings(partial, "mapping.yaml")
            self.assertIn(key, str(ctx.exception))

    def test_settings_types(self):
        base = {
            "ref_year": 2026,
            "recent_window": 6,
            "recent_label": "Six dernières années",
            "excluded_funding_statuses": [],
        }
        bad_window = dict(base, recent_window=0)
        with self.assertRaises(wp_errors.WpRefusal):
            render.load_render_settings(bad_window, "mapping.yaml")
        bad_year = dict(base, ref_year="2026")
        with self.assertRaises(wp_errors.WpRefusal):
            render.load_render_settings(bad_year, "mapping.yaml")

    def test_window_caption(self):
        settings = _settings(ref_year=2030, window=5, label="Cinq dernières années")
        self.assertEqual(render.window_caption(settings), "Cinq dernières années (2026–2030)")


class TestFinancementCumul(unittest.TestCase):
    def test_cumul_counts_and_amounts(self):
        items = [_grant("Projet fictif A", "2024/1", "2026/1", "Obtenu", "100000"),
                 _grant("Projet fictif B", "2010/1", "2015/1", "Terminé", "50000")]
        recent_html, history_html = render.render_financement(items, _settings())
        self.assertIn("2 subventions au total", recent_html)
        self.assertIn("150 000", recent_html)
        self.assertIn("1 subventions", recent_html)
        self.assertIn("Projet fictif A", recent_html)
        self.assertIn("Projet fictif B", history_html)

    def test_caption_follows_settings(self):
        items = [_grant()]
        recent_html, _ = render.render_financement(items, _settings(ref_year=2030, window=6))
        self.assertIn("(2025–2030)", recent_html)
        self.assertNotIn("2021", recent_html)

    def test_no_hardcoded_window_in_source(self):
        source = Path(render.__file__).read_text(encoding="utf-8")
        self.assertNotIn("2021–2026", source)
        self.assertNotIn("2026 - 6", source)

    def test_multi_funder_grant_sums_amounts_and_names_both(self):
        # M5/Q3 (PR #50 review, owner decision 2026-10-16): reading only
        # sources[0] understated a multi-funder grant and dropped the
        # second funder entirely.
        grant_two_sources = _grant("Projet Fictif Multi", "2024/1", "2026/1", "Obtenu", "60000")
        grant_two_sources["sources"].append(
            {
                "organisme": "Second Organisme Fictif",
                "programme": "Second Programme Fictif",
                "montant_total": "40000",
                "portion_recue": "",
                "competitif": "Oui",
            }
        )
        recent_html, _ = render.render_financement([grant_two_sources], _settings())
        self.assertIn("Organisme Fictif", recent_html)
        self.assertIn("Second Organisme Fictif", recent_html)
        self.assertIn("100 000", recent_html)  # cumul and per-grant total both sum

    def test_multi_funder_partial_portion_shown_per_source(self):
        # code-review finding (PR #50 round 3, re-review): the multi-source
        # breakdown built its per-source amount with fmt_amount() directly
        # instead of _source_amount(), silently dropping the "(portion :
        # X)" caveat that a single-source grant already shows when only
        # part of a committed amount has actually been received.
        grant_two_sources = _grant("Projet Fictif Portion", "2024/1", "2026/1", "Obtenu", "60000")
        grant_two_sources["sources"][0]["portion_recue"] = "30000"
        grant_two_sources["sources"].append(
            {
                "organisme": "Second Organisme Fictif",
                "programme": "Second Programme Fictif",
                "montant_total": "40000",
                "portion_recue": "",
                "competitif": "Oui",
            }
        )
        recent_html, _ = render.render_financement([grant_two_sources], _settings())
        self.assertIn("portion : 30 000", recent_html)

    def test_single_source_grant_rendering_unchanged(self):
        items = [_grant(montant="100000")]
        recent_html, _ = render.render_financement(items, _settings())
        self.assertIn("100 000", recent_html)
        self.assertNotIn(" : 100 000 $ (", recent_html)  # no per-source breakdown for one source


class TestEditorialOptIn(unittest.TestCase):
    def test_editorial_texts_applied_when_opted_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(
                tmp,
                {
                    "config/contributions.yaml": "contributions:\n  Projet fictif A: 'Texte éditorial fictif.'\n"
                },
            )
            data = {"financement": [_grant("Projet fictif A")]}
            entry = {"cv_path": "financement", "renderer": "financement", "editorial_texts": True}
            recent, _, notes = render.render_entry(entry, data, data_dir, _settings())
            self.assertIn("Texte éditorial fictif", recent)

    def test_editorial_on_without_file_notes(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(tmp, {})
            data = {"financement": [_grant("Projet fictif A")]}
            entry = {"cv_path": "financement", "renderer": "financement", "editorial_texts": True}
            _, _, notes = render.render_entry(entry, data, data_dir, _settings())
            self.assertTrue(any("contributions.yaml" in n for n in notes))


class TestExtrasAndMutation(unittest.TestCase):
    def test_extras_from_data_dir_only(self):
        import unittest.mock as mock

        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(
                tmp,
                {
                    "config/implications_extra.yaml": "- categorie: comite\n  nom: Comité Extra Fictif\n  role: Membre\n  organisation: ''\n  debut: '2020/1'\n  fin: ''\n  description: ''\n"
                },
            )
            decoy_dir = Path(tmp) / "decoy"
            decoy_dir.mkdir()
            (decoy_dir / "config").mkdir()
            (decoy_dir / "config" / "implications_extra.yaml").write_text(
                "- categorie: comite\n  nom: Decoy\n  role: Membre\n  organisation: ''\n  debut: ''\n  fin: ''\n  description: ''\n",
                encoding="utf-8",
            )
            data = {"implications": [_implication("Comité Fictif Alpha")]}
            entry = {"cv_path": "implications", "renderer": "implications"}
            with mock.patch.dict("os.environ", {"WP_SKILL_DIR": str(decoy_dir)}):
                recent, history, notes = render.render_entry(entry, data, data_dir, _settings())
            combined = recent + history
            self.assertIn("Comité Extra Fictif", combined)
            self.assertNotIn("Decoy", combined)

    def test_input_not_mutated(self):
        settings = _settings()
        for fn, items in (
            (render.render_financement, [_grant()]),
            (render.render_implications, [_implication()]),
            (render.render_services, [_media(), _entreprise(), _evenement()]),
        ):
            snapshot = copy.deepcopy(items)
            fn(items, settings)
            self.assertEqual(items, snapshot)
        distinctions_data = {"prix": [_prix()], "contributions_cles": [_contribution_cle()]}
        snapshot = copy.deepcopy(distinctions_data)
        render.render_distinctions(distinctions_data, "prix", settings)
        self.assertEqual(distinctions_data, snapshot)
        students = [_student()]
        snapshot = copy.deepcopy(students)
        render.render_phq(students, settings, "Professeure Exemple")
        self.assertEqual(students, snapshot)


class TestExtraValidation(unittest.TestCase):
    """M3 (PR #50 review): a malformed *_extra.yaml must be refused by
    name, not raise a bare KeyError/AttributeError deep inside a renderer."""

    def test_implications_extra_missing_key_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(
                tmp, {"config/implications_extra.yaml": "- categorie: comite\n  nom: X\n"}
            )
            data = {"implications": [_implication()]}
            entry = {"cv_path": "implications", "renderer": "implications"}
            with self.assertRaises(wp_errors.WpRefusal) as ctx:
                render.render_entry(entry, data, data_dir, _settings())
            self.assertIn("implications_extra.yaml", str(ctx.exception))
            self.assertIn("role", str(ctx.exception))

    def test_services_extra_missing_key_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(
                tmp, {"config/services_extra.yaml": "- type: entreprise\n  organisation: X\n"}
            )
            data = {"services_communaute": [_media()]}
            entry = {"cv_path": "services_communaute", "renderer": "services"}
            with self.assertRaises(wp_errors.WpRefusal) as ctx:
                render.render_entry(entry, data, data_dir, _settings())
            self.assertIn("services_extra.yaml", str(ctx.exception))

    def test_services_extra_unknown_type_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(
                tmp, {"config/services_extra.yaml": "- type: bogus\n"}
            )
            data = {"services_communaute": [_media()]}
            entry = {"cv_path": "services_communaute", "renderer": "services"}
            with self.assertRaises(wp_errors.WpRefusal) as ctx:
                render.render_entry(entry, data, data_dir, _settings())
            self.assertIn("bogus", str(ctx.exception))

    def test_distinctions_extra_missing_key_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(
                tmp, {"config/distinctions_extra.yaml": "- nom: Prix X\n  organisation: Y\n"}
            )
            data = {"distinctions": {"prix": [_prix()], "contributions_cles": []}}
            entry = {"cv_path": "distinctions", "renderer": "distinctions", "subkey": "prix"}
            with self.assertRaises(wp_errors.WpRefusal) as ctx:
                render.render_entry(entry, data, data_dir, _settings())
            self.assertIn("distinctions_extra.yaml", str(ctx.exception))

    def test_extra_file_as_mapping_instead_of_list_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(
                tmp, {"config/implications_extra.yaml": "categorie: comite\nnom: X\n"}
            )
            data = {"implications": [_implication()]}
            entry = {"cv_path": "implications", "renderer": "implications"}
            with self.assertRaises(wp_errors.WpRefusal) as ctx:
                render.render_entry(entry, data, data_dir, _settings())
            self.assertIn("implications_extra.yaml", str(ctx.exception))

    def test_extra_record_not_a_mapping_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(
                tmp, {"config/implications_extra.yaml": "- just a string\n"}
            )
            data = {"implications": [_implication()]}
            entry = {"cv_path": "implications", "renderer": "implications"}
            with self.assertRaises(wp_errors.WpRefusal) as ctx:
                render.render_entry(entry, data, data_dir, _settings())
            self.assertIn("record 0", str(ctx.exception))

    def test_well_formed_extra_still_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(
                tmp,
                {
                    "config/implications_extra.yaml": (
                        "- categorie: comite\n  nom: Comité Extra\n  role: Membre\n"
                        "  organisation: ''\n  debut: '2020/1'\n  fin: ''\n  description: ''\n"
                    )
                },
            )
            data = {"implications": [_implication()]}
            entry = {"cv_path": "implications", "renderer": "implications"}
            recent, history, notes = render.render_entry(entry, data, data_dir, _settings())
            self.assertIn("Comité Extra", recent + history)


class TestExclusions(unittest.TestCase):
    def test_exclusions_services_each_type(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(
                tmp,
                {
                    "config/exclusions.yaml": (
                        "services_communaute:\n"
                        "  - Entrevue fictive\n"
                        "  - Entreprise Fictif Gamma\n"
                        "  - Évènement Fictif Delta\n"
                    )
                },
            )
            data = {"services_communaute": [_media(), _entreprise(), _evenement()]}
            entry = {"cv_path": "services_communaute", "renderer": "services"}
            recent, history, notes = render.render_entry(entry, data, data_dir, _settings())
            self.assertNotIn("Entrevue fictive", recent + history)
            self.assertNotIn("Entreprise Fictif Gamma", recent + history)
            self.assertNotIn("Évènement Fictif Delta", recent + history)
            self.assertTrue(any("3 dossier" in n for n in notes))

    def test_exclusions_distinctions(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(
                tmp, {"config/exclusions.yaml": "distinctions:\n  - Prix Fictif Epsilon\n"}
            )
            data = {"distinctions": {"prix": [_prix()], "contributions_cles": []}}
            entry = {"cv_path": "distinctions", "renderer": "distinctions", "subkey": "prix"}
            recent, history, notes = render.render_entry(entry, data, data_dir, _settings())
            self.assertNotIn("Prix Fictif Epsilon", recent + history)

    def test_excluded_funding_status(self):
        data = {"financement": [_grant("Projet fictif A", statut="Obtenu"), _grant("Projet fictif B", statut="En cours d'évaluation")]}
        entry = {"cv_path": "financement", "renderer": "financement"}
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(tmp, {})
            recent, history, notes = render.render_entry(
                entry, data, data_dir, _settings(excluded=["En cours d'évaluation"])
            )
            self.assertNotIn("Projet fictif B", recent + history)


class TestRenderEntryGuards(unittest.TestCase):
    def test_phq_refused_in_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(tmp, {})
            entry = {"cv_path": "financement", "renderer": "phq"}
            with self.assertRaises(wp_errors.WpRefusal) as ctx:
                render.render_entry(entry, {"financement": []}, data_dir, _settings())
            self.assertIn("ThesisTracker", str(ctx.exception))

    def test_unknown_renderer_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(tmp, {})
            entry = {"cv_path": "financement", "renderer": "bogus"}
            with self.assertRaises(wp_errors.WpRefusal):
                render.render_entry(entry, {"financement": []}, data_dir, _settings())

    def test_missing_cv_path_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(tmp, {})
            entry = {"cv_path": "nope", "renderer": "financement"}
            with self.assertRaises(wp_errors.WpSyncError):
                render.render_entry(entry, {"financement": []}, data_dir, _settings())

    def test_history_static_escape_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = make_data_dir(tmp, {})
            entry = {"cv_path": "financement", "renderer": "financement", "history_static": "../x.md"}
            with self.assertRaises(wp_errors.WpRefusal):
                render.render_entry(entry, {"financement": []}, data_dir, _settings())


class TestServicesMediaLink(unittest.TestCase):
    def test_media_link_outside_strong(self):
        recent, _ = render.render_services([_media()], _settings())
        self.assertNotIn('<strong><a', recent)
        import re

        for match in re.finditer(r"<strong>.*?</strong>", recent, re.DOTALL):
            self.assertNotIn("<a", match.group(0))
        self.assertIn('</strong> <a href="https://example.org/a">lien</a>', recent)


class TestPhq(unittest.TestCase):
    def test_phq_numbering_with_interrupted_gap(self):
        students = [
            _student("Étudiante Témoin Un", debut="2018/1", statut="Interrompu"),
            _student("Étudiante Témoin Deux", debut="2019/1", statut="En cours"),
        ]
        recent, history, notes = render.render_phq(students, _settings(), "Professeure Exemple")
        self.assertIn("Étudiante Témoin Deux", recent)
        self.assertNotIn("Étudiante Témoin Un", recent)
        self.assertNotIn("Étudiante Témoin Un", history)
        self.assertTrue(any("Interrompu" in n for n in notes))

    def test_phq_cumul_counts(self):
        students = [_student("Un", type_diplome="Doctorat"), _student("Deux", type_diplome="Maîtrise avec mémoire", statut="Terminé", fin="2025/1")]
        recent, _, _ = render.render_phq(students, _settings(), "Professeure Exemple")
        self.assertIn("2 supervisions au total", recent)

    def test_phq_six_year_excludes_interrupted(self):
        students = [_student("Un", statut="Interrompu", fin="2025/1")]
        recent, _, _ = render.render_phq(students, _settings(), "Professeure Exemple")
        self.assertIn("0 supervisions", recent)

    def test_phq_alumni_chronological(self):
        students = [
            _student("Récent", debut="2019/1", statut="Terminé", fin="2025/1"),
            _student("Ancien", debut="2015/1", statut="Terminé", fin="2025/2"),
        ]
        recent, _, _ = render.render_phq(students, _settings(), "Professeure Exemple")
        self.assertLess(recent.index("Ancien"), recent.index("Récent"))

    def test_phq_owner_name_parameter(self):
        students = [_student()]
        recent, _, _ = render.render_phq(students, _settings(), "Professeure Exemple")
        self.assertIn("Professeure Exemple", recent)
        source = Path(render.__file__).read_text(encoding="utf-8")
        # The holder and the author of a file are named by its licence header (R40), not by its code.
        source = "\n".join(line for line in source.splitlines() if "SPDX-File" not in line)
        self.assertNotIn("Otis", source)

    def test_phq_titre_professionnel_only_without_degree_title(self):
        students = [_student(type_diplome="Baccalauréat", titre_professionnel="ing.")]
        recent, _, _ = render.render_phq(students, _settings(), "Professeure Exemple")
        self.assertIn("ing.", recent)

    def test_phq_codirecteur_shown(self):
        students = [_student(codirecteur="Collègue Fictif")]
        recent, _, _ = render.render_phq(students, _settings(), "Professeure Exemple")
        self.assertIn("codirection : Collègue Fictif", recent)

    def test_phq_missing_key_refused(self):
        bad = [{"etudiant": "Sans Titre"}]
        with self.assertRaises(wp_errors.WpSyncError) as ctx:
            render.render_phq(bad, _settings(), "Professeure Exemple")
        self.assertIn("type_diplome", str(ctx.exception))
        self.assertIn("0", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
