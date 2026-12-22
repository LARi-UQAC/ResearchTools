# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-22

"""
html_format.py - the deterministic, DOM-equivalent formatter of generated
HTML (plan 4, spec D-U8). Applied at the single exit point of
render.render_entry, in both modes, so every block the site receives is
readable in the WordPress editor: every entry occupies its own line, one
table row per student, one paragraph per grant, one list item per entry
(owner decision 4: separation first, 2-space nesting indent second).

Stage: imported by render.py (the exit), preview.py (the condensed-baseline
comparison behind the formatting_only classification, D-U8.4) and push_wp.py
(the drift gate's distinction between a reformat and a hand edit). Nothing
here touches the network or the disk: one module, pure functions, standard
library only.

THE correctness contract is structural, and it rests on ONE shared parse.
format_html tokenizes its input (tags, attributes, comments, text runs;
entity spellings kept raw, never unescaped), and re-emits the SAME token
sequence with whitespace moved: a line break per block-level child, a single
collapsed space inside an inline run. It never adds, drops, rewrites or
reorders tokens other than sorting the attributes of one tag (a cosmetic
ordering inside byte-identical raw slices: an attribute's name and quoted
value bytes are never altered). is_formatting_only(a, b) parses BOTH sides
and compares the normalized token sequences - where a whitespace-only text
run adjacent to a block boundary drops out (a browser renders nothing there,
which is exactly the whitespace the formatter moves) and every other token
must be byte-identical after internal-whitespace collapsing. Same parsed
text, same links, same tags, same attribute values, only whitespace moved.
The test suite closes the loop: for every fixture, both sides of every call
pass through the SAME reduction independently, the formatter's own output is
proved equivalent to its own input (is_formatting_only), and the output is
idempotent and re-parsable.

THE design call (memory.md "Do not"; plan 4 task 4/5): plan 3's drift gate
hashes the NORMALIZED block (dataset.block_hash), so a formatted planned
block against a baseline hashed from the OLD condensed render IS a hash miss
- the first reformat push would wedge on the drift refusal, page after page.
The call made here, explicitly: the drift gate stays byte-honest and is
classified, not weakened. In push_wp._process_page, a hash-missing block is
run through is_formatting_only(LIVE block, PLANNED block); only whitespace
equal - the SAME parsed text, tags and links - is a reformat (D-U8.4): it
passes the gate, the page writes (the existing pre-write backup captures the
live state), the existing read-back verifies it, and the existing
read-back-verified baseline advance migrates the hash to the formatted form.
A REAL hand edit changes a token - a word, a tag, an attribute, a link - so
is_formatting_only is False and the refusal is exactly what plan 3 shipped,
with its diff on stderr and zero PUTs. The two cases are observably different
by construction, and each direction is pinned by a test
(TestDriftClassification in Test/test_html_format.py). One deliberate hole is
closed: an empty live block against an equally-empty planned block WOULD pass
the token comparison, yet if the baseline holds content that is a wipe made
by hand, not a reformat - so classification requires both sides non-empty,
or byte-equal-and-already-at-baseline (which never reaches the gate). A
hand edit that only adds whitespace INSIDE a block is classified as a
reformat and canonically rewritten: it carries no content, the rewrite is
DOM-equivalent, and the pre-write backup still holds the exact bytes - the
drift refusal protects text, tags and links, and says so here rather than
pretending to protect bytes it rewrites by design.
"""
from __future__ import annotations

import re

from wp_errors import WpRefusal

# --------------------------------------------------------------- vocabulary

#: The identity profile: format_html returns its input untouched, without
#: parsing. preview.py renders the condensed baseline through it (the exact
#: bytes this module's absence would have produced), so its formatting_only
#: rows compare a block against its own unformatted twin.
RAW = "raw"

#: Void elements (HTML5): never push, never expect a closer.
VOID = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
})

