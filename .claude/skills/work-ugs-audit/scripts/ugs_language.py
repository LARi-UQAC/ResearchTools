# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-14

import json
import re
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

# Import dependencies
sys.path.insert(0, str(Path(__file__).resolve().parent))

# Add loop-engineer scripts to path for bridge_images
_LOOP_ENGINEER_SCRIPTS = Path(__file__).resolve().parent.parent.parent / "loop-engineer" / "scripts"
if str(_LOOP_ENGINEER_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_LOOP_ENGINEER_SCRIPTS))

from ugs_bridge import NotRun
from ugs_text import LanguageUndecidable, StepContext, detect_language, fill, load_hints
from pdf_annotate import normalize
import page_cut
import ugs_config

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
ACCEPTED_SPELLINGS_PATH = ASSETS_DIR / "accepted_spellings.json"
LANGUAGE_HINTS_PATH = ASSETS_DIR / "language_hints.json"
COMMENT_MIN_WORDS_KEY = "language.comment_min_words"
# The categories table is owned by language-review (R1.x and codes); the spelling code is read from it, never written here.
CATEGORIES_PATH = Path(__file__).resolve().parent.parent.parent / "language-review" / "assets" / "language_categories.json"
SPELLING_LABEL = "Spelling"
UNDERGRADUATE_SCOPE = "undergraduate"


class LanguageDataError(ValueError):
    """A language data file is missing, unreadable or lacks the entry asked for; the message names it."""


NONE_PAGE_MODE = "none"
SPELLING_ONLY_PAGE_MODE = "spelling_only"
FULL_PAGE_MODE = "full"
PAGE_MODES = (NONE_PAGE_MODE, SPELLING_ONLY_PAGE_MODE, FULL_PAGE_MODE)


def load_accepted(language: str, path: Path = ACCEPTED_SPELLINGS_PATH) -> Dict[str, set]:
    """
    Purpose: Read the spellings both forms of which are correct for one language (N1), normalised as the quote check
        normalises them, so a finding on any member of a pair is recognised.
    Inputs:
        language (str): the report language, a key of the file (fr, en).
        path (Path): the accepted spellings file.
    Outputs:
        Dict[str, set]: each normalised spelling mapped to the normalised spellings it pairs with (N1).
    Raises:
        LanguageDataError: the file is unreadable, or the language has no entry or no value list (R3).
    """
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise LanguageDataError(f"cannot read {Path(path).name}: {exc}") from exc
    entry = raw.get(language) if isinstance(raw, dict) else None
    value = entry.get("value") if isinstance(entry, dict) else None
    if not isinstance(value, list):
        raise LanguageDataError(f"language '{language}' has no value list in {Path(path).name}")
    partners: Dict[str, set] = {}
    for pair in value:
        if not isinstance(pair, list) or not all(isinstance(word, str) for word in pair):
            raise LanguageDataError(f"each pair of '{language}' must be a list of strings in {Path(path).name}")
        forms = [normalize(word).casefold() for word in pair]
        for form in forms:
            partners.setdefault(form, set()).update(other for other in forms if other != form)
    return partners


def _variant_only(quote: str, proposal: str, partners: Dict[str, set]) -> bool:
    """
    Purpose: Tell whether the proposal differs from the quote only by swapping accepted variants for each other (N1).
    Inputs:
        quote: str - the quote, normalised and case-folded.
        proposal: str - the proposed text, normalised and case-folded.
        partners: Dict[str, set] - each accepted spelling mapped to its partners (load_accepted).
    Outputs:
        bool - True when both have the same words and each differing word pairs with its counterpart.
    Raises:
        None.
    """
    quote_words = re.findall(r"\w+", quote)
    proposal_words = re.findall(r"\w+", proposal)
    if not quote_words or len(quote_words) != len(proposal_words):
        return False
    for q_word, p_word in zip(quote_words, proposal_words):
        if q_word != p_word and p_word not in partners.get(q_word, set()):
            return False
    return True


