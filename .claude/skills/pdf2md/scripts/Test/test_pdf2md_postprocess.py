# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-10-10

"""Offline tests for pdf2md_postprocess, pinned to the two real splice-defect
shapes measured on a 162-page UQAC thesis conversion, 2026-10-10: a sentence
split by a repeated running header, and a repeated header sitting right
after an equation block (which must NOT be merged into the equation)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pdf2md_postprocess import (
    _load_thresholds,
    _main,
    chapter_filenames,
    find_headings,
    find_spurious_headings,
    process_document,
    render_main_md,
    split_frontmatter_and_chapters,
    strip_splice_headings,
)

# Verbatim shape of the real defect (chapter 1, lines ~330-334 of the real
# these.md produced this session): a sentence broken by a repeated running
# header that duplicates an earlier section heading's text.
REAL_PROSE_SPLICE_EXAMPLE = """\
### 1.1 Contexte et motivation

Cette thèse traite de problèmes. L'étude de revue présentée au

### 1.1. CONTEXTE ET MOTIVATION

Chapitre 2 a montré que la plupart des méthodes existantes."""

# Verbatim shape of the second real defect: a chapter-title running header,
# with a page number fused in ("AVEC 54 PRIORITÉS" instead of "AVEC
# PRIORITÉS"), sitting right after a closed $$ math block.
REAL_MATH_ADJACENT_SPLICE_EXAMPLE = """\
# CHAPITRE 3. OPTIMISATION CONVEXE DISTRIBUÉE AVEC PRIORITÉS VARIABLES

## Proposed update rule

The priority vector w^i in [14] is updated as

$$
w^i(k+1) = w^i(k),\\tag{3.3}
$$

## CHAPITRE 3. OPTIMISATION CONVEXE DISTRIBUÉE AVEC 54 PRIORITÉS VARIABLES

