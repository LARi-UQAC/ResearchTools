# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-22

"""
test_update_rehearsal.py - the end-to-end rehearsal of the recurring
update mode (plan 5, task 5, owner decision 6): LOCAL on fictitious data
against a MOCKED WordPress (FakeClient everywhere, zero network), the
whole chain an automated single-record update runs -

    seed -> update_entry.add (one record of each type) -> preview --today
    -> push dry-run -> push --apply -> push --apply again (unchanged)
    -> preview/push at a rolled-forward --today -> drift anomaly on a
    hand edit (stop-and-ask, zero PUT)

and the checklist plan5.md task 5 names: every rendered block right, the
editor readable (one entry per line; the markers/replace block stays
condensed - the STATED limitation, pinned as expected behaviour, not a
bug), and NO withheld value anywhere - pages, request bodies, reports,
backups, state.json (plan 3's CANARY discipline: report rows carry ids and
fields only).

TestConfidentialityCounts (plan5.md agent step 4: the report carries the
withheld-record and private-field COUNTS) is the plan-5 new behaviour; it
was measured failing on the pre-plan-5 code before the counts shipped.
"""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

import _fixtures  # noqa: F401  (sys.path bootstrap)
from _fixtures import FakeClient, make_data_dir, settings as _settings

import yaml

import dataset
import preview
import push_wp
import seed_dataset
import update_entry
from test_dataset import CANARY, write_dataset  # noqa: F401


# Ref year 2026, window 6 -> recent spans 2021..2026; at --today 2027 the
# window start is 2022, so AGED-NOM (fin 2021-06) rolls recent->history.
TODAY0 = "2026-06-01"
TODAY1 = "2027-06-01"

# Unique withheld strings (structurally absent; the sweep proves it). The
# withheld phq record's other fields deliberately MATCH the published
# student at the same field path (statut/role/type_diplome): the shared-
# value exemption then reports them exempt instead of accusing an
# innocent page (plan 1's R8 discipline, exercised by the real chain).
OCCULTE = "Etudiante Woit Occulte"            # publish:false record, etudiant
ARMATURE = "Armature Invisible du Bras"       # publish:false record, titre_projet
CODIRECTEUR_CACHE = "Codirecteur Cache Privativement"  # private field (phq)

_MIGRATION_HEADER = (
    "site: https://portfolio.example.org/researcher\n"
    "ref_year: 2026\nrecent_window: 6\n"
    'recent_label: "{window} dernieres annees"\n'
    "excluded_funding_statuses: []\n"
)
_CV_ENTRIES = (
    "  - cv_path: financement\n    page_id: 101\n    mode: split\n"
    "    renderer: financement\n"
    "    recent_marker: fin-r\n    history_marker: fin-h\n"
    "  - cv_path: implications\n    page_id: 102\n    mode: split\n"
    "    renderer: implications\n"
    "    recent_marker: imp-r\n    history_marker: imp-h\n"
    "  - cv_path: services_communaute\n    page_id: 103\n    mode: split\n"
    "    renderer: services\n"
    "    recent_marker: svc-r\n    history_marker: svc-h\n"
    "  - cv_path: distinctions\n    page_id: 104\n    mode: split\n"
    "    renderer: distinctions\n    subkey: prix\n"
    "    recent_marker: dist-r\n    history_marker: dist-h\n"
)
_DATASET_ENTRIES = _CV_ENTRIES.replace("    renderer:", "    source: dataset\n    renderer:")
_PHQ_ENTRY = (
    "  - cv_path: supervision\n    page_id: 106\n    mode: split\n"
    "    source: dataset\n    renderer: phq\n    owner_name: Professeure Fictive\n"
    "    recent_marker: phq-r\n    history_marker: phq-h\n"
)
_MARKERS_ENTRY = (
    "  - cv_path: mentions\n    page_id: 107\n    mode: markers\n"
    "    marker: mentions\n"
)

MIGRATION_MAPPING = _MIGRATION_HEADER + "entries:\n" + _CV_ENTRIES
UPDATE_MAPPING = _MIGRATION_HEADER + "entries:\n" + _DATASET_ENTRIES + _PHQ_ENTRY + _MARKERS_ENTRY