#: Block-level boundaries: each occupies its own line (primary rule, D-U8.1).
#: br is deliberately NOT here: the guardrail names strong/em/a/br inline,
#: so a grant's internal lines keep flowing inside their own paragraph.
BLOCK = frozenset({
    "address", "article", "aside", "blockquote", "dd", "details", "dialog",
    "dir", "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer",
    "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hgroup", "hr",
    "li", "main", "menu", "nav", "ol", "p", "pre", "section", "table",
    "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
})

#: Profiles, as DATA (R0: the policy is visible here, not scattered in the
#: code). wordpress is the measured-safe policy of D-U8.1: no blank lines
#: inside a marker block; it starts there and is adjusted ONLY from a dated
#: read-back observation of the real site (owner decision 5, R13), recorded
#: in SKILL.md's guardrail section. generic allows blank lines between
#: top-level block siblings. raw is the identity (see RAW).
PROFILES = {
    "wordpress": {"blank_line_between_top_level_blocks": False},
    "generic": {"blank_line_between_top_level_blocks": True},
    RAW: None,  # None marks the identity profile: nothing to apply
}

# HTML's own whitespace is tab, LF, FF, CR and SPACE - and nothing else.
# U+00A0 (nbsp) and friends are CHARACTERS the browser renders (a French
# "1 000 $" keeps its unbreakable space), so this module never collapses,
# strips or moves them: every whitespace test below is explicitly ASCII.
_WS_CHARS = " \t\r\n\f"
_COLLAPSE_RE = re.compile(r"[ \t\r\n\f]+")
_TAG_OPEN_RE = re.compile(r"<([a-zA-Z][^\s/>=]*)")
_TAG_CLOSE_RE = re.compile(r"</([a-zA-Z][^\s>]*)\s*>")



class HtmlFormatError(WpRefusal):
    """A named refusal (R8): malformed HTML is never best-effort rewritten.

    Extends WpRefusal so the exit-code contract holds (a refusal, exit 2),
    and every message names the construct, never a content value (F9c
    discipline: malformed live content reaching a refusal message would echo
    a hand edit; the messages name tags and positions only).
    """


# ------------------------------------------------------------------ parsing

class _Node:
    """One element in the parsed tree: tag, attributes (raw slices), children."""

    __slots__ = ("tag", "attrs", "children", "is_void", "opaque_raw", "self_closed")

    def __init__(self, tag=None, attrs=(), children=None, is_void=False, opaque_raw=None,
                 self_closed=False):
        self.tag = tag                    # lowercase name, None for the root
        self.attrs = list(attrs)          # [(name_lower, raw_slice_with_quotes)]
        self.children = children if children is not None else []  # str | _Node
        self.is_void = is_void
        self.opaque_raw = opaque_raw      # comment / declaration: verbatim bytes
        self.self_closed = self_closed    # the input wrote it <x/>; emit it back


def _classify(tag):
    """True when a name is a block boundary for the separation rule."""
    return tag in BLOCK


