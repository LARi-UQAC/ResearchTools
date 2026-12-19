# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-10

"""
std_common - shared pieces of the engineering-standards skill: the configuration reader,
a small HTML tree built on the standard library, and the confined writers.

No third-party import here, so the parsers and the reference tools run in any Python 3.10+.
"""

from __future__ import annotations

import json
import os
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Iterator

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "engineering-standards.json"

_REQUIRED_KEYS = ("attempts", "nav_timeout_s", "page_delay_s", "poll_s", "block_title_markers",
                  "http_user_agent", "http_max_bytes",
                  "search_limit", "related_depth", "related_max", "justification_min_chars",
                  "bib", "table", "providers")
# Keys every provider block carries; each adapter lists its own extra keys in its
# REQUIRED_KEYS, checked when the adapter is loaded.
_PROVIDER_KEYS = ("parser", "kind", "key_prefix", "cite_key_pattern", "catalogue_base",
                  "institution", "address", "expected_markers")
KINDS = ("standard", "law")
_KEY_RE = re.compile(r"^[a-z][a-z0-9]{2,60}$")
_PARSER_RE = re.compile(r"^std_[a-z0-9_]+$")


class ConfigError(Exception):
    """The configuration file is missing, unreadable, or lacks a key (R3)."""


class ParseError(Exception):
    """A catalogue page does not have the structure the adapter expects."""


def configure_streams() -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Put stdout and stderr on UTF-8 with replacement, so a French title or a
        U+2212 never crashes a JSON report on a cp1252 console.

    Inputs:
        None

    Outputs:
        None. Reconfigures sys.stdout and sys.stderr when they allow it.
    --------------------------------------------------------------------------
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read engineering-standards.json and return its plain values, after
        checking every key carries a value and a provenance (R3, R4).

    Inputs:
        path (str | Path | None): another config file, mainly for tests.

    Outputs:
        dict: key -> value, with 'providers' checked provider by provider.

    Raises:
        ConfigError: unreadable file, invalid JSON, a missing key, a missing
            provenance, or a provider block missing one of its keys.
    --------------------------------------------------------------------------
    """
    target = Path(path) if path else CONFIG_PATH
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError("%s: cannot read (%s)" % (target.name, type(exc).__name__)) from None
    except ValueError:
        raise ConfigError("%s: not valid JSON" % target.name) from None
    if not isinstance(raw, dict):
        raise ConfigError("%s: the top level must be an object" % target.name)
    values: dict[str, Any] = {}
    for key in _REQUIRED_KEYS:
        entry = raw.get(key)
        if not isinstance(entry, dict) or "value" not in entry:
            raise ConfigError("%s: key %r is missing or has no 'value'" % (target.name, key))
        if not str(entry.get("provenance") or "").strip():
            raise ConfigError("%s: key %r has no provenance (R4)" % (target.name, key))
        values[key] = entry["value"]
    attempts = values["attempts"]
    if not isinstance(attempts, list) or not attempts:
        raise ConfigError("%s: key 'attempts' must be a non-empty list" % target.name)
    for i, att in enumerate(attempts):
        for k in ("name", "headed", "fresh_profile", "settle_s", "human_window_s"):
            if not isinstance(att, dict) or k not in att:
                raise ConfigError("%s: attempts[%d] lacks %r" % (target.name, i, k))
    providers = values["providers"]
    if not isinstance(providers, dict) or not providers:
        raise ConfigError("%s: key 'providers' must be a non-empty object" % target.name)
    for name, block in providers.items():
        if not isinstance(block, dict):
            raise ConfigError("%s: provider %r must be an object" % (target.name, name))
        for k in _PROVIDER_KEYS:
            if k not in block:
                raise ConfigError("%s: provider %r lacks key %r" % (target.name, name, k))
        if not _PARSER_RE.match(str(block["parser"])):
            raise ConfigError("%s: provider %r parser must match std_<name>" % (target.name, name))
        if block["kind"] not in KINDS:
            raise ConfigError("%s: provider %r kind must be one of %s"
                              % (target.name, name, ", ".join(KINDS)))
    return values


def check_adapter_keys(adapter: Any, pcfg: dict[str, Any], provider: str) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Refuse a provider block that lacks a key its adapter needs (R3).

    Inputs:
        adapter (module): the provider parser, with REQUIRED_KEYS.
        pcfg (dict): provider block.
        provider (str): provider name, for the message.

    Outputs:
        None.

    Raises:
        ConfigError: a key listed by the adapter is missing from the block.
    --------------------------------------------------------------------------
    """
    for key in getattr(adapter, "REQUIRED_KEYS", ()):
        if key not in pcfg:
            raise ConfigError("provider %r lacks key %r needed by %s"
                              % (provider, key, adapter.__name__))


