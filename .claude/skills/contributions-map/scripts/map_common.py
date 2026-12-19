# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""Shared Types And Normalisation For The Contributions-Map-Viewer Skill.

# MapCommon — Define The Shared Corpus Types And The Text Normaliser

Every script in this skill imports its shared types from this module.
Nothing is copied between scripts: one owner per capability, as required
by the ResearchTools repository rules.
"""

import json
import os
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path

# MaxInputFileBytes — Inputs Larger Than This Are Refused Before Reading
MAX_INPUT_FILE_BYTES = 50 * 1024 * 1024

# MaxCorpusNodes — Papers Plus Future Works Refused Above This Count
MAX_CORPUS_NODES = 5000

# MapConfigPath — The Decision Values Live In A Data File Beside The Scripts
MAP_CONFIG_PATH = Path(__file__).resolve().parent / "map_config.json"

# RequiredConfigKeys — Every Key The Scripts Read, Each With Value And Provenance
REQUIRED_CONFIG_KEYS = (
    "coverage_overlap_threshold",
    "grouping_overlap_threshold",
    "axis_clustering_threshold",
    "recurrence_bonus_per_repeat",
    "rating_min",
    "rating_max",
    "ranked_statuses",
    "handoff_schema_version",
)

# FinalStatuses — The Only Statuses An Agent Judgement May Record
FINAL_STATUSES = ("covered", "partially-covered", "uncovered", "unjudgeable")

_CONFIG_CACHE = {}


def Load_Map_Config(config_path=None):
    """Load The Decision Values Of The Map As A Flat Dict.

    Inputs: config_path (optional path; default ``map_config.json`` beside
    this module).
    Outputs: dict mapping each required key to its value; a copy, so a
    caller may override one key for a test without touching the file.
    Raises: FileNotFoundError naming the file when it is missing, and
    ValueError naming the key and the file when a required key lacks its
    value or its provenance (R3, R4: no silent default).
    """
    path = Path(config_path) if config_path else MAP_CONFIG_PATH
    cache_key = str(path.resolve())
    if cache_key not in _CONFIG_CACHE:
        if not path.is_file():
            raise FileNotFoundError("Missing map configuration: %s" % path)
        data = json.loads(path.read_text(encoding="utf-8"))
        values = {}
        for key in REQUIRED_CONFIG_KEYS:
            entry = data.get(key)
            if not isinstance(entry, dict) or "value" not in entry or not entry.get("provenance"):
                raise ValueError(
                    "Missing configuration key '%s' in %s (needs a value and a provenance)"
                    % (key, path.name)
                )
            values[key] = entry["value"]
        _CONFIG_CACHE[cache_key] = values
    return dict(_CONFIG_CACHE[cache_key])


# ---------------------------------------------------------------------------
# Shared Types
# ---------------------------------------------------------------------------
@dataclass
class Paper:
    """One Corpus Paper, Identified By Its Citation Key And Year."""

    citekey: str
    year: int
    contribution_status: str = "unreadable"
    sentences: list = field(default_factory=list)
    title: str = ""


@dataclass
class FutureWork:
    """One Stated Future Work, Taken Verbatim From Its Source Paper."""

    fw_id: str
    citekey: str
    year: int
    statement: str
    category: str = ""
    effort: int = 0
    impact: int = 0


@dataclass
class Contribution:
    """One Contribution Sentence, With Its Evidence Marker And Position."""

    citekey: str
    year: int
    status: str
    sentences: list = field(default_factory=list)


@dataclass
class Corpus:
    """The Merged Corpus: Papers, Future Works And Contributions Together."""

    papers: dict
    future_works: list
    contributions: dict

    def Serialize_To_Json(self):
        """Serialise The Corpus To Plain JSON-Compatible Data."""
        return {
            "papers": {key: asdict(paper) for key, paper in self.papers.items()},
            "future_works": [asdict(future_work) for future_work in self.future_works],
            "contributions": {
                key: asdict(contribution)
                for key, contribution in self.contributions.items()
            },
        }


# ---------------------------------------------------------------------------
# Shared Text Normalisation
# ---------------------------------------------------------------------------
def Normalize_Text(text):
    """Normalise Text For Keyword Overlap: Lowercase, No Accents, One Space.

    Function words carry no concept: they are dropped so matching, grouping
    and axis terms compare content words only. Numbers, single letters and
    article section headings are dropped too: they are not concepts.
    """
    decomposed_text = unicodedata.normalize("NFKD", text or "")
    ascii_text = "".join(
        character for character in decomposed_text if not unicodedata.combining(character)
    )
    lowered_text = ascii_text.lower()
    spaced_text = re.sub(r"[^a-z0-9]+", " ", lowered_text)
    content_words = [
        word for word in re.sub(r"\s+", " ", spaced_text).strip().split()
        if word not in STOPWORDS
        and word not in SECTION_HEADINGS
        and not word.isdigit()
        and len(word) > 1
    ]
    return " ".join(content_words)


# Stopwords — English Function Words Dropped By Normalize_Text
STOPWORDS = frozenset(
    [
        "a", "an", "the", "and", "or", "but", "of", "to", "in", "on", "at",
        "for", "with", "by", "from", "as", "is", "are", "was", "were",
        "be", "been", "it", "its", "this", "that", "these", "those",
        "we", "our", "they", "their", "he", "she", "his", "her", "i",
        "you", "your", "not", "no", "do", "does", "did", "can", "could",
        "should", "would", "will", "shall", "may", "might", "must",
        "than", "then", "so", "such", "if", "when", "while", "because",
        "about", "into", "through", "over", "under", "between", "among",
        "per", "via", "et", "al",
    ]
)

# SectionHeadings — Article Section Titles Dropped By Normalize_Text.
# They are the structure of a paper, not its concepts: "Abstract",
# "Introduction", "Methodology", "Conclusion", "Limitations" and their
# siblings. Only the headings Martin named and the unambiguous ones are
# listed; content words such as "future", "work" and "paper" stay.
SECTION_HEADINGS = frozenset(
    [
        "abstract", "introduction", "methodology", "methods", "method",
        "conclusion", "conclusions", "limitation", "limitations",
        "results", "result", "discussion", "background",
        "references", "reference", "acknowledgements", "acknowledgments",
        "appendix", "appendices", "keywords", "keyword",
        "overview", "summary",
    ]
)


def _Trim_Double_Consonant(stem):
    """Drop A Doubled Final Consonant (running -> run), Except l, s, z."""
    if len(stem) > 2 and stem[-1] == stem[-2] and stem[-1] not in "aeioulsz":
        return stem[:-1]
    return stem


def Stem_Word(word):
    """Reduce A Word To Its Grouping Stem So Similar Terms Group Together.

    A light suffix stripper (not a full Porter stemmer): it removes the
    plural and verb-form suffixes that create the variants observed in
    this corpus (networks, clustering, designed, topologies, proposed).
    It never merges words that merely share a prefix (contraction vs
    contradiction keep different stems). The stem is a grouping key
    only, never displayed: the display label is the original word.
    """
    if len(word) <= 3:
        return word
    stem = word
    # (a) Plural: topologies -> topology, analyses -> analysis,
    # networks -> network, provides -> provide.
    if stem.endswith("ies") and len(stem) > 4:
        stem = stem[:-3] + "y"
    elif stem.endswith("yses") and len(stem) > 5:
        stem = stem[:-4] + "ysis"
    elif stem.endswith("es") and len(stem) > 4:
        stem = stem[:-2]
    elif stem.endswith("s") and len(stem) > 3 and not stem.endswith(("ss", "us", "is")):
        stem = stem[:-1]
    # (b) One derivational suffix: clustering -> cluster, designed ->
    # design, dynamically -> dynamic, composition -> compos. The
    # "ition"/"tion" strip is gated: the remaining stem must still be
    # substantial (length >= 5), so base words such as "condition"
    # (cond) and "position" (posi) are not gutted.
    if stem.endswith("ing") and len(stem) > 5:
        stem = _Trim_Double_Consonant(stem[:-3])
    elif stem.endswith("ed") and len(stem) > 4:
        stem = _Trim_Double_Consonant(stem[:-2])
    elif stem.endswith("ally") and len(stem) > 6:
        stem = stem[:-4]
    elif stem.endswith("ly") and len(stem) > 5:
        stem = stem[:-2]
    elif stem.endswith("ition") and len(stem) - 5 >= 5:
        stem = stem[:-5]
    elif stem.endswith("tion") and len(stem) - 4 >= 5:
        stem = stem[:-4]
    # (c) Silent e: "estimate" and "estimated" must share a stem, so a
    # trailing e is dropped from the stem.
    if len(stem) > 4 and stem.endswith("e"):
        stem = stem[:-1]
    return stem


# GenericConceptWords — Words That Are Not Concepts, Dropped From The
# Grouped Concept List (concept level only: the layout, axes and
# coverage keep using the unstemmed tokens). These are function words,
# generic academic verbs and adjectives ("we propose", "our approach",
# "the paper", "future work") — they carry no domain meaning. The
# stems are computed so every variant of a word is dropped (use/using,
# propose/proposed, provide/provided).
GENERIC_CONCEPT_WORDS = frozenset(
    [
        "adopt", "all", "approach", "based", "case", "consider",
        "expected", "extend", "further", "future", "general", "higher",
        "main", "note", "order", "paper", "present", "proposed",
        "prove", "provided", "second", "show", "use", "using",
        "where", "which", "work",
    ]
)
GENERIC_CONCEPT_STEMS = frozenset(
    Stem_Word(word) for word in GENERIC_CONCEPT_WORDS
)


def Group_Concept_Tokens(node_tokens, future_work_ids=None):
    """Group Concept Tokens By Stem, Keeping Only Shared Concepts.

    Returns a list of (stem, display_label, member_node_ids), one per
    group of tokens that share a stem and appear together in at least
    two distinct nodes (papers or future works). A word used by a single
    node only is not a shared concept: it is dropped. The display label
    is the most frequent original token in the group (shortest wins
    ties, then alphabetical), so the map shows a real word, never a
    stem. Member node ids are sorted.

    When future_work_ids is given, only concepts tied to at least one
    future work are kept: a word shared by papers only is dropped, even
    when it is shared. future_work_ids is a set of future-work node ids
    (the fw_id values); a list raises TypeError on the set intersection.
    The map's concepts are the vocabulary the language model uses, with
    the future-work text, to draft potential contributions — a paper-only
    concept would let it invent.

    NOTE FOR RESEARCHTOOLS (LLM): ResearchTools does not yet extract
    concepts linked to future works. Until it does, the future-work
    tokens here are derived from the future-work statement and category
    (Collect_Node_Tokens). When ResearchTools adds a dedicated
    per-future-work concepts/keywords field, prefer that field as the
    source of future-work tokens and keep this filter: a concept is
    useful only when it is tied to at least one future work.
    """
    token_nodes = {}
    for node_id, tokens in node_tokens.items():
        for token in set(tokens):
            token_nodes.setdefault(token, set()).add(node_id)
    stem_groups = {}
    for token, nodes in token_nodes.items():
        stem_groups.setdefault(Stem_Word(token), []).append((token, nodes))
    concepts = []
    for stem, members in stem_groups.items():
        # Generic words are not concepts ("all", "future", "work",
        # "main", "paper", "where", "approach", ...): they are dropped
        # even when shared by several nodes. The stem is checked so
        # every variant of a word is dropped (use/using, propose/
        # proposed, provide/provided).
        if stem in GENERIC_CONCEPT_STEMS:
            continue
        all_nodes = set().union(*[nodes for _, nodes in members])
        if len(all_nodes) < 2:
            continue
        # Future-work filter: a concept with no future-work member is
        # not useful to any future work, so it is dropped.
        if future_work_ids is not None and not (all_nodes & future_work_ids):
            continue
        display = sorted(members, key=lambda m: (-len(m[1]), len(m[0]), m[0]))[0][0]
        concepts.append((stem, display, sorted(all_nodes)))
    return sorted(concepts, key=lambda c: c[1])


# ---------------------------------------------------------------------------
# Shared File Loading
# ---------------------------------------------------------------------------
def Load_Json_File(file_path):
    """Load A JSON File, Naming The File And Line On Any Malformed Input."""
    _Check_File_Size(file_path)
    try:
        with open(file_path, encoding="utf-8") as input_file:
            return json.load(input_file)
    except FileNotFoundError:
        raise ValueError("Missing input file: %s" % Path(file_path).name) from None
    except OSError:
        raise ValueError(
            "Cannot read input file: %s" % Path(file_path).name
        ) from None
    except RecursionError:
        raise ValueError(
            "%s: input is nested too deeply to parse" % Path(file_path).name
        ) from None
    except UnicodeDecodeError:
        raise ValueError(
            "%s: input is not valid UTF-8" % Path(file_path).name
        ) from None
    except json.JSONDecodeError as decode_error:
        raise ValueError(
            "%s: line %d: malformed JSON: %s"
            % (Path(file_path).name, decode_error.lineno, decode_error.msg)
        ) from None


def _Check_File_Size(file_path):
    """Refuse An Input File Larger Than The Documented Limit."""
    try:
        file_size = os.path.getsize(file_path)
    except OSError:
        return
    if file_size > MAX_INPUT_FILE_BYTES:
        raise ValueError(
            "%s: input file is %d bytes, over the %d byte limit"
            % (Path(file_path).name, file_size, MAX_INPUT_FILE_BYTES)
        )


def Validate_Basename(basename):
    """Reject A Basename That Could Escape The Output Directory."""
    if not basename or basename in (".", "..") or "/" in basename or "\\" in basename:
        raise ValueError(
            "Invalid output basename: %r (no path separator or parent reference allowed)"
            % (basename,)
        )


def Load_Bib_Years(bib_path):
    """Read Paper Years From A Bib File, Keyed By Citation Key."""
    _Check_File_Size(bib_path)
    try:
        with open(bib_path, encoding="utf-8") as bib_file:
            bib_text = bib_file.read()
    except UnicodeDecodeError:
        raise ValueError(
            "%s: input is not valid UTF-8" % Path(bib_path).name
        ) from None
    except OSError:
        raise ValueError(
            "Cannot read input file: %s" % Path(bib_path).name
        ) from None
    bib_years = {}
    for entry_match in re.finditer(r"@\w+\s*\{([^,]+),", bib_text):
        # BoundEntryText — The Year Search Stays Inside This One Entry
        entry_end = _Find_Entry_End(bib_text, entry_match.start())
        entry_text = bib_text[entry_match.start():entry_end]
        year_match = re.search(r'year\s*=\s*[{"]?\s*(\d{4})', entry_text)
        if year_match:
            bib_years[entry_match.group(1).strip()] = int(year_match.group(1))
    return bib_years


def _Find_Entry_End(bib_text, entry_start):
    """Find Where One Bib Entry Ends: Its Closing Brace Or The Next Entry."""
    closing_brace = re.search(r"\n\}\s*(\n|$)", bib_text[entry_start:])
    next_header = re.search(r"@\w+\s*\{", bib_text[entry_start + 1:])
    next_entry = entry_start + 1 + next_header.start() if next_header else -1
    candidates = [len(bib_text)]
    if closing_brace:
        candidates.append(entry_start + closing_brace.end())
    if next_entry != -1:
        candidates.append(next_entry)
    return min(candidates)


def Tokens_Match(first_tokens, second_tokens, config=None):
    """Check Whether Two Token Sets Overlap Enough To Count As The Same Work."""
    if not first_tokens or not second_tokens:
        return False
    threshold = (config or Load_Map_Config())["grouping_overlap_threshold"]
    shared_tokens = first_tokens & second_tokens
    union_tokens = first_tokens | second_tokens
    return bool(union_tokens) and len(shared_tokens) / len(union_tokens) >= threshold


def Group_Recurrent_Future_Works(future_works, config=None):
    """Group Future Works By Token Overlap, Counting Recurrence.

    Returns a list of (representative FutureWork, recurrence count) pairs
    in first-seen order. Two future works group when the Jaccard overlap
    of their normalised statement tokens plus category reaches the
    ``grouping_overlap_threshold`` of the configuration, so the same work
    stated in different words is one group. An empty normalised statement
    never groups: it carries no content to compare.
    """
    config = config or Load_Map_Config()
    grouped_future_works = []
    representative_tokens = []
    for future_work in future_works:
        future_work_tokens = Group_Tokens(future_work)
        grouped = False
        if future_work_tokens:
            for group_index, grouped_entry in enumerate(grouped_future_works):
                if Tokens_Match(future_work_tokens, representative_tokens[group_index], config):
                    grouped_entry[1] += 1
                    grouped = True
                    break
        if not grouped:
            grouped_future_works.append([future_work, 1])
            representative_tokens.append(future_work_tokens)
    return [(entry[0], entry[1]) for entry in grouped_future_works]


def Group_Tokens(future_work):
    """Return The Token Set Used To Compare Two Future Works."""
    return set(Normalize_Text(future_work.statement).split()) | set(
        Normalize_Text(future_work.category).split()
    )


def Collect_Node_Tokens(corpus):
    """Collect Concept Tokens For Every Future Work And Every Paper."""
    node_tokens = {}
    for future_work in corpus.future_works:
        tokens = Normalize_Text(future_work.statement).split()
        if future_work.category:
            tokens.extend(Normalize_Text(future_work.category).split())
        node_tokens[future_work.fw_id] = tokens
    for paper in corpus.papers.values():
        tokens = []
        for sentence in paper.sentences:
            tokens.extend(Normalize_Text(sentence.get("text", "")).split())
            if sentence.get("kind"):
                tokens.extend(Normalize_Text(sentence["kind"]).split())
        if tokens:
            node_tokens[paper.citekey] = tokens
    return node_tokens