def parse_tree(html_text):
    """
    --------------------------------------------------------------------------
    Purpose:
        Parse a fragment into a tree of _Node (root None), keeping every
        text run and every tag's attribute bytes RAW (entity spellings are
        never decoded, attribute values never rewritten - the R35 security
        property: an escaped canary stays escaped, byte for byte).

    Inputs:
        html_text (str): the fragment. "" parses to an empty tree.

    Outputs:
        root (_Node): children = the top-level runs and elements.

    Raises:
        HtmlFormatError: malformed input, named by construct (R8, task 1):
        an unclosed comment, an unterminated tag or attribute, a closing tag
        that does not match the open one (no implicit fix-up: a renderer
        emits balanced markup and a live block that is not balanced is not
        something this module rewrites on the way past), an unexpected close
        at top level, or a tag left open at the end.
    --------------------------------------------------------------------------
    """
    root = _Node()
    stack = [root]
    pos = 0
    length = len(html_text)
    while pos < length:
        lt = html_text.find("<", pos)
        if lt < 0:
            _push_text(stack, html_text[pos:])
            break
        if lt > pos:
            _push_text(stack, html_text[pos:lt])
        if html_text.startswith("<!--", lt):
            end = html_text.find("-->", lt + 4)
            if end < 0:
                raise HtmlFormatError("unclosed HTML comment at offset %d" % lt)
            stack[-1].children.append(_Node(opaque_raw=html_text[lt:end + 3]))
            pos = end + 3
            continue
        if html_text.startswith("<!", lt) or html_text.startswith("<?", lt):
            end = html_text.find(">", lt + 2)
            if end < 0:
                raise HtmlFormatError("unclosed declaration at offset %d" % lt)
            stack[-1].children.append(_Node(opaque_raw=html_text[lt:end + 1]))
            pos = end + 1
            continue
        if html_text.startswith("</", lt):
            match = _TAG_CLOSE_RE.match(html_text, lt)
            if match is None:
                raise HtmlFormatError("malformed closing tag at offset %d" % lt)
            name = match.group(1).lower()
            top = stack[-1]
            if top is root or top.tag != name:
                raise HtmlFormatError(
                    "closing tag </%s> at offset %d does not close the open %s"
                    % (name, lt, "top-level document" if top is root else "<%s>" % top.tag))
            stack.pop()
            pos = match.end()
            continue
        match = _TAG_OPEN_RE.match(html_text, lt)
        if match is None:
            # A literal '<' that opens nothing (HTML5 keeps it as text).
            _push_text(stack, "<")
            pos = lt + 1
            continue
        name = match.group(1).lower()
        cursor = match.end()
        attrs = []
        self_closing = False
        while True:
            ws = re.match(r"\s*", html_text[cursor:])
            cursor += ws.end()
            if cursor >= length:
                raise HtmlFormatError("tag <%s> at offset %d never terminates" % (name, lt))
            if html_text[cursor] == ">":
                cursor += 1
                break
            if html_text[cursor] == "/" and cursor + 1 < length and html_text[cursor + 1] == ">":
                self_closing = True
                cursor += 2
                break
            if html_text[cursor] in "\"'":
                raise HtmlFormatError(
                    "stray quote in tag <%s> at offset %d (an attribute "
                    "value must follow a name and '=')" % (name, cursor))
            name_match = re.match(r"[^\s/>=]+", html_text[cursor:])
            if name_match is None:
                raise HtmlFormatError("malformed attribute in tag <%s> at offset %d" % (name, cursor))
            attr_name = name_match.group(0)
            raw_end = cursor + len(attr_name)
            scan = raw_end
            if scan < length and html_text[scan] == "=":
                scan += 1
                while scan < length and html_text[scan].isspace():
                    scan += 1
                if scan < length and html_text[scan] in "\"'":
                    quote = html_text[scan]
                    close = html_text.find(quote, scan + 1)
                    if close < 0:
                        raise HtmlFormatError(
                            "unterminated quoted attribute value in tag "
                            "<%s> at offset %d" % (name, scan))
                    scan = close + 1
                else:
                    while scan < length and not html_text[scan].isspace() and html_text[scan] != ">":
                        scan += 1
            raw_slice = html_text[cursor:scan]
            attrs.append((attr_name.lower(), raw_slice))
            cursor = scan
        # Stable sort by attribute name (guardrail: a fixed order). The
        # raw slice of every attribute is re-emitted byte-identical: order
        # changes, bytes do not.
        attrs.sort(key=lambda pair: (pair[0], pair[1]))
        node = _Node(tag=name, attrs=attrs, is_void=(name in VOID or self_closing),
                     self_closed=self_closing)
        stack[-1].children.append(node)
        if not node.is_void:
            stack.append(node)
        pos = cursor
    if len(stack) > 1:
        raise HtmlFormatError("unclosed tag <%s> at end of fragment" % stack[-1].tag)
    _merge_text_runs(root)
    for child in root.children:
        if isinstance(child, _Node) and child.tag == "pre":
            raise HtmlFormatError(
                "<pre> holds significant whitespace; it is refused, never "
                "reflowed (this skill's renderers emit none)")
    return root


