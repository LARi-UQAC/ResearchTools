# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-18

"""
page_roles_check - the vision model says what each first page of a report is, and so where the content begins (Issue #126,
owner 2026-12-18).

Pipeline stage: work-ugs-audit, preparation of a report, before the search for pictures and tables. Some reports open with a
presentation page and a table of contents, others begin on the first page of content, some carry half a page of contents above
the text. A rule of a program (a marker word, a number of words or lines) cannot tell them all apart: measured 2026-12-18 on
nine reports, four had a presentation, contents or list page graded as content. The owner ruled that no threshold decides where
the content begins, so the vision model looks at the pages one after the other from page 1 and names the role of each. It stops
at the first page it calls content: that page is where the content begins. Nothing here names a model tag (R2). The images go to
the local model only, and the document written holds page numbers, roles and, for a contents block inside a content page, the
first and last line of that block (kept in the work folder, never printed).
"""
import json
import re
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

SCRIPTS_DIR = Path(__file__).resolve().parent
FIGURE_SCRIPTS = SCRIPTS_DIR.parent.parent / "figure-review" / "scripts"
for _folder in (SCRIPTS_DIR, FIGURE_SCRIPTS):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))

import front_pages
import page_roles
import ugs_ask
import ugs_config

PROMPT_FILE = SCRIPTS_DIR.parent / "prompts" / "page_roles.md"
CHECK_PROMPT_FILE = SCRIPTS_DIR.parent / "prompts" / "contents_check.md"
SCHEMAS_FILE = SCRIPTS_DIR.parent / "prompts" / "schemas.json"
SETTING_KEYS = ("dpi", "retries", "late_pages")
STATE_FILE = "page_roles.json"
FRONT_ROLES = ("cover", "version_signature", "table_of_contents", "list_of_figures", "list_of_tables", "executive_summary")
LIST_MARKERS = ("table_of_contents_markers", "figure_list_markers", "table_list_markers")
LIST_ROLES = ("table_of_contents", "list_of_figures", "list_of_tables")
ROLE_CONTENT = "content"
EXCLUDED_ROLES = ("cover", "version_signature")  # pages never read or judged, as page_coverage's excluded roles
DONE, NOT_RUN = "done", "not_run"
CODE_INVALID = "invalid"
SPACES_RE = re.compile(r"\s+")