where w^i denotes the priority vector of agent i."""


class TestFindHeadings(unittest.TestCase):
    def test_finds_headings_outside_math(self):
        headings = find_headings(REAL_MATH_ADJACENT_SPLICE_EXAMPLE.splitlines())
        texts = [h.text for h in headings]
        self.assertIn("Proposed update rule", texts)

    def test_does_not_treat_math_fence_hash_as_heading(self):
        # Negative control: a line starting with "#" inside a $$ fence
        # (hypothetical, LaTeX comment-like) must not be read as a heading.
        lines = ["$$", "# not a heading, inside math", "$$"]
        self.assertEqual(find_headings(lines), [])

    def test_chapter_number_extracted_from_start_of_text(self):
        headings = find_headings(REAL_MATH_ADJACENT_SPLICE_EXAMPLE.splitlines())
        chapter_headings = [h for h in headings if h.chapter_number is not None]
        self.assertTrue(all(h.chapter_number == 3 for h in chapter_headings))


class TestFindSpuriousHeadings(unittest.TestCase):
    def test_first_occurrence_of_a_heading_is_never_spurious(self):
        headings = find_headings(REAL_PROSE_SPLICE_EXAMPLE.splitlines())
        spurious = find_spurious_headings(headings)
        first_heading_texts = {h.text for h in headings} - {h.text for h in spurious}
        self.assertIn("1.1 Contexte et motivation", first_heading_texts)

    def test_repeated_heading_is_flagged_spurious(self):
        headings = find_headings(REAL_PROSE_SPLICE_EXAMPLE.splitlines())
        spurious = find_spurious_headings(headings)
        self.assertEqual(len(spurious), 1)
        self.assertEqual(spurious[0].text, "1.1. CONTEXTE ET MOTIVATION")

    def test_repeated_chapter_heading_with_fused_page_number_is_flagged(self):
        # The "54" fused into the title must not prevent the digit-tolerant
        # fuzzy match from recognizing it as a repeat of the real chapter title.
        headings = find_headings(REAL_MATH_ADJACENT_SPLICE_EXAMPLE.splitlines())
        spurious = find_spurious_headings(headings)
        spurious_texts = {h.text for h in spurious}
        self.assertIn("CHAPITRE 3. OPTIMISATION CONVEXE DISTRIBUÉE AVEC 54 PRIORITÉS VARIABLES", spurious_texts)

    def test_two_genuinely_different_headings_are_not_flagged(self):
        # Negative control: distinct section titles must survive.
        lines = ["### 1.1 Contexte", "", "text", "", "### 1.2 Objectifs", "", "more text"]
        headings = find_headings(lines)
        self.assertEqual(find_spurious_headings(headings), [])

    def test_bare_chapter_headings_with_different_numbers_are_never_flagged(self):
        # Regression, measured 2026-10-10 on a real 162-page thesis: once
        # title_leveling cleaned every running header down to a bare
        # "CHAPITRE N" (no title words left), digit-stripping made
        # "CHAPITRE 1".."CHAPITRE 5" all normalize to the identical string
        # "chapitre", so chapters 2-5 were wrongly deleted as repeats of
        # chapter 1 -- the whole rest of the document silently merged into
        # chapitre1.md. This is the exact real shape, verbatim.
        lines = ["## CHAPITRE 1", "", "ch1 body", "", "## CHAPITRE 2", "", "ch2 body",
                 "", "## CHAPITRE 3", "", "ch3 body", "", "## CHAPITRE 4", "",
                 "ch4 body", "", "## CHAPITRE 5", "", "ch5 body"]
        headings = find_headings(lines)
        spurious = find_spurious_headings(headings)
        spurious_chapter_numbers = {h.chapter_number for h in spurious}
        self.assertEqual(spurious_chapter_numbers, set())

    def test_a_genuinely_repeated_chapter_heading_is_still_flagged(self):
        # Positive control for the fix above: the chapter-number gate must
        # not disable detection entirely -- a true repeat of the SAME
        # chapter number (the original splice-defect shape) must still be
        # caught.
        lines = ["## CHAPITRE 1", "", "text", "", "## CHAPITRE 1", "", "more text"]
        headings = find_headings(lines)
        spurious = find_spurious_headings(headings)
        self.assertEqual(len(spurious), 1)
        self.assertEqual(spurious[0].chapter_number, 1)


class TestRealHeadingsAreKept(unittest.TestCase):
    """Regression, measured 2026-10-11 on the real thesis: find_spurious_headings
    gave every heading that is not "CHAPITRE N" the chapter number None, and
    None == None is true, so 28 REAL headings were deleted as "repeats" of an
    earlier heading once digits were stripped: "3.2 Conclusion du chapitre"
    after "2.2 Conclusion du chapitre", "4.1 Article soumis" after "3.1 Article
    soumis", every "Avant-propos" and "Abstract", "Simulation scenario 2" and
    the bibliography heading. The thesis had no splice defect left at all."""

    def spurious_texts(self, lines):
        return [h.text for h in find_spurious_headings(find_headings(lines))]

    def test_the_same_section_title_in_a_later_chapter_is_kept(self):
        lines = ["## CHAPITRE 2", "", "### 2.2 Conclusion du chapitre", "", "text", "",
                 "## CHAPITRE 3", "", "### 3.2 Conclusion du chapitre", "", "text"]
        self.assertEqual(self.spurious_texts(lines), [])

    def test_unnumbered_headings_repeated_in_every_chapter_are_kept(self):
        lines = ["## CHAPITRE 3", "", "## Avant-propos", "", "a", "", "### Abstract", "", "b", "",
                 "## CHAPITRE 4", "", "## Avant-propos", "", "c", "", "#### Abstract", "", "d"]
        self.assertEqual(self.spurious_texts(lines), [])

    def test_numbered_siblings_that_differ_by_one_digit_are_kept(self):
        lines = ["## CHAPITRE 3", "", "#### Simulation scenario 1", "", "a", "", "#### Simulation scenario 2", "", "b"]
        self.assertEqual(self.spurious_texts(lines), [])

    def test_a_running_header_repeat_in_the_same_chapter_is_still_flagged(self):
        # Positive control: the measured 1.1 / 1.1. shape inside one chapter.
        lines = ["## CHAPITRE 1", "", "### 1.1 Contexte et motivation", "", "text au", "",
                 "### 1.1. CONTEXTE ET MOTIVATION", "", "suite."]
        self.assertEqual(self.spurious_texts(lines), ["1.1. CONTEXTE ET MOTIVATION"])

    def test_the_bibliography_heading_is_not_a_repeat_of_anything(self):
        lines = ["## CHAPITRE 5", "", "## DISCUSSION GENERALE ET CONCLUSION", "", "x", "", "## LISTE DES REFERENCES", "", "[1] A."]
        self.assertEqual(self.spurious_texts(lines), [])


class TestStripSpliceHeadings(unittest.TestCase):
    def test_a_second_removal_joins_the_right_lines_not_a_line_from_further_down(self):
        # Regression, measured 2026-10-11: the previous line was read from the
        # ORIGINAL list with an index taken from the OUTPUT list. After the
        # first removal the two lists are one line apart, so the second merge
        # overwrote the real previous line with a line further down the
        # document: text lost in one place and duplicated in another.
        lines = [
            "## CHAPITRE 1", "",
            "### 1.1 Alpha", "",
            "Para a end of", "",
            "### 1.1. ALPHA", "",
            "continues here.", "",
            "Unrelated para X.", "",
            "Unrelated para Y.", "",
            "### 1.2 Beta", "",
            "Para b end of", "",
            "### 1.2. BETA", "",
            "continues too.", "",
            "Tail paragraph.",
        ]
        spurious = find_spurious_headings(find_headings(lines))
        self.assertEqual([h.text for h in spurious], ["1.1. ALPHA", "1.2. BETA"])
        cleaned, removed = strip_splice_headings(lines, spurious)
        self.assertEqual(removed, 2)
        text = "\n".join(cleaned)
        self.assertIn("Para a end of continues here.", text)
        self.assertIn("Para b end of continues too.", text)
        # nothing lost and nothing duplicated
        for kept in ("Unrelated para X.", "Unrelated para Y.", "Tail paragraph.", "### 1.2 Beta"):
            self.assertEqual(text.count(kept), 1, kept)
        self.assertEqual(text.count("continues"), 2)

    def test_removing_many_headings_only_ever_drops_the_headings(self):
        # Property form of the regression: every non-heading, non-blank line
        # survives exactly once, either alone or joined to its neighbour.
        body = [f"Line number {n} of the body." for n in range(12)]
        lines = ["## CHAPITRE 1", ""]
        for n in range(6):
            lines += [f"### 1.{n + 1} Sec", "", body[2 * n], "", f"### 1.{n + 1}. SEC", "", body[2 * n + 1], ""]
        spurious = find_spurious_headings(find_headings(lines))
        self.assertEqual(len(spurious), 6)
        cleaned, _removed = strip_splice_headings(lines, spurious)
        text = "\n".join(cleaned)
        for n in range(6):
            self.assertIn(f"{body[2 * n]} {body[2 * n + 1]}", text)
        self.assertEqual(sum(text.count(sentence) for sentence in body), 12)

    def test_prose_splice_is_rejoined_into_one_sentence(self):
        lines = REAL_PROSE_SPLICE_EXAMPLE.splitlines()
        headings = find_headings(lines)
        spurious = find_spurious_headings(headings)
        cleaned, removed = strip_splice_headings(lines, spurious)
        cleaned_text = "\n".join(cleaned)
        self.assertEqual(removed, 1)
        self.assertIn("présentée au Chapitre 2 a montré que", cleaned_text)
        self.assertNotIn("CONTEXTE ET MOTIVATION\n\nChapitre 2", cleaned_text)

    def test_math_adjacent_splice_is_removed_without_corrupting_equation(self):
        lines = REAL_MATH_ADJACENT_SPLICE_EXAMPLE.splitlines()
        headings = find_headings(lines)
        spurious = find_spurious_headings(headings)
        cleaned, removed = strip_splice_headings(lines, spurious)
        cleaned_text = "\n".join(cleaned)
        self.assertEqual(removed, 1)
        # The equation's own closing fence must survive untouched.
        self.assertIn("w^i(k+1) = w^i(k)", cleaned_text)
        self.assertNotIn("$$ where w^i", cleaned_text)
        # And the heading itself must be gone.
        self.assertNotIn("AVEC 54 PRIORITÉS", cleaned_text)

    def test_no_spurious_headings_is_a_no_op(self):
        lines = ["# Real heading", "", "text"]
        cleaned, removed = strip_splice_headings(lines, [])
        self.assertEqual(cleaned, lines)
        self.assertEqual(removed, 0)


class TestSplitFrontmatterAndChapters(unittest.TestCase):
    def setUp(self):
        self.document = (
            "# Thesis title\n\n## Résumé\n\nabstract text\n\n"
            "# CHAPITRE 1\n\n### INTRODUCTION\n\nchapter one body\n\n"
            "# CHAPITRE 2\n\nchapter two body\n\n"
            "## RÉFÉRENCES\n\n[1] Author. Title. Venue, 2020."
        )

    def test_frontmatter_is_everything_before_first_chapter(self):
        lines = self.document.splitlines()
        split = split_frontmatter_and_chapters(lines, find_headings(lines))
        self.assertIn("Résumé", split.frontmatter)
        self.assertNotIn("CHAPITRE 1", split.frontmatter)

    def test_each_chapter_gets_its_own_body(self):
        lines = self.document.splitlines()
        split = split_frontmatter_and_chapters(lines, find_headings(lines))
        self.assertIn(1, split.chapters)
        self.assertIn(2, split.chapters)
        self.assertIn("chapter one body", split.chapters[1][1])
        self.assertIn("chapter two body", split.chapters[2][1])
        self.assertNotIn("chapter two body", split.chapters[1][1])

    def test_bibliography_is_held_out_of_the_last_chapter(self):
        lines = self.document.splitlines()
        split = split_frontmatter_and_chapters(lines, find_headings(lines))
        self.assertIsNotNone(split.bibliography)
        self.assertNotIn("RÉFÉRENCES", split.chapters[2][1])

    def test_no_chapters_found_puts_everything_in_frontmatter(self):
        lines = ["# Just a document", "", "with no chapters"]
        split = split_frontmatter_and_chapters(lines, find_headings(lines))
        self.assertEqual(split.chapters, {})
        self.assertIn("Just a document", split.frontmatter)

    def test_a_liste_des_references_heading_opens_the_bibliography(self):
        # Measured 2026-10-11: the real heading is "LISTE DES RÉFÉRENCES", which
        # the bare-word pattern never matched, so the bibliography was found
        # only through the numbered-line fallback and its heading stayed in
        # the last chapter.
        document = "# CHAPITRE 1\n\nchapter one body\n\n## LISTE DES RÉFÉRENCES\n\n[1] Author. Title. Venue, 2020."
        lines = document.splitlines()
        split = split_frontmatter_and_chapters(lines, find_headings(lines))
        self.assertIn("LISTE DES RÉFÉRENCES", split.bibliography)
        self.assertNotIn("LISTE DES RÉFÉRENCES", split.chapters[1][1])

    def test_a_table_of_contents_entry_before_the_chapters_is_not_the_bibliography(self):
        # Regression, measured 2026-10-11 as the direct cost of matching "Liste
        # des references": the table of contents names it too, the search ran
        # from the top of the document, and the last chapter came out EMPTY.
        document = (
            "# Table des matieres\n\nLISTE DES REFERENCES ........ 150\n\n"
            "# CHAPITRE 1\n\nchapter one body\n\n"
            "# CHAPITRE 2\n\nchapter two body\n\n"
            "## LISTE DES REFERENCES\n\n[1] Author. Title. Venue, 2020."
        )
        lines = document.splitlines()
        split = split_frontmatter_and_chapters(lines, find_headings(lines))
        self.assertIn("chapter two body", split.chapters[2][1])
        self.assertIn("[1] Author", split.bibliography)
        self.assertNotIn("........ 150", split.bibliography)
        self.assertIn("........ 150", split.frontmatter)

    def test_lone_inline_citation_does_not_trigger_bibliography(self):
        # Regression, measured 2026-10-10 on the real thesis: a document
        # with NO actual "RÉFÉRENCES"/"BIBLIOGRAPHIE" heading in its mineru
        # output (common -- the heading can be lost/mangled) falls back to
        # the "[N] ..." line shape, which also matches an ordinary in-text
        # citation like "[40] presented a method..." sitting alone in prose.
        # That single line must NOT be read as the start of the
        # bibliography -- doing so swallowed the rest of a real thesis,
        # chapter 5 included, into a 1.5 MB "bibliography".
        document = (
            "# CHAPITRE 1\n\n"
            "Smith [40] presented a method for this.\n\n"
            "more ordinary prose continues here for a while.\n\n"
            "# CHAPITRE 2\n\nchapter two body, untouched"
        )
        lines = document.splitlines()
        split = split_frontmatter_and_chapters(lines, find_headings(lines))
        self.assertIsNone(split.bibliography)
        self.assertIn("chapter two body, untouched", split.chapters[2][1])

    def test_dense_run_of_numbered_references_is_still_detected(self):
        # Positive control: the density gate must not disable detection of
        # a genuine bibliography with no heading, only a lone inline cite.
        entries = "\n\n".join(f"[{n}] Author {n}. Title {n}. Venue, 2020." for n in range(1, 10))
        document = "# CHAPITRE 1\n\nbody\n\n" + entries
        lines = document.splitlines()
        split = split_frontmatter_and_chapters(lines, find_headings(lines))
        self.assertIsNotNone(split.bibliography)
        self.assertIn("[1] Author 1", split.bibliography)


class TestProcessDocument(unittest.TestCase):
    def test_end_to_end_on_real_prose_example(self):
        split, removed = process_document("# CHAPITRE 1\n\n" + REAL_PROSE_SPLICE_EXAMPLE)
        self.assertEqual(removed, 1)
        self.assertIn(1, split.chapters)


class TestChapterFilenames(unittest.TestCase):
    def test_first_chapter_is_introduction(self):
        names = chapter_filenames([1, 2, 3])
        self.assertEqual(names[1], "Introduction.md")

    def test_last_chapter_is_conclusion(self):
        names = chapter_filenames([1, 2, 3])
        self.assertEqual(names[3], "Conclusion.md")

    def test_middle_chapters_keep_plain_name(self):
        names = chapter_filenames([1, 2, 3, 4, 5])
        self.assertEqual(names[2], "chapitre2.md")
        self.assertEqual(names[3], "chapitre3.md")
        self.assertEqual(names[4], "chapitre4.md")

    def test_works_with_non_contiguous_chapter_numbers(self):
        # Chapter numbers come from whatever CHAPITRE N headings survived --
        # not guaranteed contiguous if one was lost upstream.
        names = chapter_filenames([1, 3, 7])
        self.assertEqual(names[1], "Introduction.md")
        self.assertEqual(names[7], "Conclusion.md")
        self.assertEqual(names[3], "chapitre3.md")

    def test_single_chapter_is_not_special_cased(self):
        # Negative control: with only one chapter there is nothing to
        # distinguish it from, so it must NOT be guessed as either.
        names = chapter_filenames([1])
        self.assertEqual(names[1], "chapitre1.md")

    def test_empty_input_returns_empty(self):
        self.assertEqual(chapter_filenames([]), {})

    def test_exactly_two_chapters_both_get_named(self):
        names = chapter_filenames([1, 2])
        self.assertEqual(names, {1: "Introduction.md", 2: "Conclusion.md"})


class TestRenderMainMd(unittest.TestCase):
    def test_lists_frontmatter_chapters_and_bibliography_in_order(self):
        rendered = render_main_md(
            frontmatter_path="frontmatter.md",
            chapter_paths={1: ("Introduction.md", "CHAPITRE 1"), 2: ("Conclusion.md", "CHAPITRE 2")},
            bibliography_path="bibliography.md",
        )
        self.assertIn("[Front matter](frontmatter.md)", rendered)
        self.assertIn("[Introduction (CHAPITRE 1)](Introduction.md)", rendered)
        self.assertIn("[Conclusion (CHAPITRE 2)](Conclusion.md)", rendered)
        self.assertIn("[Bibliography](bibliography.md)", rendered)
        # Order: frontmatter before chapter 1 before chapter 2 before biblio.
        self.assertLess(rendered.index("frontmatter.md"), rendered.index("Introduction.md"))
        self.assertLess(rendered.index("Introduction.md"), rendered.index("Conclusion.md"))
        self.assertLess(rendered.index("Conclusion.md"), rendered.index("bibliography.md"))

    def test_no_bibliography_line_when_none_found(self):
        rendered = render_main_md(frontmatter_path="frontmatter.md", chapter_paths={}, bibliography_path=None)
        self.assertNotIn("Bibliography", rendered)

    def test_chapter_with_no_title_falls_back_to_a_generic_label(self):
        rendered = render_main_md(frontmatter_path="frontmatter.md", chapter_paths={2: ("chapitre2.md", "")}, bibliography_path=None)
        self.assertIn("[Chapitre 2](chapitre2.md)", rendered)

    def test_introduction_and_conclusion_filenames_get_a_clarifying_label(self):
        # The link target alone (Introduction.md) doesn't say so in the
        # label text unless rendered deliberately -- this is what makes
        # main.md readable as a table of contents rather than a bare file
        # list.
        rendered = render_main_md(
            frontmatter_path="frontmatter.md",
            chapter_paths={1: ("Introduction.md", "CHAPITRE 1"), 5: ("Conclusion.md", "CHAPITRE 5")},
            bibliography_path=None,
        )
        self.assertIn("[Introduction (CHAPITRE 1)](Introduction.md)", rendered)
        self.assertIn("[Conclusion (CHAPITRE 5)](Conclusion.md)", rendered)

    def test_content_dir_prefixes_every_link_but_not_the_label_matching(self):
        # main.md lives one level above content/, so every href needs the
        # prefix -- but Introduction/Conclusion labeling still matches on
        # the BARE filename, independent of content_dir.
        rendered = render_main_md(
            frontmatter_path="frontmatter.md",
            chapter_paths={1: ("Introduction.md", "CHAPITRE 1")},
            bibliography_path="bibliography.md",
            content_dir="content/",
        )
        self.assertIn("[Front matter](content/frontmatter.md)", rendered)
        self.assertIn("[Introduction (CHAPITRE 1)](content/Introduction.md)", rendered)
        # bibliography_path is used AS GIVEN, never prefixed by content_dir --
        # it lives in assets/, not content/, so the caller passes its full
        # relative path rather than relying on an auto-prefix.
        self.assertIn("[Bibliography](bibliography.md)", rendered)


class TestMainWritesBibliography(unittest.TestCase):
    def test_output_files_land_under_content_with_main_md_one_level_up(self):
        # -o IS the project's own src/ directory (never nested under an
        # extra "src" segment of its own): main.md sits directly in it,
        # and everything it links to lives in content/ beside it. This is
        # a human/manual-feed layout convenience, not a claim that
        # thesis-auditor's own directory-resolution (thesis-auditor.md:98,
        # which looks for src/main.tex and reads \input{}/\include{}
        # macros only) will auto-discover it -- it has no markdown support
        # at all, regardless of folder naming.
        import tempfile
        from pathlib import Path

        document = "# CHAPITRE 1\n\nbody\n\n# CHAPITRE 2\n\nmore body"
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "these.md"
            source.write_text(document, encoding="utf-8")
            out_dir = Path(tmp) / "project"
            _main([str(source), "-o", str(out_dir)])
            self.assertTrue((out_dir / "main.md").exists())
            self.assertTrue((out_dir / "content" / "Introduction.md").exists())
            self.assertTrue((out_dir / "content" / "Conclusion.md").exists())
            self.assertFalse((out_dir / "src").exists())
            self.assertFalse((out_dir / "Introduction.md").exists())

    def test_bibliography_md_is_actually_written_when_found(self):
        # Regression: _main computed split.bibliography and reported
        # bibliography_found=True but never wrote it to any file,
        # silently discarding the references stage 6 depends on.
        import tempfile
        from pathlib import Path

        document = (
            "# CHAPITRE 1\n\nchapter body\n\n"
            "## RÉFÉRENCES\n\n[1] Author. Title. Venue, 2020."
        )
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "these.md"
            source.write_text(document, encoding="utf-8")
            out_dir = Path(tmp) / "out"
            exit_code = _main([str(source), "-o", str(out_dir)])
            self.assertEqual(exit_code, 0)
            bib_path = out_dir / "assets" / "bibliography.md"
            self.assertTrue(bib_path.exists())
            self.assertIn("[1] Author", bib_path.read_text(encoding="utf-8"))

    def test_no_bibliography_path_in_report_when_none_found(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "these.md"
            source.write_text("# CHAPITRE 1\n\nno bibliography here", encoding="utf-8")
            out_dir = Path(tmp) / "out"
            _main([str(source), "-o", str(out_dir)])
            self.assertFalse((out_dir / "assets" / "bibliography.md").exists())
            self.assertFalse((out_dir / "content" / "bibliography.md").exists())
            self.assertFalse((out_dir / "assets").exists())
            self.assertFalse((out_dir / "bibliography.md").exists())


class TestLoadThresholds(unittest.TestCase):
    """R0/R3: the heuristic thresholds come from a config file beside the
    module, not a code literal, and a broken config is an explicit error."""

    def test_shipped_config_loads_all_three_keys(self):
        values = _load_thresholds()
        self.assertEqual(set(values), {
            "fuzzy_match_ratio", "bibliography_density_window", "bibliography_density_min_matches",
        })
        self.assertAlmostEqual(values["fuzzy_match_ratio"], 0.85)
        self.assertEqual(values["bibliography_density_window"], 30)
        self.assertEqual(values["bibliography_density_min_matches"], 5)

    def test_missing_file_is_refused_not_defaulted(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does-not-exist.json"
            with self.assertRaises(FileNotFoundError):
                _load_thresholds(missing)

    def test_missing_key_is_named_not_silently_defaulted(self):
        import json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            incomplete = Path(tmp) / "incomplete.json"
            incomplete.write_text(
                json.dumps({"fuzzy_match_ratio": {"value": 0.9, "provenance": "x"}}), encoding="utf-8"
            )
            with self.assertRaises(KeyError) as ctx:
                _load_thresholds(incomplete)
            self.assertIn("bibliography_density_window", str(ctx.exception))


ARTICLE_TEXT = """\
# Fast Planning With Learned Heuristics