def _push_text(stack, run):
    if run:
        stack[-1].children.append(run)


def _merge_text_runs(node):
    """Merge adjacent text runs so the token stream is canonical."""
    merged = []
    for child in node.children:
        if isinstance(child, str) and merged and isinstance(merged[-1], str):
            merged[-1] += child
        else:
            merged.append(child)
    node.children = merged
    for child in merged:
        if isinstance(child, _Node):
            _merge_text_runs(child)


# --------------------------------------------------------------- reduction

def _flatten(nodes, out):
    for node in nodes:
        if isinstance(node, str):
            out.append(("text", node))
        elif node.opaque_raw is not None:
            out.append(("opaque", node.opaque_raw))
        elif node.is_void:
            out.append(("void", node.tag, tuple(node.attrs)))
        else:
            out.append(("open", node.tag, tuple(node.attrs)))
            _flatten(node.children, out)
            out.append(("close", node.tag, ()))


def _is_block_boundary(token):
    if token is None:
        return True                       # document edges
    kind = token[0]
    if kind in ("opaque",):
        return True
    if kind in ("open", "close"):
        return token[1] in BLOCK
    if kind == "void":
        return token[1] in BLOCK          # hr yes, br no (inline per the guardrail)
    return False


def reduce_dom(html_text):
    """
    --------------------------------------------------------------------------
    Purpose:
        The canonical token sequence a formatter may move whitespace
        around: every tag (name + sorted raw attributes), every comment and
        declaration verbatim, every text run collapsed to single spaces -
        and a whitespace-ONLY run dropped exactly where a browser renders
        nothing: when it touches a block boundary on at least one side. A
        run between two inline elements survives, so the space in
        "</strong> <a href=...>lien</a>" is load-bearing and a hand edit
        that removes it is NOT classified as formatting.

    Inputs:
        html_text (str): the fragment.

    Outputs:
        tokens (list[tuple]): the reduction. Equal reductions mean same
        parsed text, same tags, same links (attribute bytes), only
        whitespace moved.

    Raises:
        HtmlFormatError: from parse_tree (an unparseable fragment has no
        reduction; callers that must not raise catch it - see
        is_formatting_only).
    --------------------------------------------------------------------------
    """
    flat = []
    _flatten(parse_tree(html_text).children, flat)
    out = []
    for index, token in enumerate(flat):
        if token[0] == "text":
            collapsed = _COLLAPSE_RE.sub(" ", token[1])
            # Edge whitespace renders nothing where a block boundary (or
            # the document edge) sits adjacent - a line-wrap point - so it
            # is stripped there and an emptied run drops out. Between two
            # INLINE neighbours the space is rendered and survives (the
            # D12 '</strong> <a' proof), so removing an inline separator is
            # never classified as formatting.
            prev = flat[index - 1] if index else None
            nxt = flat[index + 1] if index + 1 < len(flat) else None
            if _is_block_boundary(prev):
                collapsed = collapsed.lstrip(" ")
            if _is_block_boundary(nxt):
                collapsed = collapsed.rstrip(" ")
            if not collapsed:
                continue
            out.append(("text", collapsed))
        else:
            out.append(token)
    # Two surviving whitespace-only runs can never sit adjacent (a merged
    # run would have collapsed differently), but pure-ws neighbours of each
    # other at an edge cannot arise either; no cleanup pass is needed.
    return out