def provider_config(cfg: dict[str, Any], provider: str) -> dict[str, Any]:
    """
    --------------------------------------------------------------------------
    Purpose:
        Return one provider block, refusing a provider the config does not name.

    Inputs:
        cfg (dict): loaded configuration.
        provider (str): provider name, for example 'csa'.

    Outputs:
        dict: the provider block.

    Raises:
        ConfigError: the provider is not configured.
    --------------------------------------------------------------------------
    """
    block = cfg["providers"].get(provider)
    if block is None:
        raise ConfigError("provider %r is not configured (known: %s)"
                          % (provider, ", ".join(sorted(cfg["providers"]))))
    return block


# ----------------------------------------------------------------------------
# Minimal HTML tree. The catalogue pages are server-rendered HTML; a tree with
# tag, attributes and children is enough to read them, with no bs4 dependency.
# ----------------------------------------------------------------------------

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param",
         "source", "track", "wbr"}
_SKIP_TEXT = {"script", "style", "noscript", "template"}
_WS = re.compile(r"\s+")


class Node:
    """One element of the parsed page."""

    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag: str, attrs: dict[str, str], parent: "Node | None") -> None:
        self.tag = tag
        self.attrs = attrs
        self.children: list[Node | str] = []
        self.parent = parent

    def classes(self) -> set[str]:
        """The class names of the element."""
        return set((self.attrs.get("class") or "").split())

    def iter(self) -> Iterator["Node"]:
        """This element and every descendant element, in document order."""
        # An explicit stack, not recursion: a page of unclosed <p> or <option> tags
        # nests one level per element and would exhaust the interpreter's stack.
        stack: list[Node] = [self]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(c for c in reversed(node.children) if isinstance(c, Node))

    def find_all(self, tag: str | None = None, cls: str | None = None,
                 id_: str | None = None, pred: Callable[["Node"], bool] | None = None
                 ) -> list["Node"]:
        """Descendant elements matching every given criterion."""
        out = []
        for node in self.iter():
            if node is self:
                continue
            if tag and node.tag != tag:
                continue
            if cls and cls not in node.classes():
                continue
            if id_ and node.attrs.get("id") != id_:
                continue
            if pred and not pred(node):
                continue
            out.append(node)
        return out

    def find(self, tag: str | None = None, cls: str | None = None, id_: str | None = None,
             pred: Callable[["Node"], bool] | None = None) -> "Node | None":
        """First descendant matching, or None."""
        found = self.find_all(tag, cls, id_, pred)
        return found[0] if found else None

    def raw_text(self, skip_classes: set[str] | frozenset[str] = frozenset()) -> str:
        """
        Concatenated text, script and style content left out, and any element
        carrying one of skip_classes left out with its descendants (LégisQuébec
        repeats each historical reference in a hidden span, which would
        otherwise appear twice).
        """
        parts: list[str] = []
        # An explicit stack (see iter): the text of a deeply nested page is read
        # without recursion. A block element ends a word even when the HTML has no
        # space, so its closing space is pushed first and is popped after its children.
        stack: list[Node | str] = list(reversed(self.children))
        while stack:
            item = stack.pop()
            if isinstance(item, str):
                parts.append(item)
            elif item.tag not in _SKIP_TEXT and not (skip_classes and item.classes() & skip_classes):
                if item.tag in ("br", "p", "li", "div", "h1", "h2", "h3", "h4"):
                    stack.append(" ")
                stack.extend(reversed(item.children))
        return "".join(parts)

    def text(self, skip_classes: set[str] | frozenset[str] = frozenset()) -> str:
        """Text with whitespace collapsed and no-break spaces made plain."""
        return clean(self.raw_text(set(skip_classes)))


def clean(text: str) -> str:
    """Collapse whitespace, turn U+00A0 into a space, strip."""
    return _WS.sub(" ", text.replace("\xa0", " ")).strip()


class _Builder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {}, None)
        self.stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, {k: (v or "") for k, v in attrs}, self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in _VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, {k: (v or "") for k, v in attrs}, self.stack[-1])
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data: str) -> None:
        self.stack[-1].children.append(data)