# One-time stand-in for the researcher's migrated page state: marker pairs
# with empty inner content (the seeding's owner go already happened).
_EMPTY_PAGE_FMT = "".join(
    "<!-- cvsync:%s --><!-- /cvsync:%s -->" % (r, r)
    for r in ("fin-r", "fin-h", "imp-r", "imp-h", "svc-r", "svc-h",
              "dist-r", "dist-h", "phq-r", "phq-h"))
_EMPTY_PAGES = {101: _EMPTY_PAGE_FMT, 102: _EMPTY_PAGE_FMT, 103: _EMPTY_PAGE_FMT,
                104: _EMPTY_PAGE_FMT, 106: _EMPTY_PAGE_FMT,
                107: "<!-- cvsync:mentions --><!-- /cvsync:mentions -->"}

CV_DOC = {
    "financement": [
        {"titre": "Subvention Du CV", "type": "Subvention", "statut": "Obtenue",
         "role": "Chercheur principal", "debut": "2024-01", "fin": "2027-12",
         "sources": [{"organisme": "Organisme Fictif", "programme": "Programme Fictif",
                      "montant_total": "450000", "portion_recue": "450000",
                      "competitif": "Oui"}],
         "cochercheurs": []},
    ],
    "implications": [
        {"categorie": "comite", "nom": "Comite Du CV", "role": "Membre",
         "organisation": "Org A", "debut": "2024-01", "fin": "2025-06",
         "description": ""},
    ],
    "services_communaute": [
        {"type": "media", "sujet": "Entrevue Semee", "diffuseur": "Emission Fictive",
         "chaine": "Chaine Fictive", "date": "2024-03"},
    ],
    "distinctions": {
        "prix": [{"nom": "Prix Seme", "organisation": "Org B", "debut": "2021-01",
                  "fin": "2024-01", "montant": "", "description": ""}],
        "contributions_cles": [],
    },
    # nobody's renderer reads it; the markers entry's block is its to_html
    # dump (the generic mode the readable-HTML limitation names).
    "mentions": ["Revue de presse Fictive Alpha", "Revue de presse Fictive Beta"],
}

ADDS = [
    # one record of each of the five types, plus the withheld record the
    # checklist names. Fields marked private:/publish:false are the
    # rehearsal's confidentiality cases (ids below are the ones asserted).
    ("financement", {
        "id": "grant-rehearsal-2026", "titre": "Subvention Rehearsale Une",
        "debut": "2025-09", "fin": "2028-08", "role": "Chercheur principal",
        "statut": "Obtenue",
        "sources": [{"organisme": CANARY, "programme": "Programme Fictif",
                     "montant_total": "120000", "portion_recue": "0",
                     "competitif": "Oui"}],
        "private": {"sources": {"organisme": True}},
    }),
    ("implications", {
        "id": "imp-agee-roulee", "categorie": "comite", "nom": "Comite Age Qui Roule",
        "role": "Membre", "organisation": "Org K", "debut": "2015-01", "fin": "2021-06",
    }),
    ("services", {
        "id": "svc-media-2025", "type": "media", "sujet": "Entrevue Rehearsale",
        "diffuseur": "Radio Fictive Rehearsale", "chaine": "Chaine Rehearsale",
        "date": "2025-11-03",
    }),
    ("distinctions", {
        "id": "dist-prix-2025", "subkey": "prix", "nom": "Prix Rehearsal",
        "organisation": "Org L", "debut": "2025-01", "fin": "2025-06",
        "montant": "", "description": "",
    }),
    ("phq", {
        "id": "stu-public-sans-consentement", "publish": True,
        "etudiant": "Etudiant Public Sans Bloc", "type_diplome": "Doctorat",
        "statut": "En cours", "debut": "2024-09", "fin": "",
        "role": "Directeur de recherche", "titre_projet": "Projet Visible Rehearsal",
        "codirecteur": CODIRECTEUR_CACHE, "private": {"codirecteur": True},
    }),
    ("phq", {
        "id": "stu-avec-consentement", "publish": True,
        "etudiant": "Etudiante Valide Consentement", "type_diplome": "Doctorat",
        "statut": "En cours", "debut": "2023-09", "fin": "",
        "role": "Directeur de recherche", "titre_projet": "Bras Releveur Visible",
        "consent": {"given": True, "date": "2023-09-01", "source": "formulaire d'entree"},
    }),
    ("phq", {
        "id": "stu-retenu-non-publie", "publish": False,
        "etudiant": OCCULTE, "type_diplome": "Doctorat", "statut": "En cours",
        "debut": "2022-09", "fin": "", "role": "Directeur de recherche",
        "titre_projet": ARMATURE,
    }),
]