def is_formatting_only(condensed, formatted):
    """
    --------------------------------------------------------------------------
    Purpose:
        The D-U8.4 classification (and the drift gate's question): True
        when both fragments parse and their reductions are equal - same
        parsed text, every link identical, only whitespace moved. Designed
        for the drift gate's reformat-versus-hand-edit call, and strict
        where strictness is the safe direction:

        - either side unparseable  -> False (an unverifiable pair is treated
          as a hand edit, so the drift refusal of plan 3 stands; a refusal
          message never echoes live content because no diff is even reached
          for the unparseable side... it IS reached, as real drift, by the
          caller - the refusal text is push_wp's, unchanged).
        - either side empty        -> False. The gate calls only on a hash
          MISS, and a miss where the live block is empty while the baseline
          holds content is a wipe by hand, not a reformat; a planned block
          that renders empty is nothing a formatter classified. Empty on
          either side is never formatting-only.
    Inputs:
        condensed (str), formatted (str): the two spellings of one block.
    Outputs:
        only_whitespace (bool): never raises.
    --------------------------------------------------------------------------
    """
    _ws = " \t\r\n\f"
    if not condensed.strip(_ws) or not formatted.strip(_ws):
        # A block with no content on either side explains nothing about a
        # hash miss (see Purpose): refuse the classification, keep the gate.
        return False
    try:
        return reduce_dom(condensed) == reduce_dom(formatted)
    except HtmlFormatError:
        return False


# -------------------------------------------------------------- formatting

def _attr_order(node):
    node.attrs.sort(key=lambda pair: (pair[0], pair[1]))
    for child in node.children:
        if isinstance(child, _Node):
            _attr_order(child)


def _open_tag_text(node):
    body = "<" + node.tag
    for _name, raw_slice in node.attrs:
        body += " " + raw_slice
    # A source written <x/> is re-emitted <x/>: the slash is syntax the
    # formatter may NOT drop (only whitespace moves; the reduction reads
    # the element as void either way, so equivalence holds, but the bytes
    # the editor shows stay faithful to what the site held).
    if node.self_closed:
        body += "/"
    return body + ">"


def _inline_element(node):
    if node.opaque_raw is not None:
        return node.opaque_raw
    if node.is_void:
        return _open_tag_text(node)
    return _open_tag_text(node) + "".join(
        (_COLLAPSE_RE.sub(" ", c) if isinstance(c, str) else _inline_element(c))
        for c in node.children) + "</%s>" % node.tag


def _has_block_descendant(node):
    for child in node.children:
        if isinstance(child, _Node):
            if child.opaque_raw is not None or child.tag in BLOCK:
                return True
            if _has_block_descendant(child):
                return True
    return False


def _serialize_inline_run(tokens):
    """One line from a maximal run of text/inline tokens."""
    out = []
    for token in tokens:
        if isinstance(token, str):
            out.append(_COLLAPSE_RE.sub(" ", token))
        else:
            out.append(_inline_element(token))
    line = "".join(out)
    # Leading/trailing collapsible whitespace against a block boundary
    # renders nothing; drop it (reduce_dom drops it the same way, which is
    # why the formatter's own output survives is_formatting_only).
    return line