## 1 Introduction

Planning is hard. Earlier work [40] presented a method that scales to large maps and
we extend it to the case where the map changes online during execution.

## 2 Method

We learn a heuristic from demonstrations and use it inside a standard search.

## References

[1] A. Author. A first paper. Journal of Things, 2019.
[2] B. Author. A second paper. Journal of Things, 2020.
[3] C. Author. A third paper. Journal of Things, 2021.
[4] D. Author. A fourth paper. Journal of Things, 2022.
[5] E. Author. A fifth paper. Journal of Things, 2023.
[6] F. Author. A sixth paper. Journal of Things, 2024.
"""


class TestSingleLayout(unittest.TestCase):
    """Item 2 of the 2026-10-15 task: an article or a talk source is ONE document.
    The thesis layout splits on 'CHAPITRE N' and has nothing to say about a
    paper, so --layout single writes the whole cleaned text to main.md."""

    def _run(self, text, *extra):
        import tempfile
        from pathlib import Path

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        source = Path(tmp.name) / "paper.md"
        source.write_text(text, encoding="utf-8")
        out_dir = Path(tmp.name) / "out"
        code = _main([str(source), "-o", str(out_dir), *extra])
        return code, out_dir

    def test_single_writes_one_main_md_with_the_whole_text_and_no_chapter_files(self):
        code, out_dir = self._run(ARTICLE_TEXT, "--layout", "single")
        self.assertEqual(code, 0)
        main = (out_dir / "main.md").read_text(encoding="utf-8")
        self.assertIn("## 2 Method", main)
        self.assertIn("Planning is hard", main)
        self.assertFalse((out_dir / "content").exists())

    def test_single_keeps_the_references_in_main_and_copies_them_to_assets(self):
        _code, out_dir = self._run(ARTICLE_TEXT, "--layout", "single")
        self.assertIn("[6] F. Author", (out_dir / "main.md").read_text(encoding="utf-8"))
        bibliography = (out_dir / "assets" / "bibliography.md").read_text(encoding="utf-8")
        self.assertIn("[1] A. Author", bibliography)
        self.assertNotIn("Planning is hard", bibliography)

    def test_an_inline_citation_does_not_open_the_bibliography(self):
        # The article's "[40] presented a method" sits in the introduction.
        _code, out_dir = self._run(ARTICLE_TEXT, "--layout", "single")
        bibliography = (out_dir / "assets" / "bibliography.md").read_text(encoding="utf-8")
        self.assertNotIn("presented a method", bibliography)

    def test_single_never_splits_on_the_word_chapitre(self):
        # Negative control: the thesis layout would cut here.
        document = "# CHAPITRE 1\n\nbody one\n\n# CHAPITRE 2\n\nbody two\n"
        _code, out_dir = self._run(document, "--layout", "single")
        self.assertFalse((out_dir / "content").exists())
        self.assertIn("body two", (out_dir / "main.md").read_text(encoding="utf-8"))

    def test_the_layout_is_recorded_for_the_later_stages(self):
        import json

        _code, single_dir = self._run(ARTICLE_TEXT, "--layout", "single")
        self.assertEqual(json.loads((single_dir / "pdf2md-layout.json").read_text(encoding="utf-8"))["layout"], "single")

    def test_the_default_layout_is_still_the_thesis_one_and_is_recorded_too(self):
        import json

        _code, out_dir = self._run("# CHAPITRE 1\n\nbody\n\n# CHAPITRE 2\n\nmore\n")
        self.assertTrue((out_dir / "content" / "Introduction.md").exists())
        self.assertEqual(json.loads((out_dir / "pdf2md-layout.json").read_text(encoding="utf-8"))["layout"], "thesis")

    def test_an_unknown_layout_is_refused_by_argparse(self):
        with self.assertRaises(SystemExit) as caught:
            self._run(ARTICLE_TEXT, "--layout", "poster")
        self.assertEqual(caught.exception.code, 2)

    def test_the_splice_defect_is_still_removed_in_single_layout(self):
        # A running header repeated mid-document must not survive just because
        # the layout is single.
        document = (
            "# Title\n\n## RUNNING HEADER OF THE PAPER\n\nA sentence that stops at the\n\n"
            "## RUNNING HEADER OF THE PAPER\n\nbottom of the page and goes on.\n"
        )
        _code, out_dir = self._run(document, "--layout", "single")
        main = (out_dir / "main.md").read_text(encoding="utf-8")
        self.assertEqual(main.count("RUNNING HEADER OF THE PAPER"), 1)

    # Code review round 1 (2026-10-15): the thesis rule "a repeated heading is a splice" holds
    # only inside one chapter. A single document has no chapter reset, so every repeated
    # unnumbered heading (Results, Summary, a repeated slide title) was deleted.
    def test_a_repeated_heading_between_complete_paragraphs_is_kept_in_single_layout(self):
        document = (
            "# Paper\n\n## Results\n\nThe first experiment succeeded.\n\n"
            "## Discussion\n\nWe discuss it at length.\n\n"
            "## Results\n\nThe second experiment also succeeded.\n"
        )
        _code, out_dir = self._run(document, "--layout", "single")
        main = (out_dir / "main.md").read_text(encoding="utf-8")
        self.assertEqual(main.count("## Results"), 2)
        self.assertIn("The second experiment also succeeded.", main)

    def test_a_repeated_heading_inside_a_sentence_is_still_removed_in_single_layout(self):
        # Positive control: the cleanup is narrowed, not switched off.
        document = (
            "# Paper\n\n## Method\n\nWe learn a heuristic that is used inside the\n\n"
            "## Method\n\nstandard search and nothing else.\n"
        )
        _code, out_dir = self._run(document, "--layout", "single")
        main = (out_dir / "main.md").read_text(encoding="utf-8")
        self.assertEqual(main.count("## Method"), 1)
        self.assertIn("inside the standard search", main)

    def test_only_a_bare_bibliography_heading_opens_the_bibliography(self):
        document = (
            "# Paper\n\n## 1 Intro\n\nbody.\n\n## Bibliographie annotee des outils\n\nmore body.\n\n"
            "## References\n\n[1] A. Author. T. 2019.\n"
        )
        _code, out_dir = self._run(document, "--layout", "single")
        bibliography = (out_dir / "assets" / "bibliography.md").read_text(encoding="utf-8")
        self.assertTrue(bibliography.startswith("## References"))
        self.assertIn("more body.", (out_dir / "main.md").read_text(encoding="utf-8"))

    # Code review round 2 (2026-10-15)
    def test_a_table_of_contents_line_does_not_open_the_bibliography(self):
        document = "# Paper\n\nReferences 12\n\n## 1 Intro\n\nBody text stays in the body.\n"
        _code, out_dir = self._run(document, "--layout", "single")
        self.assertFalse((out_dir / "assets" / "bibliography.md").exists())
        self.assertIn("Body text stays", (out_dir / "main.md").read_text(encoding="utf-8"))

    def test_a_bold_or_unmarked_bibliography_title_opens_it_like_a_hash_heading(self):
        for title in ("References", "**References**"):
            document = f"# Paper\n\nBody.\n\n{title}\n\n[1] A. Author. T. 2019.\n"
            _code, out_dir = self._run(document, "--layout", "single")
            self.assertIn("[1] A. Author", (out_dir / "assets" / "bibliography.md").read_text(encoding="utf-8"))
            self.assertNotIn("Body.", (out_dir / "assets" / "bibliography.md").read_text(encoding="utf-8"))

    def test_a_repeated_heading_after_an_image_or_before_a_new_block_is_kept(self):
        for before, after in (("![](images/a.jpg)", "More text continues here."),
                              ("The model reached 91 (see Table 2)", "Table 3 lists the rest.")):
            document = f"# Paper\n\n## Results\n\nFirst.\n\n{before}\n\n## Results\n\n{after}\n"
            _code, out_dir = self._run(document, "--layout", "single")
            main = (out_dir / "main.md").read_text(encoding="utf-8")
            self.assertEqual(main.count("## Results"), 2, (before, after))
            self.assertNotIn(before + " " + after, main)

    def test_an_unreadable_layout_marker_is_a_named_refusal_not_a_traceback(self):
        import tempfile
        from pathlib import Path
        from pdf2md_postprocess import read_layout

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "pdf2md-layout.json").write_text("{bad", encoding="utf-8")
            with self.assertRaises(ValueError):
                read_layout(Path(tmp))

    # Code review round 3 (2026-10-15)
    def test_a_numbered_or_english_bibliography_title_is_found(self):
        for title in ("## 6. References", "## Bibliography", "## Works cited"):
            document = f"# Paper\n\nBody.\n\n{title}\n\n[1] A. Author. T. 2019.\n"
            _code, out_dir = self._run(document, "--layout", "single")
            self.assertIn("[1] A. Author", (out_dir / "assets" / "bibliography.md").read_text(encoding="utf-8"), title)

    def test_a_repeated_chapter_number_keeps_both_bodies(self):
        document = "# CHAPITRE 1. INTRODUCTION\n\nfirst body\n\n# CHAPITRE 1\n\nsecond part\n\n# CHAPITRE 2. METHODE\n\nthird\n"
        _code, out_dir = self._run(document)
        text = (out_dir / "content" / "Introduction.md").read_text(encoding="utf-8")
        self.assertIn("first body", text)
        self.assertIn("second part", text)

    def test_the_thesis_layout_keeps_its_own_rule_unchanged(self):
        # Same repeat, between complete paragraphs, inside one chapter: the thesis rule still removes it.
        headings = find_headings(["## CHAPITRE 1", "", "## 1.1 Contexte", "", "Texte complet.", "", "## 1.1 Contexte"])
        self.assertEqual(len(find_spurious_headings(headings)), 1)

    def test_no_bibliography_in_a_single_document_is_reported_not_invented(self):
        _code, out_dir = self._run("# Title\n\nA short note with no references.\n", "--layout", "single")
        self.assertFalse((out_dir / "assets" / "bibliography.md").exists())


if __name__ == "__main__":
    unittest.main()