def parse_html(html: str) -> Node:
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the element tree of a page. Tolerant: an unmatched end tag is
        ignored, an unclosed element closes with its parent.

    Inputs:
        html (str): page source.

    Outputs:
        Node: the root of the tree.
    --------------------------------------------------------------------------
    """
    builder = _Builder()
    builder.feed(html)
    builder.close()
    return builder.root


# ----------------------------------------------------------------------------
# Confined writers (R24) and small helpers.
# ----------------------------------------------------------------------------

def check_key(key: str) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Accept a citation key only in the form <body><year><base>, lower-case
        letters and digits, so it is safe as a file name and a BibTeX key.

    Inputs:
        key (str): candidate key.

    Outputs:
        str: the key, unchanged.

    Raises:
        ValueError: the key has another form.
    --------------------------------------------------------------------------
    """
    if not isinstance(key, str) or not _KEY_RE.match(key):
        raise ValueError("invalid key %r: lower-case letters and digits only" % key)
    return key


def contained_path(root: str | Path, name: str) -> Path:
    """
    --------------------------------------------------------------------------
    Purpose:
        Resolve root/name and refuse a result outside root (R24).

    Inputs:
        root (str | Path): allowed folder.
        name (str): file name inside it.

    Outputs:
        Path: the resolved path.

    Raises:
        ValueError: the path leaves the folder.
    --------------------------------------------------------------------------
    """
    base = Path(root).resolve()
    target = (base / name).resolve()
    if target != base and base not in target.parents:
        raise ValueError("path %s leaves %s" % (name, base))
    return target


def write_json_atomic(path: Path, data: Any) -> None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Write JSON through a .tmp file and os.replace, so a reader never sees
        a half-written record.

    Inputs:
        path (Path): destination.
        data (Any): JSON-serialisable value.

    Outputs:
        None. Creates the parent folder when needed and writes the file.
    --------------------------------------------------------------------------
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def write_text_atomic(path: Path, text: str) -> None:
    """Write text through a .tmp file and os.replace (see write_json_atomic)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def edition_year(edition: str | None) -> int | None:
    """
    --------------------------------------------------------------------------
    Purpose:
        Turn an edition suffix into a year: '23' -> 2023, '94' -> 1994,
        '2015' -> 2015. Two digits from 50 up are read as 19xx, the convention
        of the designations seen in the catalogue (Z432-94 is the 1994 edition).

    Inputs:
        edition (str | None): the digits after ':' or '-'.

    Outputs:
        int | None: the year, None when there is no edition.
    --------------------------------------------------------------------------
    """
    if not edition:
        return None
    value = int(edition)
    if len(edition) == 4:
        return value
    return 1900 + value if value >= 50 else 2000 + value


def status_from_words(word: str, status_words: dict[str, list[str]]) -> str:
    """
    --------------------------------------------------------------------------
    Purpose:
        Map a status text of any standards body to 'current', 'withdrawn' or
        'unknown', from the provider's status_words.

    Details:
        Withdrawn words are tried first, because a withdrawn word can contain
        a current one ('Inactive' contains 'active' on IEEE pages).

    Inputs:
        word (str): status text shown by the catalogue.
        status_words (dict): {'current': [...], 'withdrawn': [...]}, lower case.

    Outputs:
        str: one of current, withdrawn, unknown.
    --------------------------------------------------------------------------
    """
    low = clean(word or "").lower()
    for cls in ("withdrawn", "current"):
        if any(w in low for w in status_words.get(cls, [])):
            return cls
    return "unknown"


def embedded_json(html: str, marker: str) -> Any:
    """
    --------------------------------------------------------------------------
    Purpose:
        Read a JSON value written inside a page script right after a marker,
        for example the 'lifecycles: {...}' object of an IEC product page.

    Details:
        The value is decoded with json.JSONDecoder.raw_decode from the first
        '{' or '[' after the marker, so nested braces and strings holding a
        brace are read correctly, which a regular expression cannot do.

    Inputs:
        html (str): page source.
        marker (str): text that precedes the value, for example 'lifecycles:'.

    Outputs:
        Any: the decoded value, None when the marker is absent or the text
            after it is not JSON.
    --------------------------------------------------------------------------
    """
    i = html.find(marker)
    if i < 0:
        return None
    starts = [p for p in (html.find("{", i), html.find("[", i)) if p >= 0]
    if not starts:
        return None
    try:
        value, _ = json.JSONDecoder().raw_decode(html, min(starts))
    except ValueError:
        return None
    return value