def read_settings(path: Optional[Path] = None) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read the settings of the page role check from the configuration file (the `page_roles_check.*` keys).

    Inputs:
        path (Path or None): the configuration JSON; None reads ugs_config.default_path().

    Outputs:
        settings (dict): dpi, retries and late_pages, positive numbers.

    Raises:
        ValueError: the file is unreadable or a key is absent, not a number or not positive (R3, the message names the key).
    --------------------------------------------------------------------------
    """
    config_path = ugs_config.default_path() if path is None else Path(path)
    try:
        config = ugs_config.load(config_path)
    except (OSError, ValueError) as exc:
        raise ValueError(f"the page role check settings are unreadable ({config_path.name}): {exc}") from None
    settings: Dict[str, Any] = {}
    for key in SETTING_KEYS:
        value = config.get(f"page_roles_check.{key}")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise ValueError(f"key 'page_roles_check.{key}' is missing or not a positive number in {config_path.name}")
        settings[key] = value
    return settings


def _normal(text: str) -> str:
    """Purpose: A line in the form used to find it again: single spaces, lower case, no accents. Inputs: text (str). Outputs: str."""
    return SPACES_RE.sub(" ", page_roles._normalize(text)).strip()


def locate_block(text: str, first: str, last: str) -> Optional[Tuple[int, int]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Find, in a page, the lines of a contents block from the first and the last line the model copied.

    Details:
        A line is found when it is the same as the copied one, spaces, case and accents ignored, and failing that when it
        CONTAINS the copied one: the text layer of a page often joins a whole contents list into one line (measured 2026-12-18 on
        a report whose half page of contents is one line with seven dot leaders), so the model copies a part of that line. The
        block is not found when a line is empty or absent, or when the last line comes before the first. The search is on the page
        text it is given, because the text that is graded differs from the text the model read (tables are added to it), so a
        line number saved earlier would be wrong. A block found by containment is confirmed by the second question like any other.

    Inputs:
        text (str): the page text.
        first (str): the first line of the block as the model copied it.
        last (str): the last line of the block.

    Outputs:
        tuple | None: (index of the first line, index of the last line), counted from 0 in text.split("\\n"), or None.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    wanted_first, wanted_last = _normal(first), _normal(last)
    if not wanted_first or not wanted_last:
        return None
    lines = [_normal(line) for line in text.split("\n")]

    def find(target: str, begin: int) -> Optional[int]:
        same = next((index for index in range(begin, len(lines)) if lines[index] == target), None)
        if same is not None:
            return same
        return next((index for index in range(begin, len(lines)) if target in lines[index]), None)

    start = find(wanted_first, 0)
    if start is None:
        return None
    end = find(wanted_last, start)
    return None if end is None else (start, end)


def _validator() -> Callable[[Any], Tuple[Any, Optional[str]]]:
    """
    Purpose: Build the check of an answer: a non-empty list of known roles, and two texts for the contents block.
    Inputs: None.
    Outputs: Callable: validate(answer) -> (value, None) when valid, (None, a fault sentence) when not, as ugs_ask.ask expects.
    """
    schema = json.loads(SCHEMAS_FILE.read_text(encoding="utf-8"))["page_roles"]
    known = schema["properties"]["roles"]["items"]["enum"]

    def validate(answer: Any) -> Tuple[Any, Optional[str]]:
        """
        Purpose: Check one answer of the model.
        Inputs: answer (Any): the decoded JSON answer.
        Outputs: tuple: ({roles, contents_first_line, contents_last_line}, None) or (None, the fault).
        """
        if not isinstance(answer, dict) or not isinstance(answer.get("roles"), list) or not answer["roles"]:
            return None, "the answer needs a non-empty list `roles`"
        if any(role not in known for role in answer["roles"]):
            return None, "`roles` holds only: " + ", ".join(known)
        roles = [ROLE_CONTENT] if ROLE_CONTENT in answer["roles"] else [role for role in known if role in answer["roles"]]
        present = answer.get("contents_block_present")
        if not isinstance(present, bool):
            return None, "the answer needs `contents_block_present`, true or false"
        return {"roles": roles, "contents_block_present": present,
                "contents_first_line": str(answer.get("contents_first_line") or "") if present else "",
                "contents_last_line": str(answer.get("contents_last_line") or "") if present else ""}, None
    return validate


def _check_validator() -> Callable[[Any], Tuple[Any, Optional[str]]]:
    """
    Purpose: Build the check of the answer to the question that confirms a contents block: one true or false.
    Inputs: None.
    Outputs: Callable: validate(answer) -> (value, None) when valid, (None, a fault sentence) when not, as ugs_ask.ask expects.
    """
    def validate(answer: Any) -> Tuple[Any, Optional[str]]:
        """Purpose: Check one answer. Inputs: answer (Any). Outputs: ({is_contents: bool}, None) or (None, the fault)."""
        if not isinstance(answer, dict) or not isinstance(answer.get("is_contents"), bool):
            return None, "the answer needs `is_contents`, true or false"
        return {"is_contents": answer["is_contents"]}, None
    return validate


def _settle_block(text: str, answer: Dict[str, Any], call: Callable, template: str, schema: Dict[str, Any],
                  validate: Callable, retries: int) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Decide whether the contents block a content page declares is a real one. Measured 2026-12-18: asked for the first and the
        last line of a block, the model gave the first and the last line of a whole page of ordinary text for two reports that
        have no contents at all, so the declaration alone is never trusted.

    Details:
        The two lines must be found in the page text, and the lines between them, and only them, go to an independent question:
        is this text a list of titles each followed by a page number? Only a yes keeps the block. No size or count decides.
        A block that is not found, or that the second question refuses or does not answer, is not kept and the record says why.

    Inputs:
        text (str): the page text.
        answer (dict): the validated answer of the page (contents_first_line, contents_last_line).
        call, template, schema, validate, retries: the question that confirms the block, as ugs_ask.ask takes them.

    Outputs:
        dict: `block_found` (the lines were found in the page), `block_confirmed` (the second question said yes) and `block`
        ({first, last}) only when both hold.

    Raises:
        NotRun: the model could not be reached (see ugs_ask.ask).
    --------------------------------------------------------------------------
    """
    found = locate_block(text, answer["contents_first_line"], answer["contents_last_line"])
    if found is None:
        return {"block_found": False, "block_confirmed": False, "block": None,
                "declared": {"first": answer["contents_first_line"], "last": answer["contents_last_line"]}}
    lines = text.split("\n")[found[0]:found[1] + 1]
    verdict = ugs_ask.ask_usable(call, template.replace("{{BLOCK}}", "\n".join(lines)), schema, None, None, validate, retries=retries)
    confirmed = bool(verdict and verdict["is_contents"])
    return {"block_found": True, "block_confirmed": confirmed,
            "block": {"first": answer["contents_first_line"], "last": answer["contents_last_line"]} if confirmed else None}