def spelling_code(path: Path = CATEGORIES_PATH) -> str:
    """
    Purpose: Give the code of the spelling category from the shared categories table (its English label is Spelling).
    Inputs:
        path (Path): the language categories file.
    Outputs:
        str: the code, for example SP.
    Raises:
        LanguageDataError: the file is unreadable or holds no entry labelled Spelling (R3).
    """
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise LanguageDataError(f"cannot read {Path(path).name}: {exc}") from exc
    for entry in raw.get("entries", []):
        if entry.get("label_en") == SPELLING_LABEL:
            return entry["code"]
    raise LanguageDataError(f"no entry labelled '{SPELLING_LABEL}' in {Path(path).name}")


def load_table(path: Path) -> List[Dict]:
    """
    Purpose: Load the language classes of a student report: the entries of the shared table with scope 'undergraduate'
        (O, G, V, S, P, C, plan 42). The codes of the research auditors are never offered for a student report.
    Inputs:
        path: Path - Path to the JSON file.
    Outputs:
        List[Dict] - The filtered entries, in file order.
    Raises:
        ValueError - If file is missing or 'entries' key is absent.
    """
    if not path.exists():
        raise ValueError(f"File not found: {path}")

    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    if "entries" not in data:
        raise ValueError(f"Missing key 'entries' in {path}")

    return [e for e in data["entries"] if e.get("scope") == UNDERGRADUATE_SCOPE]


def load_levels(path: Path = CATEGORIES_PATH) -> Dict[str, Dict[str, str]]:
    """
    Purpose: Read the heading of each level (word, sentence, text) in each language from the shared table.
    Inputs:
        path (Path): the language categories file.
    Outputs:
        Dict[str, Dict[str, str]]: level -> {"fr": heading, "en": heading}.
    Raises:
        LanguageDataError: the file is unreadable or holds no `levels` object (R3).
    """
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise LanguageDataError(f"cannot read {Path(path).name}: {exc}") from exc
    levels = raw.get("levels") if isinstance(raw, dict) else None
    if not isinstance(levels, dict) or not levels:
        raise LanguageDataError(f"no 'levels' object in {Path(path).name}")
    return levels


def spelling_codes(entries: List[Dict]) -> set:
    """
    Purpose: Give the codes of the spelling classes a front page judged in spelling only keeps (plan 42): the entries of
        the table marked `spelling` (O and G). A table with none marked is an older table, whose one spelling code
        is read by spelling_code.
    Inputs:
        entries (List[Dict]): the language entries given to the model.
    Outputs:
        set: the spelling codes.
    Raises:
        LanguageDataError: no entry is marked and the older spelling code is not found either (R3).
    """
    marked = {e["code"] for e in entries if e.get("spelling")}
    return marked or {spelling_code()}