WITHHELD_STRINGS = (CANARY, OCCULTE, ARMATURE, CODIRECTEUR_CACHE)


def _run(fn, argv, **kw):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = fn(argv, **kw)
    return code, out.getvalue(), err.getvalue()


class Rehearsal:
    """The chain's stages, callable in order; every artifact the run
    produced is kept for the withheld-value sweep (F9c proven once,
    exhaustively, over the WHOLE rehearsal)."""

    def __init__(self, tmp):
        self.tmp = tmp
        self.data = Path(make_data_dir(tmp, {
            "cihr.json": json.dumps(CV_DOC, ensure_ascii=False),
            "config/mapping.yaml": UPDATE_MAPPING,
            "config/mapping_seed.yaml": MIGRATION_MAPPING,
        }))
        self.artifacts = []          # every stdout/stderr/page/body string
        self.client = None

    def seed(self):
        code, out, err = _run(seed_dataset.main,
                              ["--data-dir", str(self.data),
                               "--mapping", "config/mapping_seed.yaml",
                               "--yes", "--json", "--today", TODAY0],
                              environ=os.environ)
        self.artifacts += [out, err]
        assert code == 0, out + err
        return json.loads(out)

    def add_all(self):
        for entry_type, rec in ADDS:
            rel = "incoming/%s.yaml" % rec["id"]
            (self.data / "incoming").mkdir(exist_ok=True)
            (self.data / rel).write_text(
                yaml.safe_dump(rec, allow_unicode=True), encoding="utf-8")
            code, out, err = _run(update_entry.main,
                                  ["add", "--type", entry_type,
                                   "--data-dir", str(self.data),
                                   "--record", rel, "--yes", "--json"])
            self.artifacts += [out, err]
            assert code == 0, out + err

    def pages(self):
        self.client = FakeClient(pages=dict(_EMPTY_PAGES))
        return self.client

    def preview(self, today):
        code, out, err = _run(preview.main,
                              ["--data-dir", str(self.data), "--today", today, "--json"],
                              environ={})
        self.artifacts += [out, err]
        assert code == 0, out + err
        return out

    def push(self, today, *flags):
        argv = ["--data-dir", str(self.data), "--today", today, "--json"] + list(flags)
        code, out, err = _run(push_wp.main, argv, environ={},
                              client_factory=lambda *a: self.client)
        self.artifacts += [out, err]
        for got in self.client.gets:
            self.artifacts.append(json.dumps(got, ensure_ascii=False, default=str))
        for put in self.client.puts:
            self.artifacts.append(json.dumps(put, ensure_ascii=False, default=str))
        return code, out, err

    def sweep(self):
        """No withheld value in ANYTHING the rehearsal produced, nor in
        what the chain left on disk (pages, backups, state.json)."""
        for page_id, content in self.client.pages.items():
            self.artifacts.append(content)
        for backup in sorted((self.data / "backups").glob("*")):
            self.artifacts.append(backup.read_text(encoding="utf-8"))
        state = self.data / "dataset" / "state.json"
        if state.is_file():
            self.artifacts.append(state.read_text(encoding="utf-8"))
        for text in self.artifacts:
            for needle in WITHHELD_STRINGS:
                self.assertNotIn(needle, text)

    def assertNotIn(self, needle, text):
        # tiny shim so Rehearsal works outside a TestCase (kept symmetric
        # with the suite's assertion message)
        assert needle not in text, "withheld value leaked into an artifact"

    def block(self, page_id, marker):
        return push_wp.block_inner(self.client.pages[page_id], marker) or ""