def is_list_page(roles: List[str]) -> bool:
    """Purpose: Tell whether a page is only a table of contents or a list of figures or tables. Inputs: roles (list of str), the
    roles the model gave. Outputs: bool, False when the page also holds content."""
    return ROLE_CONTENT not in roles and any(role in LIST_ROLES for role in roles)


def names_a_list(text: str) -> bool:
    """
    Purpose: Tell whether a page names a table of contents or a list of figures or tables anywhere in its text, in either
        language: a reason to ask the model what the page is, never a decision.
    Inputs:
        text (str): the text of the page.
    Outputs:
        bool: True when a marker of assets/front_matter.json is in the text, case and accents ignored.
    Raises:
        front_pages.FrontMatterConfigError: the marker file is missing or malformed.
    """
    data = front_pages.load_front_matter()
    flat = front_pages._normalize(text)
    return any(front_pages._normalize(word) in flat for key in LIST_MARKERS for words in data[key].values() for word in words)


def check_report(pdf_path: Path, texts: List[str], call: Callable, settings: Dict[str, Any], fit: Dict[str, Any],
                 image_dir: Path, state: Optional[Dict[str, Any]] = None,
                 on_page: Optional[Callable[[Dict[str, Any]], None]] = None) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Show the pages of a report to the vision model one after the other from page 1, and stop at the first page it calls
        content: that page is where the content begins. Then ask about the later pages that may be a list.

    Details:
        A summary or a foreword is content and may stand before the table of contents (measured 2026-12-28: five reports of
        five). So, in the `late_pages` pages that follow the first content page, a page that names a list, or that follows a
        page the model called a list, is asked too. The model decides, as before. A late page with no usable answer is
        `not_run` and stays content; the check goes on.
        No number decides where the content begins: the model does, page by page. A page already `done` in `state` is not
        asked again, so a stopped run resumes. A page that answers `content` and also holds a contents block gives the first
        and the last line of the block, found again in the page text (`block` is None when they are not found, and the page
        says so). An answer that stays unusable after the asks again makes the page `not_run` and ends the check, because
        nobody knows where the content begins past that page (R8): the report keeps the roles of the script and the document
        says `complete` false. A refusal that is not retryable propagates, after `on_page` saved the pages done so far.

    Inputs:
        pdf_path (Path): the PDF of the report.
        texts (List[str]): the text of each page, in order, for the model to copy a line from and to find the block again.
        call (Callable): the vision call, call(prompt, schema, images=None) -> dict.
        settings (dict): the result of read_settings (dpi, retries, late_pages).
        fit (dict): max_long_edge, photo_colors and jpeg_quality of the image sent to the model.
        image_dir (Path): where the images of the pages are written.
        state (dict | None): the document saved by an earlier call, to resume.
        on_page (Callable | None): called with the document after each page, to save it.

    Outputs:
        dict: `pages` (per page number as text: status, roles, block, block_found, code), `first_content` (the page where the
        content begins, None when not known), `complete` (true when first_content is known and no page is not run).

    Raises:
        NotRun: the model could not be reached (see ugs_ask.ask).
    --------------------------------------------------------------------------
    """
    import fitz
    from figure_image import fit_for_model

    doc: Dict[str, Any] = {"pages": dict((state or {}).get("pages", {})), "first_content": None, "complete": False}
    template = PROMPT_FILE.read_text(encoding="utf-8")
    schemas = json.loads(SCHEMAS_FILE.read_text(encoding="utf-8"))
    schema, check_schema = schemas["page_roles"], schemas["contents_check"]
    check_template = CHECK_PROMPT_FILE.read_text(encoding="utf-8")
    validate, validate_check = _validator(), _check_validator()
    document = fitz.open(str(pdf_path))
    first = None  # the first content page, once known
    listed = False  # the page before is a list of the front matter
    try:
        for number in range(1, min(document.page_count, len(texts)) + 1):
            if first is not None:
                if number > first + int(settings["late_pages"]):
                    break
                if not listed and not names_a_list(texts[number - 1]):
                    continue
            record = doc["pages"].get(str(number))
            if record is None or record["status"] != DONE:
                prompt = template.replace("{{TEXT}}", texts[number - 1] if texts[number - 1].strip() else "(the page has no text layer)")
                raw = image_dir / f"page_roles_p{number:03d}_raw.png"
                raw.parent.mkdir(parents=True, exist_ok=True)
                document[number - 1].get_pixmap(dpi=int(settings["dpi"])).save(str(raw))
                fitted = fit_for_model(raw, image_dir, fit["max_long_edge"], fit["photo_colors"], fit["jpeg_quality"])
                answer = ugs_ask.ask_usable(call, prompt, schema, [str(image_dir / fitted["file"])], None, validate,
                                     retries=int(settings["retries"]))
                if answer is None:
                    doc["pages"][str(number)] = {"status": NOT_RUN, "code": CODE_INVALID}
                    if on_page is not None:
                        on_page(doc)
                    if first is None:
                        return doc
                    listed = False
                    continue
                record = {"status": DONE, "roles": answer["roles"]}
                if answer["roles"] == [ROLE_CONTENT] and answer["contents_block_present"]:
                    record.update(_settle_block(texts[number - 1], answer, call, check_template, check_schema, validate_check,
                                                int(settings["retries"])))
                doc["pages"][str(number)] = record
                if on_page is not None:
                    on_page(doc)
            roles = doc["pages"][str(number)]["roles"]
            listed = first is not None and is_list_page(roles)
            if first is None and ROLE_CONTENT in roles:
                first = number
                doc["first_content"] = number
                doc["complete"] = True
    finally:
        document.close()
    return doc


def settle(doc: Dict[str, Any], script_roles: Dict[str, Any], script_excluded: List[Dict[str, Any]],
           page_count: int) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[int]]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Turn the model's pages into the front roles and the excluded pages of the report, and say on which pages the model and
        the script did not agree.

    Details:
        A check that is not complete changes nothing: the roles and the excluded pages of the script stay, and no page is
        listed as changed. Otherwise the pages before the first content page take their roles from the model: a cover or a
        version and signature page is excluded, the other front roles are front pages that no item needs. The pages from the
        first content page on are content: an exclusion of the script past that page (a signature table inside the report)
        is kept (the first content page itself is content, whatever the script said), a front role the script found past it is dropped.
        A later page that the model itself called a list takes that role, and `body_start` is then the page after the last of
        them, as in find_front_roles. A page of the report that holds a contents block gives
        `inline_contents` the first and last line of the block, which the language step does not read.

    Inputs:
        doc (dict): the result of check_report.
        script_roles (dict): front_roles of the script (find_front_roles).
        script_excluded (List[dict]): the excluded pages of the script, entries {"page", "reason"}.
        page_count (int): the number of pages of the report.

    Outputs:
        tuple: (front_roles, excluded, changed): the roles in the shape of find_front_roles with `inline_contents` when a block
        was found, the excluded pages in page order, and the sorted pages on which the model and the script disagree.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    if not doc.get("complete") or not doc.get("first_content"):
        return dict(script_roles), list(script_excluded), []
    first = int(doc["first_content"])
    roles: Dict[str, Any] = {key: None for key in FRONT_ROLES}
    for number in range(1, first):
        for role in doc["pages"][str(number)]["roles"]:
            roles[role] = (roles[role] or []) + [number]
    late = [number for number in sorted(int(key) for key in doc["pages"]) if number > first
            and is_list_page(doc["pages"][str(number)].get("roles") or [])]
    for number in late:
        for role in LIST_ROLES:
            if role in doc["pages"][str(number)]["roles"]:
                roles[role] = (roles[role] or []) + [number]
    roles["body_start"] = late[-1] + 1 if late else first
    blocks = {str(number): record["block"] for number, record in doc["pages"].items() if record.get("block")}
    if blocks:
        roles["inline_contents"] = blocks
    by_reason = {entry["page"]: entry["reason"] for entry in script_excluded}
    excluded = [entry for entry in script_excluded if entry["page"] > first]
    for number in range(1, first):
        page_roles_of = doc["pages"][str(number)]["roles"]
        if "cover" in page_roles_of:
            excluded.append({"page": number, "reason": page_roles.ROLE_COVER})
        elif "version_signature" in page_roles_of:
            kept = by_reason.get(number)
            excluded.append({"page": number, "reason": kept if kept in (page_roles.ROLE_SIGNATURE, page_roles.ROLE_VERSION)
                             else page_roles.ROLE_VERSION})
    excluded.sort(key=lambda entry: entry["page"])
    return roles, excluded, _disagreements(roles, excluded, script_roles, script_excluded, page_count)


def _page_role_sets(roles: Dict[str, Any], excluded: List[Dict[str, Any]], page_count: int) -> Dict[int, frozenset]:
    """Purpose: The set of front roles of each page, from roles and excluded pages, to compare two decisions. Inputs: roles
    (dict), excluded (list), page_count (int). Outputs: dict page -> frozenset of role names."""
    found: Dict[int, set] = {number: set() for number in range(1, page_count + 1)}
    for role in FRONT_ROLES:
        for number in roles.get(role) or []:
            if number in found:
                found[number].add(role)
    for entry in excluded:  # an excluded page is a cover or a version and signature page, whatever the roles list says
        if entry["page"] in found:
            found[entry["page"]].add("cover" if entry["reason"] == page_roles.ROLE_COVER else "version_signature")
    return {number: frozenset(values) for number, values in found.items()}


def _disagreements(roles: Dict[str, Any], excluded: List[Dict[str, Any]], script_roles: Dict[str, Any],
                   script_excluded: List[Dict[str, Any]], page_count: int) -> List[int]:
    """Purpose: The pages whose front roles differ between the model's decision and the script's. Inputs: the two decisions
    (roles and excluded pages each) and the page count. Outputs: sorted page numbers."""
    model = _page_role_sets(roles, excluded, page_count)
    script = _page_role_sets(script_roles, script_excluded, page_count)
    return sorted(number for number in model if model[number] != script[number])


def mask_inline_contents(pages: List[str], front_roles: Optional[Dict[str, Any]]) -> List[str]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Blank the lines of a contents block that sits on a content page, so the language step does not judge a list of
        section names as the student's writing.

    Details:
        The block is found again in the page text from its first and last line, because the text graded is not the text the
        model read. A block that is not found changes nothing.

    Inputs:
        pages (List[str]): the page texts, page 1 first.
        front_roles (dict | None): the front roles of report_meta.json.

    Outputs:
        List[str]: the page texts, with the lines of each block emptied; the input list is not changed.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    out = list(pages)
    for key, block in ((front_roles or {}).get("inline_contents") or {}).items():
        number = int(key)
        if not 1 <= number <= len(out):
            continue
        found = locate_block(out[number - 1], block.get("first", ""), block.get("last", ""))
        if found is None:
            continue
        lines = out[number - 1].split("\n")
        for index in range(found[0], found[1] + 1):
            lines[index] = ""
        out[number - 1] = "\n".join(lines)
    return out


def summary_row(doc: Optional[Dict[str, Any]], changed: List[int]) -> Dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        The numbers of the check for the run line and the annex: where the content begins, how many pages the model looked at
        and on which pages it differs from the script.

    Inputs:
        doc (dict | None): the document of check_report, None when the check did not run.
        changed (List[int]): the pages on which the model and the script disagree.

    Outputs:
        dict: `status` (done, not_run or not_applicable), and for a check that ran `first_content`, `pages_checked`, `changed`.

    Raises:
        None.
    --------------------------------------------------------------------------
    """
    if doc is None:
        return {"status": "not_applicable"}
    checked = sum(1 for record in doc["pages"].values() if record["status"] == DONE)
    if not doc.get("complete"):
        return {"status": NOT_RUN, "pages_checked": checked}
    return {"status": DONE, "first_content": doc["first_content"], "pages_checked": checked, "changed": list(changed)}