def _emit_children(children, depth, blank_between_top, lines):
    indent = "  " * depth
    inline_buffer = []
    seen_block_child = False

    def flush_inline():
        if not inline_buffer:
            return
        # trim pure-whitespace edges of the run (boundary-adjacent spaces)
        run = list(inline_buffer)
        del inline_buffer[:]
        while run and isinstance(run[0], str) and not run[0].strip():
            run.pop(0)
        while run and isinstance(run[-1], str) and not run[-1].strip():
            run.pop()
        if not run:
            return
        line = _serialize_inline_run(run)
        # Every run edge here touches a block boundary (a run ends only at
        # a block/comment sibling, a block child's start, or the parent's
        # close) - the space there renders nothing: strip it. That keeps
        # the no-trailing-whitespace rule AND idempotence (reduce_dom
        # strips the same edges, so input and output reduce alike).
        line = line.strip(_WS_CHARS)
        if line:
            lines.append(indent + line)

    for child in children:
        if isinstance(child, str):
            if seen_block_child and child.strip():
                raise HtmlFormatError(
                    "text follows a block-level child inside one parent "
                    "(cannot reformat without changing what the editor sees)")
            if seen_block_child and not child.strip():
                continue          # boundary whitespace: dropped (see reduce_dom)
            inline_buffer.append(child)
            continue
        if child.opaque_raw is not None:
            flush_inline()
            lines.append(indent + child.opaque_raw)
            seen_block_child = True
            continue
        if child.tag not in BLOCK:
            # an inline element (incl. br, img, a, strong, em): joins the
            # current run - but never AFTER a block child (text and inline
            # content following a block-level sibling cannot be re-emitted
            # on one line without changing what the editor shows)
            if seen_block_child:
                raise HtmlFormatError(
                    "inline <%s> follows a block-level child inside one parent "
                    "(cannot reformat without changing what the editor sees)" % child.tag)
            inline_buffer.append(child)
            continue
        # a block-level element (void blocks like hr stand alone)
        flush_inline()
        if child.is_void:
            lines.append(indent + _open_tag_text(child))
            seen_block_child = True
            if blank_between_top and depth == 0:
                lines.append("")
            continue
        if _has_block_descendant(child):
            lines.append(indent + _open_tag_text(child))
            _emit_children(child.children, depth + 1, False, lines)
            lines.append(indent + "</%s>" % child.tag)
        else:
            # A leaf block (no block or comment descendants): children are
            # text runs and inline elements. Collapse EACH TEXT RUN on its
            # own - never the joined string, whose attribute bytes must
            # survive untouched. A pure-whitespace run at either edge sits
            # against the block boundary and renders nothing; drop it (the
            # reducer drops it the same way), keep every other run verbatim.
            parts = [(_COLLAPSE_RE.sub(" ", c) if isinstance(c, str) else _inline_element(c))
                     for c in child.children]
            # A part carries '<' iff it is an element's serialization; a
            # pure-whitespace, tag-free part is an edge text run.
            while parts and "<" not in parts[0] and not parts[0].strip(_WS_CHARS):
                parts.pop(0)
            while parts and "<" not in parts[-1] and not parts[-1].strip(_WS_CHARS):
                parts.pop()
            # edges that hold content still sit against the block boundary:
            # their outer space renders nothing (reduce_dom strips it the
            # same way - keep the two halves of the contract equal).
            if parts and "<" not in parts[0]:
                parts[0] = parts[0].lstrip(" ")
            if parts and "<" not in parts[-1]:
                parts[-1] = parts[-1].rstrip(" ")
            inner = "".join(parts)
            lines.append(indent + _open_tag_text(child) + inner + "</%s>" % child.tag)
        seen_block_child = True
        if blank_between_top and depth == 0:
            lines.append("")
    flush_inline()