def table_text(entries: List[Dict], language: str, levels: Optional[Dict[str, Dict[str, str]]] = None) -> str:
    """
    Purpose: Generate the text of the table the model is shown: the classes of a student report grouped by level (the
        word, the sentence, the text) with their definition, or one line per entry for a table with no level.
    Inputs:
        entries: List[Dict] - The table entries.
        language: str - 'fr' or 'en'.
        levels: Optional[Dict] - the level headings (load_levels); None reads them from the shared table when an entry has a level.
    Outputs:
        str - The formatted text.
    Raises:
        LanguageDataError: an entry names a level the headings do not hold (R3).
    """
    label_key = f"label_{language}"
    if not any(e.get("level") for e in entries):
        return "\n".join(f"{e['code']} - {e.get(label_key, e.get('label_en', ''))} - {e['severity']}" for e in entries)
    headings = levels if levels is not None else load_levels()
    order: List[str] = []
    for e in entries:
        if e["level"] not in order:
            order.append(e["level"])
    blocks = []
    for level in order:
        if level not in headings:
            raise LanguageDataError(f"level '{level}' has no heading in the language table")
        lines = [headings[level].get(language) or headings[level].get("en", level)]
        for e in entries:
            if e["level"] == level:
                label = e.get(label_key) or e.get("label_en", "")
                definition = e.get(f"definition_{language}") or e.get("definition_en", "")
                lines.append(f"{e['code']} - {label} : {definition}" if language == "fr" else f"{e['code']} - {label}: {definition}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _partial(records: Dict[int, dict]) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the result of the pages answered so far: the three result keys, plus `pages`, the record of each page.

    Details:
        The `pages` key is what a resume reads back, so a stop never loses a page already answered. The final
        result of language_report carries it too, for `run --retry-blocked`.

    Inputs:
        records (Dict[int, dict]): page number to the page record {annotations, rejected, not_run}

    Outputs:
        partial (dict): `annotations`, `rejected`, `not_run` and `pages` (keys of the page numbers as strings).

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    result = _result(records)
    result["pages"] = {str(number): records[number] for number in sorted(records)}
    return result


def _result(records: Dict[int, dict]) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Combine the page records, in page order, into the result of the language step.

    Inputs:
        records (Dict[int, dict]): page number to the page record {annotations, rejected, not_run}

    Outputs:
        result (dict): `annotations` (all pages in order), `rejected` (the sum) and `not_run` (the pages not answered).

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    annotations: List[dict] = []
    for number in sorted(records):
        annotations.extend(records[number]["annotations"])
    return {
        "annotations": annotations,
        "rejected": sum(records[number]["rejected"] for number in records),
        "rejected_correct": sum(records[number].get("rejected_correct", 0) for number in records),
        "dropped_scope": sum(records[number].get("dropped_scope", 0) for number in records),
        "comment_language_replaced": sum(records[number].get("comment_language_replaced", 0) for number in records),
        "not_run": [number for number in sorted(records) if records[number]["not_run"]],
    }


def language_report(
    pages: List[str],
    call: Callable,
    ctx: StepContext,
    entries: List[Dict],
    language: str,
    existing: Optional[Dict[int, dict]] = None,
    on_page: Optional[Callable[[int, Dict[str, Any]], None]] = None,
    page_modes: Optional[Dict[int, str]] = None
) -> Dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Run the language check on each page and collect the findings, resuming from the pages already answered.

    Details:
        A page whose number is in `existing` is not sent to the model again; its saved record is used as it is.
        After each page that was sent to the model (answered or not run), `on_page` receives the partial result
        of the pages done so far (see _partial), so a stop loses nothing already answered. A blank page is skipped
        as before and leaves no record.

    Inputs:
        pages (List[str]): page texts
        call (Callable): the model call function
        ctx (StepContext): the step context
        entries (List[Dict]): the valid language entries
        language (str): report language
        existing (Dict[int, dict] | None): page number to the saved record of a page already answered; None for none
        on_page (Callable[[int, dict], None] | None): called with the page number and the partial result after
            each page sent to the model; None changes nothing
        page_modes (Dict[int, str] | None): correction mode of a front page (N3): `none` pages are not sent,
            `spelling_only` pages keep only the spelling findings, any other page or a page absent from the map
            is judged in full; None changes nothing. An unknown mode is refused before any call.

    Outputs:
        Dict - With 'annotations', 'rejected', 'not_run'.

    Raises:
        NotRun - If an unretriable error occurs; the pages answered before it are already given to on_page.
    --------------------------------------------------------------------------
    """
    records: Dict[int, dict] = dict(existing or {})
    modes = dict(page_modes or {})
    for page_number, mode in modes.items():
        if mode not in PAGE_MODES:
            raise ValueError(f"unknown language mode '{mode}' for page {page_number}")
    valid_codes = {e["code"] for e in entries}
    spelling_value = spelling_codes(entries)
    accepted = load_accepted(language)
    
    # Plan 42: a sentence cut by a page break is completed at the bottom of its page and dropped at the top of the next.
    skipped = frozenset(number for number, mode in modes.items() if mode == NONE_PAGE_MODE)
    cuts = page_cut.plan_cuts(pages, page_cut.load_settings(), skipped)

    table_txt = table_text(entries, language)
    # Plan 22 task 1: a comment in the other language takes the label of its code in the report language
    label_map = {e["code"]: e.get(f"label_{language}") or e.get("label_en", "") for e in entries}
    hints = load_hints(LANGUAGE_HINTS_PATH)
    min_words = int(ugs_config.load(ugs_config.default_path())[COMMENT_MIN_WORDS_KEY])
    
    for i, page_text in enumerate(pages):
        page_num = i + 1
        
        if page_num in records:
            continue
        if not page_text.strip():
            continue
        mode = modes.get(page_num, FULL_PAGE_MODE)
        if mode == NONE_PAGE_MODE:
            continue
            
        cut = cuts[i]
        if cut["drop"] and (records.get(page_num - 1) or {}).get("not_run"):
            # The page before did not run, so nobody judged the fragment this page opens with: it stays on this page.
            cut = dict(cut, drop="", drop_line=None)
        sent_text, appended = page_cut.apply_cut(page_text, cut)
        own_text = page_cut.apply_cut(page_text, dict(cut, append=""))[0]
        prompt = fill(
            ctx.prompts["language"],
            {
                "LANGUAGE_TABLE": table_txt,
                "SECTION": sent_text,
                "LANGUAGE_OF_REPORT": language
            }
        )
        
        answer = None
        last_err = None
        
        for attempt in range(ctx.grade_retries + 1):
            try:
                answer = call(prompt, ctx.schemas["language"])
                break
            except NotRun as e:
                last_err = e
                if not e.retryable:
                    raise
                # retryable, continue loop
        
        if answer is None:
            records[page_num] = {"annotations": [], "rejected": 0, "not_run": True}
        else:
            records[page_num] = _answer_record(answer, page_num, sent_text, valid_codes, spelling_value, accepted,
                                               report_language=language, labels=label_map, hints=hints,
                                               min_words=min_words, appended=appended, own_text=own_text)
            if mode == SPELLING_ONLY_PAGE_MODE:
                kept = [a for a in records[page_num]["annotations"] if a["code"] in spelling_value]
                # M1: the findings of another code are dropped by the page's scope, and the count is kept.
                records[page_num]["dropped_scope"] = len(records[page_num]["annotations"]) - len(kept)
                records[page_num]["annotations"] = kept
        if on_page is not None:
            on_page(page_num, _partial(records))
        
    # The final file keeps `pages` as the partial does, so `run --retry-blocked` can remove only the pages that did
    # not run and a resume re-sends only those (plan 31, review round 1).
    return _partial(records)


def _comment_in_report_language(comment: str, report_language: str, hints: Dict[str, List[str]],
                                min_words: int) -> bool:
    """
    --------------------------------------------------------------------------
    Purpose:
        Tell whether a finding's comment is kept as written: it is kept when it is too short to judge, when the
        detector cannot decide its language, or when it is in the report language (plan 22, R01 case 3).

    Inputs:
        comment (str): the comment as the model wrote it (proposal and reason).
        report_language (str): the language of the report, 'fr' or 'en'.
        hints (dict): the detector's common-word lists, from language_hints.json.
        min_words (int): comments with fewer words are kept, never judged on a guess.

    Outputs:
        bool: True when the comment is kept.

    Raises:
        None. A comment the detector cannot decide is kept (LanguageUndecidable is caught here).
    --------------------------------------------------------------------------
    """
    if len(re.findall(r"\w+", comment)) < min_words:
        return True
    try:
        detected = detect_language([comment], hints)
    except LanguageUndecidable:
        return True
    return detected == report_language


def _placed(page_num: int, quote: str, norm_quote: str, norm_own: str, norm_appended: str) -> Tuple[int, str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Say on which page a finding is drawn and with which quote, when the page was sent with the start of the next
        page added at the end of its body (plan 42).

    Details:
        A quote that lies in the page's own text stays on the page. A quote found only in the added words goes to the next
        page, where those words are printed. A quote that crosses the break is cut to its part on this page, the longest
        one that is followed by the start of the added words. Anything else keeps the page and the quote as given.

    Inputs:
        page_num (int): the page that was sent.
        quote (str): the quote as the model gave it.
        norm_quote (str): the quote, normalised.
        norm_own (str): the normalised page text without the added words.
        norm_appended (str): the normalised added words, "" when none.

    Outputs:
        placed (tuple): (page of the annotation, quote of the annotation).

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    if not norm_appended or norm_quote in norm_own:
        return page_num, quote
    if norm_quote in norm_appended:
        return page_num + 1, quote
    words = norm_quote.split()
    for cut in range(len(words) - 1, 0, -1):
        head, tail = " ".join(words[:cut]), " ".join(words[cut:])
        if head in norm_own and norm_appended.startswith(tail):
            return page_num, head
    return page_num, quote


def _answer_record(answer: dict, page_num: int, page_text: str, valid_codes: set,
                   spelling_code_value: Any = None, accepted: Optional[set] = None,
                   report_language: Optional[str] = None, labels: Optional[Dict[str, str]] = None,
                   hints: Optional[Dict[str, List[str]]] = None, min_words: int = 0, appended: str = "",
                   own_text: Optional[str] = None) -> dict:
    """
    --------------------------------------------------------------------------
    Purpose:
        Turn the model answer of one page into its record: the findings that name a valid code and quote the page.

    Inputs:
        answer (dict): the model answer, with a `findings` list
        page_num (int): the page number
        page_text (str): the page text the quotes must be found in, as the model was shown it (a sentence cut by a
            page break completed, the fragment that opened the page removed)
        valid_codes (set): the codes of the language table
        spelling_code_value (str | set | None): the code or codes of the spelling classes (see spelling_codes)
        appended (str): the words of the next page added at the end of this page's body, "" when none; a quote
            found only there is placed on the next page, a quote across the break is cut to its part on this page
        own_text (str or None): the page text without the appended words; None reads page_text

    Outputs:
        record (dict): {annotations, rejected, not_run: False}; a finding with an unknown code or a quote not in the
        page is counted as rejected; a repeated (code, quote) on the page is kept once.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    findings = answer.get("findings", [])
    # One code (an older table) or a set of codes (the classes O and G): a spelling finding is judged against the reform pairs.
    if spelling_code_value is None:
        spelling_codes_value = frozenset()
    elif isinstance(spelling_code_value, str):
        spelling_codes_value = frozenset({spelling_code_value})
    else:
        spelling_codes_value = frozenset(spelling_code_value)
    rejected = 0
    rejected_correct = 0
    replaced = 0
    seen = set()
    # N1: a spelling finding is refused only when it is a variant of the same word (see _variant_only). A dict is
    # load_accepted's output; a plain set is read as one reform pair per two members.
    if isinstance(accepted, dict):
        partners = accepted
    else:
        members = [normalize(word).casefold() for word in (accepted or ())]
        partners = {word: set(members) - {word} for word in members}
    page_annotations = []
    
    for f in findings:
        code = f.get("code")
        quote = f.get("quote", "")
        
        if code not in valid_codes:
            rejected += 1
            continue
            
        # Check if quote is in page
        # We check if normalized quote is a substring of normalized page text
        norm_quote = normalize(quote)
        norm_page = normalize(page_text)
        
        if norm_quote not in norm_page:
            rejected += 1
            continue

        annotation_page, quote = _placed(page_num, quote, norm_quote, normalize(own_text if own_text is not None else page_text),
                                         normalize(appended))

        # N1: a spelling finding is refused when its quote is an accepted spelling (either form of a 1990 reform
        # pair) or when its proposal equals the quote: the word is correct, so a finding on it is never a fault.
        proposal = normalize(f.get("proposed", "")).casefold()
        same_word = proposal == norm_quote.casefold()
        if code in spelling_codes_value and (same_word or _variant_only(norm_quote.casefold(), proposal, partners)):
            rejected_correct += 1
            continue
            
        key = (code, norm_quote)
        if key in seen:
            continue
        seen.add(key)
        
        proposed = f.get("proposed", "")
        reason = f.get("reason", "")
        
        if proposed:
            comment = f"{proposed} - {reason}" if reason else proposed
        else:
            comment = reason
        # Plan 22 task 1 (R01 case 3): a comment in the other language is replaced by the label of its code
        if report_language is not None and comment and not _comment_in_report_language(
                comment, report_language, hints or {}, min_words):
            if not (labels or {}).get(code):
                raise LanguageDataError(f"no label for code '{code}' in the report language")
            comment = labels[code]
            replaced += 1

        page_annotations.append({
            "page": annotation_page,
            "kind": "language",
            "code": code,
            "quote": quote,
            "rect": None,
            "comment": comment
        })
    return {"annotations": page_annotations, "rejected": rejected, "rejected_correct": rejected_correct,
            "comment_language_replaced": replaced, "not_run": False}