class TestUpdateRehearsal(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_full_chain_rehearsal(self):
        r = Rehearsal(self._tmp.name)
        # --- seed: the one-time gate, equivalence proven (plan 3) --------
        seed_report = r.seed()
        self.assertEqual(seed_report["equivalence"]["status"], "equivalent")
        r.pages()

        # --- update: one record of each type + the withheld one ---------
        r.add_all()
        loaded = dataset.load_dataset(r.data)
        self.assertEqual(len(loaded["phq"]), 3)

        # --- preview (internal check): formatting_only rows, ids only ---
        report = json.loads(r.preview(TODAY0))
        self.assertTrue(report["formatting_only"])
        self.assertTrue(all(v is True for v in report["formatting_only"].values()))
        self.assertIn("102 [implications:recent]", report["formatting_only"])
        self.assertEqual(report["consent_signal"], ["stu-public-sans-consentement"])
        self.assertEqual([e["rolled"] for e in report["entries"]], [[] for _ in report["entries"]])

        # --- dry-run (internal check): planned changes, zero PUT -------
        code, out, err = r.push(TODAY0)
        self.assertEqual(code, 0, out + err)
        dry = json.loads(out)
        self.assertEqual(dry["apply"], False)
        self.assertEqual(r.client.puts, [])
        self.assertTrue(all(p["status"] == "would-change" for p in dry["pages"]))

        # --- apply once: baseline established, writes verified ----------
        code, out, err = r.push(TODAY0, "--apply", "--yes")
        self.assertEqual(code, 0, out + err)
        applied = json.loads(out)
        self.assertEqual(applied["drift"]["status"], "no_baseline")
        self.assertTrue(all(p["status"] == "updated" for p in applied["pages"]),
                        json.dumps(applied["pages"]))
        self.assertEqual(len(r.client.puts), 6)          # one per touched page
        state_file = r.data / "dataset" / "state.json"
        self.assertTrue(state_file.is_file())

        # rendered blocks RIGHT and EDITOR READABLE: three committee rows,
        # each <li> on its own line (the D-U8 separation rule, primary).
        recent = r.block(102, "imp-r")
        self.assertIn("Comite Du CV", recent)
        self.assertIn("Comite Age Qui Roule", recent)
        self.assertEqual(recent.count("<li"), 2)         # new svc/phq are other pages
        lines = [l for l in recent.splitlines() if "<li" in l]
        self.assertEqual(len(lines), recent.count("<li"))
        table = r.block(106, "phq-r")
        self.assertIn("Etudiant Public Sans Bloc", table)
        self.assertIn("Etudiante Valide Consentement", table)
        self.assertNotIn(OCCULTE, table)

        # markers/replace STAYS CONDENSED - plan 4's stated limitation,
        # pinned as EXPECTED behaviour here (not a bug to chase).
        mentions = r.block(107, "mentions")
        self.assertIn("<li", mentions)
        self.assertNotIn("\n<li", mentions)

        # --- apply twice: the second run writes NOTHING -----------------
        r.client = FakeClient(pages=r.client.pages)      # fresh counters, same state
        code, out, err = r.push(TODAY0, "--apply", "--yes")
        self.assertEqual(code, 0, out + err)
        again = json.loads(out)
        self.assertEqual(again["drift"]["status"], "baselined")
        self.assertEqual(r.client.puts, [])
        self.assertTrue(all(p["status"] == "unchanged" for p in again["pages"]))

        # --- the aged record rolls recent -> history at --today 2027 ----
        report = json.loads(r.preview(TODAY1))
        rolled = [x["id"] for e in report["entries"] for x in e["rolled"]]
        self.assertEqual(rolled, ["imp-agee-roulee"])
        code, out, err = r.push(TODAY1, "--apply", "--yes")
        self.assertEqual(code, 0, out + err)
        # The roll moves the WINDOW CAPTION (…(2021–2026) -> (2022–2027)) on
        # every cumul-bearing dataset page, not just the rolling record's
        # page: pages 101/106 rewrite with the moved caption, 102 with the
        # roll itself, and the pages without a window line (103, 104) and
        # the markers page (107) stay unchanged. This IS the entry-and-its-
        # age-rolls diff decision 3 permits the automated chain to push.
        statuses = {p["page_id"]: p["status"] for p in json.loads(out)["pages"]}
        self.assertEqual(statuses[102], "updated")
        self.assertEqual(statuses[101], "updated")
        self.assertEqual(statuses[106], "updated")
        self.assertEqual([statuses[103], statuses[104], statuses[107]],
                         ["unchanged"] * 3)
        self.assertIn("Comite Age Qui Roule", r.block(102, "imp-h"))
        self.assertNotIn("Comite Age Qui Roule", r.block(102, "imp-r"))

        # --- anomaly (b): a hand edit inside the markers stops the run --
        page = r.client.pages[102]
        r.client.pages[102] = page.replace(
            "<!-- /cvsync:imp-r -->", "<li>Un Ajout Humain Exquis</li><!-- /cvsync:imp-r -->", 1)
        r.client = FakeClient(pages=r.client.pages)
        code, out, err = r.push(TODAY1, "--apply", "--yes")
        self.assertEqual(code, 2, out + err)
        drifted = json.loads(out)
        self.assertEqual(drifted["drift"]["status"], "drift")
        self.assertEqual([p["page_id"] for p in drifted["pages"] if p["status"] == "drift"], [102])
        self.assertEqual(r.client.puts, [])              # the anomaly: zero writes
        self.assertNotIn("live_text", out)               # the diff never rides the JSON
        # the anomaly HALTS AND ASKS: --accept-drift stays the owner's
        # explicit instruction (never used in this rehearsal).
        r.sweep()

    def test_rehearsal_pages_and_streams_carry_no_withheld_value(self):
        # The sweep as its own headline (F9c discipline over the WHOLE
        # chain, run standalone so a red here names itself).
        r = Rehearsal(self._tmp.name)
        r.seed()
        r.pages()
        r.add_all()
        r.preview(TODAY0)
        r.push(TODAY0, "--apply", "--yes")
        r.sweep()


class TestConfidentialityCounts(unittest.TestCase):
    """plan5.md agent step 4: the after-the-fact report carries the
    withheld-RECORD and private-FIELD counts (numbers only - D-U2 depth 2
    exempts short values from the SEARCH but a count is not a search, and
    no value may ride the row). Update-mode key; the migration report
    shape stays byte-frozen."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.r = Rehearsal(self._tmp.name)
        self.r.seed()
        self.r.pages()
        self.r.add_all()

    def test_counts_are_exact_not_incidental(self):
        # Exactly ONE publish:false record (stu-retenu-non-publie - the
        # seeded types default publish, nothing else withholds) and exactly
        # TWO private fields of published records (the grant's nested
        # source marker + the phq codirecteur). The guard: records !=
        # fields, so a swapped pair cannot pass (the plans' fixture-discipline lesson).
        counts = dataset.confidentiality_counts(dataset.load_dataset(self.r.data))
        self.assertEqual(counts, {"records": 1, "fields": 2})

    def test_preview_report_carries_counts(self):
        out = self.r.preview(TODAY0)
        self.assertEqual(json.loads(out)["confidentiality"], {"records": 1, "fields": 2})

    def test_push_dry_run_and_apply_carry_counts(self):
        code, out, err = self.r.push(TODAY0)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(json.loads(out)["confidentiality"], {"records": 1, "fields": 2})
        code, out, err = self.r.push(TODAY0, "--apply", "--yes")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(json.loads(out)["confidentiality"], {"records": 1, "fields": 2})

    def test_migration_report_shape_stays_frozen(self):
        # a cv-only run: no dataset load, so no confidentiality key (the
        # byte-frozen migration report - plans 2-4's acceptance).
        data = Path(make_data_dir(self._tmp.name + "/mig", {
            "cihr.json": json.dumps(CV_DOC, ensure_ascii=False),
            "config/mapping.yaml": MIGRATION_MAPPING,
        }))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = preview.main(["--data-dir", str(data), "--json"], environ={})
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        self.assertNotIn("confidentiality", json.loads(out.getvalue()))


if __name__ == "__main__":
    unittest.main()