def format_html(html_text, profile):
    """
    --------------------------------------------------------------------------
    Purpose:
        Re-indent a block for the editor, moving nothing but whitespace
        (D-U8.1: separation primary - one entry per line; the 2-space
        nesting indent secondary; inline strong/em/a/br stay inline with
        their text; attributes in a fixed order; no trailing whitespace;
        final newline). Deterministic and idempotent:
        format_html(format_html(x, p), p) == format_html(x, p) for every
        accepted x and p, and is_formatting_only(x, format_html(x, p)) is
        True for every accepted x (the suite proves both).

    Inputs:
        html_text (str): the rendered block ("" stays "" - renderers return
        "" for an empty section and the empty block must not gain a line).
        profile (str): "wordpress" (the shipped default, no blank lines
        inside a marker block - the measured-safe policy of D-U8.1, to be
        adjusted ONLY from a dated read-back observation, R13), "generic"
        (blank lines between top-level blocks), "raw" (identity: the
        preview's condensed-baseline re-render).

    Outputs:
        formatted (str): the reflowed block, newline-terminated when not
        empty.

    Raises:
        HtmlFormatError: an unknown profile, named with the closed set (R8,
        never a silent default); malformed HTML (see parse_tree); a block
        whose shape the formatter cannot reformat without touching what the
        browser sees (inline content after a block-level sibling, <pre>).
        An empty/whitespace-only block returns "" (nothing to format; not a
        refusal - renderers legitimately emit "").
    --------------------------------------------------------------------------
    """
    if profile not in PROFILES:
        raise HtmlFormatError(
            "unknown html_format profile %r (expected one of %s)"
            % (profile, sorted(PROFILES)))
    if profile == RAW:
        return html_text
    if not html_text or not html_text.strip(_WS_CHARS):
        return ""
    tree = parse_tree(html_text)
    _attr_order(tree)
    blank = PROFILES[profile]["blank_line_between_top_level_blocks"]
    lines = []
    _emit_children(tree.children, 0, blank, lines)
    while lines and not lines[-1].strip(_WS_CHARS):
        lines.pop()
    if not lines:
        return ""
    out = "\n".join(lines)
    if blank:
        out = re.sub(r"\n{3,}", "\n\n", out)
    return out + "\n"


def default_profile():
    """
    --------------------------------------------------------------------------
    Purpose:
        The profile a block is formatted with when the caller names none:
        wp-sync-config.json's html.default_profile, with its provenance (R0,
        R4), read once and cached (a pure module must not re-read the disk
        per block).

    Inputs:
        none (reads wp_config beside this module).

    Outputs:
        profile (str): "wordpress" under the shipped config.

    Raises:
        WpRefusal: from wp_config (missing file/key/provenance - every
        other config surface of this skill refuses the same way), or an
        unknown configured value (HtmlFormatError at first use names it).
    --------------------------------------------------------------------------
    """
    global _CACHED_DEFAULT_PROFILE
    if _CACHED_DEFAULT_PROFILE is None:
        import wp_config
        value = wp_config.config_value(wp_config.load_config(), "html.default_profile",
                                       wp_config.CONFIG_NAME)
        if value not in PROFILES:
            raise HtmlFormatError("config html.default_profile %r is not a known profile" % value)
        _CACHED_DEFAULT_PROFILE = value
    return _CACHED_DEFAULT_PROFILE


_CACHED_DEFAULT_PROFILE = None


# ------------------------------------------------------------- reporting

def dom_view(html_text):
    """
    --------------------------------------------------------------------------
    Purpose:
        The two facts a proof needs, spelled out: the visible text per block
        (in document order, whitespace collapsed) and every link's href (in
        document order, attribute bytes verbatim). Task 1's "parsed, not
        string-compared" check and task 3's local snapshot report run on
        this; equivalence itself is the stricter token comparison.

    Inputs:
        html_text (str): a fragment (raises on malformed, like parse_tree).

    Outputs:
        {"blocks": [collapsed text of each block-delimited run, "" entries
         dropped], "links": [the href attribute's raw slice of every <a>]}.
    --------------------------------------------------------------------------
    """
    flat = []
    _flatten(parse_tree(html_text).children, flat)
    segments = []
    current = []

    def flush():
        joined = _COLLAPSE_RE.sub(" ", "".join(current)).strip()
        if joined:
            segments.append(joined)
        current.clear()

    links = []
    for token in flat:
        kind = token[0]
        if kind == "text":
            current.append(token[1])
            continue
        if kind == "open":
            tag = token[1]
            if tag == "a":
                for name, raw_slice in token[2]:
                    if name == "href":
                        links.append(raw_slice)
            if tag in BLOCK:
                flush()          # a block opens a new visible segment
        elif kind == "close" and token[1] in BLOCK:
            flush()
        elif kind == "void" and token[1] in BLOCK:
            flush()
        # an opaque comment splits nothing visible: text runs across it
    flush()
    return {"blocks": segments, "links": links}
