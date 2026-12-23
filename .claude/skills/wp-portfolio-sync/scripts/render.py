# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-10-02

"""
render.py - HTML rendering of portfolio sections from cihr.json.

Stage: imported by verify_titles.py, preview.py and push_wp.py. Every
renderer returns (recent_html, history_html) under the N-year rule driven
by RenderSettings (D10: no hardcoded ref_year/window), never writes to its
caller's data, and reads no network. render_entry is the only function
that touches the researcher's config/ folder, always through
wp_paths.contained_path (R24).
"""
import copy
import datetime
import dataclasses
import html
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

import dataset
import html_format
from wp_common import fmt_amount, fmt_ym, norm_ws, parse_year, split_recent_history, md_to_html
from wp_config import CONFIG_NAME, config_value, load_config
from wp_errors import WpRefusal, WpSyncError
from wp_paths import contained_path

PHASE1_RENDERERS = ("financement", "implications", "services", "distinctions")

# L2 (PR #50 review, R2): the single source of truth for which *_extra.yaml
# backs a renderer - verify_titles.py's approved_titles imports
# extra_file_for() rather than keeping its own copy of this map, so the
# gate cannot drift from what split_entry_items/render_entry actually load.
EXTRA_FILE_FOR_RENDERER = {
    "implications": "config/implications_extra.yaml",
    "services": "config/services_extra.yaml",
}


def validate_mapping(mapping):
    """
    --------------------------------------------------------------------------
    Purpose:
        Validate a parsed mapping.yaml document before it drives any push,
        preview or gate check. Lives here (R2) rather than in push_wp.py so
        verify_titles.py can call it too without a push_wp<->verify_titles
        circular import (push_wp.py imports verify_mapping from
        verify_titles.py); push_wp.py imports and re-exports this name
        unchanged, so push_wp.validate_mapping keeps working everywhere it
        already did (code-review finding, PR #50 round 3: verify_titles.py's
        own standalone CLI called verify_mapping() with no such guard and
        crashed uncaught on the exact missing-cv_path input push_wp.py and
        preview.py already refuse cleanly).

    Inputs:
        mapping (dict): the parsed mapping.yaml document.

    Outputs:
        none.

    Raises:
        WpRefusal: naming the entry index, for an empty entries list; a
        missing key required by the entry's mode; a non-int page_id; an
        unknown mode; renderer "phq" (D2); a renderer outside
        PHASE1_RENDERERS; a distinctions entry with no valid subkey; a
        duplicate (page_id, marker) pair across the whole mapping; a
        'replace' page shared with another entry; or a public_path not
        starting with "/".
    --------------------------------------------------------------------------
    """
    entries = mapping.get("entries")
    if not entries or not isinstance(entries, list):
        raise WpRefusal("mapping.yaml: 'entries' must be a non-empty list")
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise WpRefusal("entry %d: must be a mapping, got %s" % (index, type(entry).__name__))

    page_id_counts = {}
    for entry in entries:
        page_id_counts[entry.get("page_id")] = page_id_counts.get(entry.get("page_id"), 0) + 1

    seen_pairs = set()
    for index, entry in enumerate(entries):
        prefix = "entry %d" % index
        if not isinstance(entry.get("cv_path"), str) or not entry["cv_path"]:
            raise WpRefusal("%s: missing or invalid 'cv_path'" % prefix)
        page_id = entry.get("page_id")
        if not isinstance(page_id, int) or isinstance(page_id, bool):
            raise WpRefusal("%s: 'page_id' must be an int" % prefix)
        mode = entry.get("mode")
        if mode not in ("markers", "replace", "split"):
            raise WpRefusal("%s: unknown mode %r" % (prefix, mode))
        if mode != "split" and "source" in entry:
            # R35 round 2, S2-B: source is a split-entry control (spec D-U3).
            # A markers/replace entry carrying it would silently ignore it -
            # D-U1's "an unknown key is a refusal, not a silent drop",
            # generalised to entry keys the mode does not read.
            raise WpRefusal(
                "%s: 'source' applies to mode 'split' only, not %r" % (prefix, mode)
            )

        if mode == "markers":
            marker = entry.get("marker")
            if not isinstance(marker, str) or not marker:
                raise WpRefusal("%s: mode 'markers' requires 'marker'" % prefix)
            pair = (page_id, marker)
            if pair in seen_pairs:
                raise WpRefusal("%s: duplicate (page_id, marker) pair %r" % (prefix, pair))
            seen_pairs.add(pair)
        elif mode == "split":
            renderer = entry.get("renderer")
            source = entry.get("source", "cv")
            if source not in ("cv", "dataset"):
                raise WpRefusal(
                    "%s: unknown source %r (expected 'cv' or 'dataset')" % (prefix, source)
                )
            if renderer == "phq" and source != "dataset":
                raise WpRefusal(
                    "%s: renderer 'phq' is refused: supervision is published from ThesisTracker, "
                    "never from the CV XML (D2)" % prefix
                )
            if renderer == "phq":
                # dataset source unlocks phq (spec D-U5): the owner's own
                # records, publish per record (owner decision 1). render_phq
                # shows the supervisor's name, which cannot be invented.
                owner_name = entry.get("owner_name")
                if not isinstance(owner_name, str) or not owner_name.strip():
                    raise WpRefusal(
                        "%s: a phq dataset entry needs owner_name (the supervisor's name "
                        "shown in the Direction column)" % prefix
                    )
            if renderer not in PHASE1_RENDERERS and renderer != "phq":
                # phq reached here only with source: dataset (the D2 check
                # above refused every other spelling) - spec D-U5.
                raise WpRefusal("%s: unknown renderer %r (expected one of %s)" % (prefix, renderer, PHASE1_RENDERERS))
            if renderer == "distinctions" and entry.get("subkey") not in ("prix", "contributions_cles"):
                raise WpRefusal("%s: distinctions entry requires subkey 'prix' or 'contributions_cles'" % prefix)
            for key in ("recent_marker", "history_marker"):
                value = entry.get(key)
                if not isinstance(value, str) or not value:
                    raise WpRefusal("%s: mode 'split' requires %r" % (prefix, key))
                pair = (page_id, value)
                if pair in seen_pairs:
                    raise WpRefusal("%s: duplicate (page_id, marker) pair %r" % (prefix, pair))
                seen_pairs.add(pair)
        else:  # replace
            if page_id_counts.get(page_id, 0) > 1:
                raise WpRefusal("%s: page %s is used by a 'replace' entry and by another entry" % (prefix, page_id))

        public_path = entry.get("public_path")
        if public_path is not None and not str(public_path).startswith("/"):
            raise WpRefusal("%s: public_path must start with '/'" % prefix)


def extra_file_for(renderer, subkey):
    """
    --------------------------------------------------------------------------
    Purpose:
        Name the *_extra.yaml path a renderer reads, including the
        distinctions/prix special case (L2, PR #50 review).

    Inputs:
        renderer (str or None): one mapping.yaml entry's renderer.
        subkey (str or None): the entry's subkey ("prix" for distinctions).

    Outputs:
        path (str or None): the config-relative extras path, or None when
        this renderer has no extras file (financement, or distinctions
        with subkey "contributions_cles").
    --------------------------------------------------------------------------
    """
    if renderer == "distinctions" and subkey == "prix":
        return "config/distinctions_extra.yaml"
    return EXTRA_FILE_FOR_RENDERER.get(renderer)

_URL_RE = re.compile(r"https?://\S+")

# Which optional degree gives no printed title on its own; the caller's own
# titre_professionnel record field covers the rest (D3: no OIQ membership file).
_TITRE_DIPLOME = {
    "Doctorat": "Ph.D.",
    "Postdoctorat": "Ph.D.",
    "Maîtrise avec mémoire": "M. Ing.",
    "Maîtrise sans mémoire": "M. Ing.",
}

_PHQ_REQUIRED_KEYS = ("etudiant", "type_diplome", "statut", "debut", "fin", "role", "titre_projet")


@dataclass(frozen=True)
class RenderSettings:
    """The mapping.yaml values every renderer needs (D10: no defaults)."""

    ref_year: int
    window: int
    recent_label: str
    excluded_funding_statuses: tuple


def load_render_settings(mapping, source):
    """
    --------------------------------------------------------------------------
    Purpose:
        Read ref_year, recent_window, recent_label and
        excluded_funding_statuses out of a loaded mapping.yaml document.

    Inputs:
        mapping (dict): the parsed mapping.yaml.
        source (str): the file name reported in a refusal.

    Outputs:
        settings (RenderSettings): the validated values.

    Raises:
        WpRefusal: a key is missing, or has the wrong type/shape, naming the
        key and source.
    --------------------------------------------------------------------------
    """
    if "ref_year" not in mapping or not isinstance(mapping["ref_year"], int) or isinstance(mapping["ref_year"], bool):
        raise WpRefusal("mapping key 'ref_year' must be an int (from %s)" % source)
    if (
        "recent_window" not in mapping
        or not isinstance(mapping["recent_window"], int)
        or isinstance(mapping["recent_window"], bool)
        or mapping["recent_window"] < 1
    ):
        raise WpRefusal("mapping key 'recent_window' must be an int >= 1 (from %s)" % source)
    if "recent_label" not in mapping or not isinstance(mapping["recent_label"], str) or not mapping["recent_label"].strip():
        raise WpRefusal("mapping key 'recent_label' must be a non-empty string (from %s)" % source)
    if "excluded_funding_statuses" not in mapping or not isinstance(mapping["excluded_funding_statuses"], list) or not all(
        isinstance(x, str) for x in mapping["excluded_funding_statuses"]
    ):
        raise WpRefusal("mapping key 'excluded_funding_statuses' must be a list of strings (from %s)" % source)
    label = mapping["recent_label"]
    if "{" in label:
        # {window} is the supported placeholder (spec D-U4, plan 2): the
        # caption cannot go stale when recent_window changes. An unknown
        # one is refused naming it (R8), never dropped silently.
        try:
            label = label.format(window=mapping["recent_window"])
        except (KeyError, IndexError, ValueError):
            raise WpRefusal(
                "mapping key 'recent_label' has an unknown placeholder (only "
                "{window} is expanded): %r (from %s)" % (mapping["recent_label"], source)
            )
    return RenderSettings(
        ref_year=mapping["ref_year"],
        window=mapping["recent_window"],
        recent_label=label,
        excluded_funding_statuses=tuple(mapping["excluded_funding_statuses"]),
    )


def window_caption(settings):
    """
    --------------------------------------------------------------------------
    Purpose:
        Format the recent-window caption shown above a cumul paragraph.

    Inputs:
        settings (RenderSettings): the loaded settings.

    Outputs:
        caption (str): "<recent_label> (<first year>–<ref_year>)", with
        an en dash (U+2013), the window computed from settings.
    --------------------------------------------------------------------------
    """
    return "%s (%d–%d)" % (settings.recent_label, settings.ref_year - settings.window + 1, settings.ref_year)


def media_display_title(sujet):
    """
    --------------------------------------------------------------------------
    Purpose:
        Compute a media item's display title: the subject with every URL
        removed, so it can be shown and approved independently of its link.

    Inputs:
        sujet (str): the raw media subject field.

    Outputs:
        title (str): the subject, URL-free, whitespace-normalised, with
        trailing " ,;:" stripped.
    --------------------------------------------------------------------------
    """
    return norm_ws(_URL_RE.sub("", sujet or "")).rstrip(" ,;:")


def item_title(section, item, subkey=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Compute the display title of one record, used by exclusions
        filtering and by the anti-fabrication gate.

    Inputs:
        section (str): one of "financement", "implications",
        "services_communaute", "distinctions" (the data's own key names)
        or "phq" (dataset-sourced entries only, plan 2 - never a CV node).
        item (dict): the record.
        subkey (str or None): "prix" or "contributions_cles", distinctions only.

    Outputs:
        title (str): the normalised title, possibly "".

    Raises:
        WpSyncError: section is none of the four known names.
    --------------------------------------------------------------------------
    """
    if section == "financement":
        return norm_ws(item.get("titre"))
    if section == "implications":
        return norm_ws(item.get("nom")) or norm_ws(item.get("organisation"))
    if section == "services_communaute":
        kind = item.get("type")
        if kind == "media":
            return media_display_title(item.get("sujet"))
        if kind == "entreprise":
            return norm_ws(item.get("organisation"))
        if kind == "evenement":
            return norm_ws(item.get("nom"))
        return ""
    if section == "distinctions":
        if subkey == "contributions_cles":
            return norm_ws(item.get("titre"))
        return norm_ws(item.get("nom"))
    if section == "phq":
        # plan 2 (spec D-U5): render_phq bolds the student's name, so the
        # name is the title the gate must approve. Never a cihr.json
        # section (D2): phq reaches here only from the dataset adapter.
        return norm_ws(item.get("etudiant"))
    raise WpSyncError("item_title: unknown section %r" % section)


def _extract_links(text):
    urls = _URL_RE.findall(text or "")
    return list(dict.fromkeys(u.rstrip(".,;)") for u in urls))


def _linkify(text):
    stripped = _URL_RE.sub("", text or "")
    stripped = " ".join(stripped.split()).rstrip(" ,;:")
    out = html.escape(stripped)
    for url in _extract_links(text):
        out += ' <a href="%s">lien</a>' % html.escape(url)
    return out


def _clean(s):
    return " ".join((s or "").split())


def _h(heading, body):
    return "<h4>%s</h4>\n%s" % (html.escape(heading), body) if body else ""


def _norm_title(t):
    return " ".join((t or "").split())


def _montant_total(g):
    # M5 (PR #50 review): sum EVERY source's montant_total, not just the
    # first one - a multi-funder grant's cumul must not understate it.
    total = 0.0
    for src in g.get("sources") or []:
        try:
            total += float(str(src.get("montant_total", "") or "0").replace(" ", "").replace(",", "."))
        except (ValueError, TypeError):
            pass
    return total


def _source_text(src):
    org = html.escape(_clean(src.get("organisme", "")))
    prog = html.escape(_clean(src.get("programme", "")))
    return " — ".join(p for p in (org, prog) if p)


def _source_amount(src):
    montant = fmt_amount(src.get("montant_total", ""))
    portion = src.get("portion_recue", "")
    try:
        show_portion = float(str(portion).replace(" ", "")) > 1
    except (ValueError, TypeError):
        show_portion = False
    if show_portion and portion != src.get("montant_total"):
        montant += " (portion : %s)" % fmt_amount(portion)
    return montant


def _fmt_grant(g, contributions):
    # M5/Q3 (PR #50 review, owner decision 2026-10-16): a multi-funder
    # grant sums every source's amount and names every organisme, instead
    # of reading only sources[0] - the single-source case renders exactly
    # as before.
    sources = g.get("sources") or [{}]
    primary = sources[0]
    titre = _clean(g["titre"])
    debut = fmt_ym(g["debut"])
    fin = fmt_ym(g["fin"]) if g["fin"] else "en cours"
    if len(sources) > 1:
        per_source = ", ".join(
            "%s : %s" % ((_source_text(s) or "?"), _source_amount(s)) for s in sources
        )
        montant = "%s (%s)" % (fmt_amount(_montant_total(g)), per_source)
    else:
        montant = _source_amount(primary)
    competitif = "Compétitif" if primary.get("competitif") == "Oui" else "Non compétitif"
    statut = g["statut"]
    statut_txt = " · Statut : %s" % html.escape(statut) if statut else ""
    qui = "; ".join(t for t in (_source_text(s) for s in sources) if t)
    lignes = [
        "<strong>%s</strong>" % html.escape(titre),
        "%s(%s – %s, %s)" % ((qui + " ") if qui else "", debut, fin, montant),
        "%s · Rôle : %s%s" % (competitif, html.escape(g["role"]), statut_txt),
    ]
    if g["cochercheurs"]:
        names = ", ".join(
            html.escape(c["nom"]) + (" (%s)" % html.escape(c["role"]) if c["role"] else "")
            for c in g["cochercheurs"]
        )
        lignes.append("Autres chercheurs : %s" % names)
    txt = (contributions.get(_norm_title(g["titre"])) or "").strip()
    if txt:
        lignes.append("<em>Contribution :</em> %s" % html.escape(txt))
    return "<p>" + "<br>\n".join(l for l in lignes if l.strip(" —")) + "</p>"


def _cumul_financement(items, recent, settings):
    total = sum(_montant_total(g) for g in items)
    total6 = sum(_montant_total(g) for g in recent)
    return (
        "<p><strong>Cumul :</strong> %d subventions au total — montant total : %s."
        "<br><strong>%s :</strong> %d subventions — montant total : %s.</p>"
        % (len(items), fmt_amount(total), window_caption(settings), len(recent), fmt_amount(total6))
    )


def render_financement(items, settings, contributions=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Render the funding section: a cumul paragraph followed by one
        paragraph per grant, split between recent and history by settings.

    Inputs:
        items (list[dict]): financement records (not mutated).
        settings (RenderSettings): drives the window and its caption (D10).
        contributions (dict or None): title -> editorial text, opt-in only.

    Outputs:
        (recent_html, history_html) (tuple[str, str]).
    --------------------------------------------------------------------------
    """
    contributions = contributions or {}
    ordered = sorted(items, key=lambda g: parse_year(g["debut"]) or 0, reverse=True)
    recent, history = split_recent_history(ordered, "fin", settings.ref_year, settings.window)
    cumul = _cumul_financement(ordered, recent, settings)
    recent_html = cumul + "\n" + "\n".join(_fmt_grant(g, contributions) for g in recent)
    history_html = "\n".join(_fmt_grant(g, contributions) for g in history)
    return recent_html, history_html


# ------------------------------------------------- Dataset adapter (plan 2)


_OPTIONAL_ITEM_DEFAULTS = {
    # Keys the cihr.json fixtures always carry but the dataset schema makes
    # optional: the renderer reads them, so the adapter supplies the
    # documented empty shape ("" / [] - never invents content).
    "implications": {"description": ""},
    "services": {"debut": "", "fin": "", "description": ""},
    "distinctions": {"debut": "", "fin": "", "montant": "", "description": "", "titre": ""},
    "financement": {"cochercheurs": []},
    "phq": {"titre_professionnel": "", "codirecteur": ""},
}


_DATASET_TITLE_SECTIONS = {
    # renderer name -> the item_title section vocabulary (dataset entries
    # carry only the renderer; entry["cv_path"] is a legacy label there).
    "financement": "financement",
    "implications": "implications",
    "services": "services_communaute",
    "distinctions": "distinctions",
    "phq": "phq",
}


def dataset_title_section(renderer):
    """The item_title section a dataset-sourced entry's items belong to,
    keyed on the entry's RENDERER (plan 2): in dataset mode cv_path is a
    display label (ids, markers, reports), not a section name."""
    section = _DATASET_TITLE_SECTIONS.get(renderer)
    if section is None:
        raise WpRefusal("dataset_title_section: unknown renderer %r" % renderer)
    return section


def dataset_items(datasets, renderer, schema=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Adapt the loaded dataset's PUBLIC PROJECTIONS to the exact item
        shape the existing renderers consume (plan 2, spec D-U3): the
        renderers stay unchanged; the adapter keeps the projected fields
        and guards the renderer-required ones. A publish:false record and
        a private-marked field are ALREADY gone (plan 1's
        public_projection) - the renderer never sees withheld data, the
        structural direction of spec D-U2, not a late filter.
    Inputs:
        datasets (dict[str, list[dict]]): from dataset.load_dataset.
        renderer (str): one of the five type names.
        schema (dict or None): from dataset.load_schema; loaded when omitted.
    Outputs:
        items (list[dict]): renderer-shaped records in file order,
        including the dataset-only "subkey" field for distinctions (the
        renderers ignore extra keys; the caller splits on it).
    Raises:
        WpRefusal: unknown type, or a projected item missing a key its
            renderer reads - withheld or hand-edited away, both refused
            naming the record id and the key, never a value (F9c
            discipline).
    --------------------------------------------------------------------------
    """
    schema = schema or dataset.load_schema()
    if renderer not in schema["types"]:
        raise WpRefusal("dataset_items: unknown type %r" % renderer)
    table = schema["types"][renderer]
    defaults = _OPTIONAL_ITEM_DEFAULTS.get(renderer, {})
    fixed = list(table.get("renderer_keys") or [])
    by_disc = table.get("renderer_keys_by_type") or table.get("renderer_keys_by_subkey") or {}
    disc_field = table.get("status_field")
    items = []
    for record in datasets.get(renderer, []):
        projected = dataset.public_projection(record, renderer, schema)
        if projected is None:
            continue  # publish:false: structurally absent (D-U2)
        item = dict(projected)
        for key, default in defaults.items():
            item.setdefault(key, default)
        keys = list(fixed)
        if by_disc:
            for k in by_disc.get(item.get(disc_field)) or []:
                if k not in keys:
                    keys.append(k)
        for key in keys:
            if key not in item:
                raise WpRefusal(
                    "dataset %s record %r: renderer key %r absent (withheld or hand-edited away)"
                    % (renderer, record.get("id"), key)
                )
        # Deep copy (R35 round 1, S2): the cv path deep-copies its items and
        # the suite pins renderer non-mutation for it; a projected item can
        # share containers with the loaded record, and one loaded dataset
        # feeds every render of a run - render_phq's _numero/_titre precedent
        # shows what an in-place-annotating renderer would corrupt.
        items.append(copy.deepcopy(item))
    return items


def dataset_items_for_entry(entry, data, renderer):
    """
    --------------------------------------------------------------------------
    Purpose:
        One mapping entry's slice of the loaded dataset: the renderer's
        items (dataset_items) narrowed to the entry's own distinctions
        subkey, since one file carries both (shared seam of render_entry
        and verify_titles.approved_titles, plan 2, spec D-U3: what renders
        and what the gate approves must come from the same items).
    Inputs:
        entry (dict): the mapping entry (renderer, optional subkey).
        data (dict): the cv document; its "_datasets" key carries the
            loaded dataset (set by preview/push callers).
        renderer (str): the entry's renderer (= dataset type name).
    Outputs:
        items (list[dict]): projected, adapter-shaped records, in file
            order.
    Raises:
        WpRefusal: no datasets loaded (the caller's seam, never a silent
            empty), or dataset_items' own refusals.
    --------------------------------------------------------------------------
    """
    datasets = data.get("_datasets")
    if datasets is None:
        raise WpRefusal(
            "entry renderer %r declares source: dataset but no datasets are loaded" % renderer
        )
    items = dataset_items(datasets, renderer)
    if renderer == "distinctions":
        items = [i for i in items if i.get("subkey") == entry.get("subkey")]
    return items


def dataset_age_rolls(datasets, settings, entry, new_ref_year, schema=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        List the published records of one dataset-sourced split entry that
        CROSS the recent/history boundary when the reference year moves
        from settings.ref_year to new_ref_year (spec D-U4, plan 2): the
        after-the-fact report names them SEPARATELY from the record the
        owner just touched, so a push that silently drops someone from the
        recent block is visible in the report.
    Inputs:
        datasets (dict): from dataset.load_dataset.
        settings (RenderSettings): the mapping's CURRENT ref_year and window.
        entry (dict): the mapping entry (renderer, subkey).
        new_ref_year (int): the derived year (--today).
        schema (dict or None): passed to dataset_items.
    Outputs:
        rolls (list[dict]): {"id", "from", "to"} per crossing record, in
        file order; ids only, never field values (F9c discipline).
    --------------------------------------------------------------------------
    """
    renderer = entry.get("renderer")
    spec = (schema or dataset.load_schema())["types"][renderer]
    by_type = spec.get("roll_date_field_by_type") or {}
    date_field = spec.get("roll_date_field")
    rolls = []
    for record in datasets.get(renderer, []):
        projected = dataset.public_projection(record, renderer, schema)
        if projected is None:
            continue  # withheld: not on the page, rolls are about the page
        if renderer == "distinctions" and record.get("subkey") != entry.get("subkey"):
            continue
        # read the date from the PROJECTION, not the raw record (R35 S1-A):
        # a withheld roll date is exactly as invisible to the renderer as a
        # missing one, and the roll listing must say what the renderer does.
        field = by_type.get(projected.get(spec.get("status_field"))) or date_field
        year = parse_year((projected or {}).get(field) or "") if field else None
        if year is None:
            continue  # ongoing: recent at every reference year
        first_old = settings.ref_year - settings.window + 1
        first_new = new_ref_year - settings.window + 1
        old_recent = year >= first_old
        new_recent = year >= first_new
        if old_recent != new_recent:
            rolls.append({
                "id": record.get("id"),
                "from": "recent" if old_recent else "history",
                "to": "recent" if new_recent else "history",
            })
    return rolls

def dataset_entry_settings(settings, entry, roll_year):
    """
    --------------------------------------------------------------------------
    Purpose:
        The settings one mapping entry renders with (plan 2, spec D-U4): a
        split entry with source: dataset takes the roll window of the
        derived year; everything else (every cv-sourced entry, both modes)
        keeps the mapping's settings untouched. One seam so preview.py and
        push_wp.py can never disagree on which entry shifts (R35 S1-B).
    Inputs:
        settings (RenderSettings): the mapping's loaded settings.
        entry (dict): the mapping entry.
        roll_year (int or None): the year derived from --today; None means
            no derivation was requested (the migration path).
    Outputs:
        settings (RenderSettings): a replaced copy for a dataset entry, or
            the same object.
    Raises:
        none.
    --------------------------------------------------------------------------
    """
    if (roll_year is not None and entry.get("mode") == "split"
            and entry.get("source") == "dataset"):
        return dataclasses.replace(settings, ref_year=roll_year)
    return settings


_TODAY_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def derive_roll_year(today, flag_name):
    """
    --------------------------------------------------------------------------
    Purpose:
        Validate an injected current date and return its year - ONE rule
        shared by preview.py and push_wp.py (R35 round 1 finding S1-B:
        the two must derive the dataset roll year identically, or a dry
        run plans a different block split than the preview showed).
    Inputs:
        today (str): YYYY-MM-DD.
        flag_name (str): the CLI flag to name in the refusal ("--today").
    Outputs:
        year (int): the date's year.
    Raises:
        WpRefusal: a malformed date, naming the flag (R8, never a silent
            fall back to the system clock here - the caller decides).
    --------------------------------------------------------------------------
    """
    if not _TODAY_RE.fullmatch(today or "") or _invalid_real_date(today):
        raise WpRefusal("%s must be a real date YYYY-MM-DD (an injected current date, R19)" % flag_name)
    return int(today[:4])


def _invalid_real_date(today):
    """True when a shape-correct YYYY-MM-DD names no calendar day.

    R35 round 3: the shape check alone let "2026-13-99" through; the year
    is all derive_roll_year uses, so no wrong NUMBER resulted, but a
    nonsense date must still refuse (R8), once, in the shared rule - the
    two CLIs cannot drift on it again (S1-B's whole point).
    """
    year, month, day = (int(part) for part in today[:10].split("-"))
    try:
        datetime.date(year, month, day)
    except ValueError:
        return True
    return False

# --------------------------------------------------------------------- PHQ


def _direction(record, owner_name):
    role = record.get("role", "")
    if role == "Codirecteur de recherche":
        base = "%s (codirecteur)" % owner_name
    elif role == "Conseiller universitaire":
        base = "%s (conseiller)" % owner_name
    else:
        base = owner_name
    if record.get("codirecteur"):
        base += " (codirection : %s)" % record["codirecteur"]
    return base


def _phq_table(rows, owner_name):
    if not rows:
        return ""
    trs = []
    for s in rows:
        fin = fmt_ym(s["fin"]) if s["fin"] else "en cours"
        periode = "%s – %s" % (fmt_ym(s["debut"]), fin)
        num = s.get("_numero", "–")
        nom = "<strong>%s</strong>" % html.escape(s["etudiant"])
        if s.get("_titre"):
            nom += ", %s" % s["_titre"]
        trs.append(
            "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
            % (num, nom, html.escape(_clean(s["titre_projet"])), html.escape(_direction(s, owner_name)), html.escape(periode))
        )
    return (
        "<table><thead><tr><th>N<sup>o</sup></th><th>Étudiant</th><th>Titre du projet</th>"
        "<th>Direction</th><th>Période</th></tr></thead><tbody>" + "".join(trs) + "</tbody></table>"
    )


def _debut_key(s):
    match = re.match(r"\s*(\d{4})[/-](\d{1,2})", s.get("debut") or "")
    if match:
        return (int(match.group(1)), int(match.group(2)))
    return (9999, 99)


def _phq_cat(t):
    if t == "Doctorat":
        return "doctorat"
    if t in ("Maîtrise avec mémoire", "Maîtrise sans mémoire"):
        return "maitrise"
    if t in ("Baccalauréat", "Baccalauréat spécialisé", "Équivalent du baccalauréat"):
        return "premier_cycle"
    if t == "Postdoctorat":
        return "postdoc"
    return "autre"


def _phq_alumni(termines, owner_name):
    ordered = sorted(termines, key=lambda s: s.get("_numero", 0))
    sup = [s for s in ordered if _phq_cat(s["type_diplome"]) in ("doctorat", "maitrise")]
    prem = [s for s in ordered if _phq_cat(s["type_diplome"]) == "premier_cycle"]
    autres = [s for s in ordered if _phq_cat(s["type_diplome"]) not in ("doctorat", "maitrise", "premier_cycle")]
    out = _h("Alumni (cycles supérieurs)", _phq_table(sup, owner_name))
    out += _h("Alumni (1er cycle)", _phq_table(prem, owner_name))
    if autres:
        out += _h("Alumni (autres)", _phq_table(autres, owner_name))
    return out


def render_phq(students, settings, owner_name):
    """
    --------------------------------------------------------------------------
    Purpose:
        Render the PHQ supervision tables (Phase 2, D3). A pure function:
        records in, HTML out, wired to nothing in Phase 1.

    Inputs:
        students (list[dict]): required keys etudiant, type_diplome,
        statut, debut, fin, role, titre_projet; optional titre_professionnel
        (used only when the degree gives no title) and codirecteur.
        settings (RenderSettings): drives the six-year window and caption.
        owner_name (str): the supervisor's name, shown in the Direction column.

    Outputs:
        (recent_html, history_html, notes) (tuple[str, str, list[str]]).

    Raises:
        WpSyncError: a record is missing a required key, naming the key
        and the record's index.
    --------------------------------------------------------------------------
    """
    working = copy.deepcopy(students)
    for index, record in enumerate(working):
        for key in _PHQ_REQUIRED_KEYS:
            if key not in record:
                raise WpSyncError("render_phq: record %d is missing required key %r" % (index, key))

    working = [s for s in working if (s.get("etudiant") or "").strip()]
    for i, s in enumerate(sorted(working, key=lambda x: (_debut_key(x), x.get("etudiant", ""))), 1):
        s["_numero"] = i
        titre = _TITRE_DIPLOME.get((s.get("type_diplome") or "").strip(), "")
        s["_titre"] = titre or s.get("titre_professionnel", "")

    en_cours = [s for s in working if s["statut"] == "En cours"]
    termines = [s for s in working if s["statut"] in ("Terminé", "Tout sauf diplôme")]
    ignores = [s for s in working if s["statut"] not in ("En cours", "Terminé", "Tout sauf diplôme")]
    ter_recents, ter_anciens = split_recent_history(termines, "fin", settings.ref_year, settings.window)

    cats = {}
    for s in en_cours:
        cats.setdefault(_phq_cat(s["type_diplome"]), []).append(s)
    for v in cats.values():
        v.sort(key=lambda s: parse_year(s["debut"]) or 0, reverse=True)

    labels = {
        "doctorat": "Candidats au doctorat",
        "maitrise": "Candidats à la maîtrise",
        "premier_cycle": "Assistants de recherche (1er cycle)",
        "postdoc": "Postdoctorants",
        "autre": "Autres",
    }
    order = ["doctorat", "maitrise", "premier_cycle", "postdoc", "autre"]
    blocks = [_h(labels[c], _phq_table(cats[c], owner_name)) for c in order if cats.get(c)]
    blocks.append(_h("Diplômés récents", _phq_alumni(ter_recents, owner_name)))

    def _counts(group):
        n_doc = sum(1 for s in group if s["type_diplome"] == "Doctorat")
        n_mai = sum(1 for s in group if "Maîtrise" in s["type_diplome"])
        n_bac = sum(1 for s in group if "baccalauréat" in s["type_diplome"].lower())
        n_post = sum(1 for s in group if s["type_diplome"] == "Postdoctorat")
        n_aut = len(group) - n_doc - n_mai - n_bac - n_post
        return n_doc, n_mai, n_bac, n_post, n_aut

    n_doc, n_mai, n_bac, n_post, n_aut = _counts(working)
    cumul = (
        "<p><strong>Cumul :</strong> %d supervisions au total — %d doctorats, %d maîtrises, "
        "%d au premier cycle, %d postdoctorats" % (len(working), n_doc, n_mai, n_bac, n_post)
        + (", %d associés de recherche" % n_aut if n_aut else "")
    )

    six = [
        s
        for s in working
        if s["statut"] == "En cours"
        or (
            s["statut"] in ("Terminé", "Tout sauf diplôme")
            and (parse_year(s.get("fin") or "") or 9999) >= settings.ref_year - settings.window + 1
        )
    ]
    s_doc, s_mai, s_bac, s_post, s_aut = _counts(six)
    cumul += "<br><strong>%s :</strong> %d supervisions — %d doctorats, %d maîtrises, %d au premier cycle, %d postdoctorats" % (
        window_caption(settings),
        len(six),
        s_doc,
        s_mai,
        s_bac,
        s_post,
    )
    if s_aut == 1:
        cumul += ", 1 associé de recherche"
    elif s_aut > 1:
        cumul += ", %d associés de recherche" % s_aut

    e_doc, e_mai, e_bac, e_post, e_aut = _counts(en_cours)
    parts = []
    if e_doc:
        parts.append("%d doctorant%s" % (e_doc, "s" if e_doc > 1 else ""))
    if e_mai:
        parts.append("%d à la maîtrise" % e_mai)
    if e_bac:
        parts.append("%d au premier cycle" % e_bac)
    if e_post:
        parts.append("%d postdoctorant%s" % (e_post, "s" if e_post > 1 else ""))
    if e_aut:
        parts.append("%d associé(s) de recherche" % e_aut)
    cumul += "<br><strong>Actuellement en supervision :</strong> %d%s.</p>" % (
        len(en_cours),
        (" (%s)" % ", ".join(parts)) if parts else "",
    )
    recent_html = cumul + "\n" + "\n".join(b for b in blocks if b)

    hist = _phq_alumni(ter_anciens, owner_name)
    notes = []
    if ignores:
        notes.append(
            "dossiers exclus des tableaux (statut « Interrompu ») : "
            + ", ".join(s["etudiant"] for s in ignores)
        )
    return recent_html, hist, notes


# ------------------------------------------------------------- Implications


def _fmt_impl(i):
    nom = html.escape(_clean(i["nom"]) or _clean(i["organisation"]))
    role = html.escape(i["role"])
    org = _clean(i["organisation"])
    org = re.sub(r"^(Canada,\s*)?(Québec,\s*)?(Milieu universitaire,\s*)?", "", org).strip()
    org = html.escape(org)
    debut = fmt_ym(i["debut"])
    fin = fmt_ym(i["fin"]) if i["fin"] else "en cours"
    if debut and debut == fin:
        dates = " (%s)" % debut
    elif debut:
        dates = " (%s – %s)" % (debut, fin)
    else:
        dates = " (%s)" % fin
    head = "<strong>%s</strong> — %s" % (nom, role)
    if org and org not in nom:
        head += ", %s" % org
    head += dates
    desc = _clean(i["description"])
    if desc:
        head += "<br>%s" % html.escape(desc)
    return "<li>%s</li>" % head


def render_implications(items, settings):
    """
    --------------------------------------------------------------------------
    Purpose:
        Render memberships (committees and organisations), split by the
        N-year window.

    Inputs:
        items (list[dict]): implications records (not mutated).
        settings (RenderSettings): drives the window.

    Outputs:
        (recent_html, history_html) (tuple[str, str]).
    --------------------------------------------------------------------------
    """
    recent, history = split_recent_history(items, "fin", settings.ref_year, settings.window)

    def _sec(lst):
        comites = [i for i in lst if i["categorie"] == "comite"]
        orgs = [i for i in lst if i["categorie"] == "organisme"]
        out = _h("Comités", "<ul>" + "".join(_fmt_impl(i) for i in comites) + "</ul>" if comites else "")
        out += _h("Organismes", "<ul>" + "".join(_fmt_impl(i) for i in orgs) + "</ul>" if orgs else "")
        return out

    return _sec(recent), _sec(history)


# ------------------------------------------------------- Services communauté


def _fmt_media(m):
    title = media_display_title(m["sujet"])
    links = "".join(' <a href="%s">lien</a>' % html.escape(u) for u in _extract_links(m["sujet"]))
    dif = _linkify(m["diffuseur"])
    chaine = html.escape(_clean(m["chaine"]))
    date = fmt_ym(m["date"])
    txt = "<strong>%s</strong>%s — %s" % (html.escape(title), links, dif)
    if chaine:
        txt += ", %s" % chaine
    if date:
        txt += " (%s)" % date
    return "<li>%s</li>" % txt


def render_services(items, settings):
    """
    --------------------------------------------------------------------------
    Purpose:
        Render community services (media, start-up outreach, events), media
        sorted by broadcast date and the rest by the N-year window. The
        media link sits after </strong>, never inside it (D12).

    Inputs:
        items (list[dict]): services_communaute records (not mutated).
        settings (RenderSettings): drives the window.

    Outputs:
        (recent_html, history_html) (tuple[str, str]).
    --------------------------------------------------------------------------
    """
    medias = [x for x in items if x["type"] == "media"]
    autres = [x for x in items if x["type"] != "media"]
    med_recent, med_hist = split_recent_history(medias, "date", settings.ref_year, settings.window)
    aut_recent, aut_hist = split_recent_history(autres, "fin", settings.ref_year, settings.window)
    med_recent = sorted(med_recent, key=lambda x: parse_year(x.get("date") or "") or 0, reverse=True)
    med_hist = sorted(med_hist, key=lambda x: parse_year(x.get("date") or "") or 0, reverse=True)

    def _sec(meds, others):
        out = ""
        if meds:
            out += _h("Médias", "<ul>" + "".join(_fmt_media(m) for m in meds) + "</ul>")
        ents = [x for x in others if x["type"] == "entreprise"]
        evts = [x for x in others if x["type"] == "evenement"]
        if ents:
            out += _h(
                "Entreprise en démarrage",
                "".join(
                    "<p><strong>%s</strong> — %s (%s – %s)<br>%s<br><em>Retombées :</em> %s</p>"
                    % (
                        html.escape(_clean(e["organisation"])),
                        html.escape(e["role"]),
                        fmt_ym(e["debut"]),
                        fmt_ym(e["fin"]),
                        html.escape(_clean(e["resultat"])),
                        html.escape(_clean(e["retombees"])),
                    )
                    for e in ents
                ),
            )
        if evts:
            out += _h(
                "Évènements",
                "<ul>"
                + "".join(
                    "<li><strong>%s</strong> — %s (%s – %s)</li>"
                    % (html.escape(_clean(v["nom"])), html.escape(v["role"]), fmt_ym(v["debut"]), fmt_ym(v["fin"]))
                    for v in evts
                )
                + "</ul>",
            )
        return out

    return _sec(med_recent, aut_recent), _sec(med_hist, aut_hist)


# ---------------------------------------------------------------- Distinctions


def _fmt_prix(p):
    nom = _clean(p["nom"])
    org = _clean(p["organisation"])
    debut = fmt_ym(p["debut"])
    fin = fmt_ym(p["fin"]) if p["fin"] else ""
    dates = " (%s)" % " – ".join(x for x in (debut, fin) if x) if (debut or fin) else ""
    montant = fmt_amount(p["montant"]) if p["montant"] not in ("", "0") else ""
    head = "<strong>%s</strong>" % html.escape(nom)
    if org:
        head += " — %s" % html.escape(org)
    head += dates
    if montant:
        head += ", %s" % montant
    desc = _clean(p["description"])
    if desc:
        head += "<br>%s" % html.escape(desc)
    return "<li>%s</li>" % head


def render_distinctions(section_data, subkey, settings):
    """
    --------------------------------------------------------------------------
    Purpose:
        Render awards (subkey "prix", dated, split by the N-year window) or
        key contributions (subkey "contributions_cles", undated, one block).

    Inputs:
        section_data (dict): {"prix": [...], "contributions_cles": [...]}.
        subkey (str): "prix" or "contributions_cles".
        settings (RenderSettings): drives the window (prix only).

    Outputs:
        (recent_html, history_html) (tuple[str, str]).
    --------------------------------------------------------------------------
    """
    items = section_data.get(subkey, []) if isinstance(section_data, dict) else []
    if subkey == "prix":
        recent, history = split_recent_history(items, "fin", settings.ref_year, settings.window)
        recent = sorted(recent, key=lambda p: parse_year(p["fin"]) or 0, reverse=True)
        history = sorted(history, key=lambda p: parse_year(p["fin"]) or 0, reverse=True)
        recent_html = _h("Distinctions", "<ul>" + "".join(_fmt_prix(p) for p in recent) + "</ul>") if recent else ""
        history_html = _h("Distinctions", "<ul>" + "".join(_fmt_prix(p) for p in history) + "</ul>") if history else ""
        return recent_html, history_html
    blocks = []
    for c in items:
        titre = _clean(c["titre"])
        desc = _clean(c["description"])
        t = "<strong>%s</strong><br>" % html.escape(titre) if titre else ""
        blocks.append("<p>%s%s</p>" % (t, html.escape(desc)))
    return (_h("Contributions marquantes", "\n".join(blocks)) if blocks else "", "")


def _load_yaml_list_or_dict(data_dir, relative):
    try:
        resolved = contained_path(data_dir, relative)
    except WpRefusal:
        raise
    if not resolved.is_file():
        return None
    with open(resolved, "r", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


_IMPLICATIONS_REQUIRED_KEYS = ("categorie", "nom", "role", "organisation", "debut", "fin")
_DISTINCTIONS_PRIX_REQUIRED_KEYS = ("nom", "organisation", "debut", "fin", "montant", "description")
_SERVICES_REQUIRED_KEYS_BY_TYPE = {
    "media": ("sujet", "diffuseur", "chaine", "date"),
    "entreprise": ("role", "organisation", "resultat", "retombees", "debut", "fin"),
    "evenement": ("role", "nom", "debut", "fin"),
}


def _validate_extra_items(items, extra_file, renderer, subkey):
    """
    --------------------------------------------------------------------------
    Purpose:
        Refuse a malformed *_extra.yaml before it is merged into a
        renderer's items, naming the file, the record and the missing or
        wrong-typed key (M3, PR #50 review): without this, a missing
        "description"/"role"/"resultat" key, or a mapping given where a
        list was expected, raised a bare KeyError/AttributeError deep
        inside the renderer, in the gate, preview and push alike.

    Inputs:
        items: the value _load_yaml_list_or_dict returned for extra_file.
        extra_file (str): the config-relative path, for the message.
        renderer (str): "implications", "services", or "distinctions".
        subkey (str or None): "prix" for a distinctions extras file.

    Outputs:
        none.

    Raises:
        WpRefusal: items is not a list; a record is not a mapping; a
        services record's "type" is absent or not one of media/entreprise/
        evenement; or a record is missing one of its renderer's required
        keys.
    --------------------------------------------------------------------------
    """
    if not isinstance(items, list):
        raise WpRefusal("%s must be a list of records, got %s" % (extra_file, type(items).__name__))
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise WpRefusal("%s: record %d must be a mapping, got %s" % (extra_file, index, type(item).__name__))
        if renderer == "services":
            kind = item.get("type")
            required = _SERVICES_REQUIRED_KEYS_BY_TYPE.get(kind)
            if required is None:
                raise WpRefusal(
                    "%s: record %d has unknown or missing 'type' %r (expected one of %s)"
                    % (extra_file, index, kind, sorted(_SERVICES_REQUIRED_KEYS_BY_TYPE))
                )
        elif renderer == "distinctions" and subkey == "prix":
            required = _DISTINCTIONS_PRIX_REQUIRED_KEYS
        elif renderer == "implications":
            required = _IMPLICATIONS_REQUIRED_KEYS
        else:
            required = ()
        missing = [key for key in required if key not in item]
        if missing:
            raise WpRefusal("%s: record %d missing required key(s) %s" % (extra_file, index, missing))


def split_entry_items(entry, data, data_dir, settings):
    """
    --------------------------------------------------------------------------
    Purpose:
        Build the exact record list a split-mode entry will render: its
        cv_path's own records plus any *_extra.yaml additions, minus
        config/exclusions.yaml and (financement only) excluded_funding_statuses.
        Shared by render_entry and push_wp.section_size (M1, PR #50 review)
        so "is this section empty" is judged on the SAME filtered list that
        gets rendered, rather than on raw, unfiltered cihr.json records.

    Inputs:
        entry (dict): one mapping.yaml entry (cv_path, renderer, subkey).
        data (dict): the parsed cihr.json document; entry["cv_path"] must
        already be a known key (callers check this first).
        data_dir (Path): the resolved researcher data folder.
        settings (RenderSettings): carries excluded_funding_statuses.

    Outputs:
        (items, notes) (tuple[list, list[str]]): the filtered records and
        the human-readable notes describing what was added or removed.

    Raises:
        WpRefusal: the entry's *_extra.yaml fails `_validate_extra_items`
        (M3: not a list, a non-mapping record, or a record missing a key
        its renderer needs).
    --------------------------------------------------------------------------
    """
    cv_path = entry["cv_path"]
    renderer = entry.get("renderer")
    subkey = entry.get("subkey")
    notes = []
    if entry.get("source") == "dataset":
        # plan 2 (spec D-U3): the dataset IS the source; *_extra.yaml files
        # stay a migration-mode crutch and are not layered on top (a record
        # belongs to exactly one source, or the same item could appear
        # twice). config/exclusions.yaml and the funding-status filter DO
        # still apply: they are owner controls over the VIEW, shared with
        # the cv path so "what renders" stays one code path (R2).
        items = dataset_items_for_entry(entry, data, renderer)
    elif cv_path == "distinctions":
        items = copy.deepcopy(data[cv_path].get(subkey, []))
    else:
        items = copy.deepcopy(data[cv_path])

    extra_file = None if entry.get("source") == "dataset" else extra_file_for(renderer, subkey)
    if extra_file:
        extra_items = _load_yaml_list_or_dict(data_dir, extra_file) or []
        if extra_items:
            _validate_extra_items(extra_items, extra_file, renderer, subkey)
            items = list(items) + list(extra_items)
            notes.append("%d dossier(s) ajouté(s) (%s)" % (len(extra_items), extra_file))

    title_section = (dataset_title_section(renderer)
                     if entry.get("source") == "dataset" else cv_path)
    exclusions_doc = _load_yaml_list_or_dict(data_dir, "config/exclusions.yaml") or {}
    excluded_titles = {norm_ws(t) for t in (exclusions_doc.get(cv_path) or [])}
    if excluded_titles:
        before = len(items)
        items = [i for i in items if item_title(title_section, i, subkey) not in excluded_titles]
        if len(items) < before:
            notes.append("%d dossier(s) exclu(s) (config/exclusions.yaml)" % (before - len(items)))

    if renderer == "financement":
        before = len(items)
        items = [i for i in items if norm_ws(i.get("statut")) not in settings.excluded_funding_statuses]
        if len(items) < before:
            notes.append("%d dossier(s) exclu(s) par statut (excluded_funding_statuses)" % (before - len(items)))

    return items, notes


def _format_exit(recent, history, notes, format_profile):
    """
    --------------------------------------------------------------------------
    Purpose:
        The D-U8.2 format seam itself: apply html_format to a rendered
        block pair at render_entry's exit (the single exit point, both
        modes, every renderer returning through here). One helper so the
        phq early-return cannot bypass the seam.

    Inputs:
        recent (str), history (str): the condensed blocks (the renderers
        are unchanged, D-U8.2: they keep building strings as today).
        notes (list[str]): passed through untouched.
        format_profile (str or None): None -> the configured profile
        (wp-sync-config.json html.default_profile, R0/R4 - no literal in
        the code); any string -> that profile ("raw" = identity,
        preview.py's condensed baseline re-render and nothing else).

    Outputs:
        (recent, history, notes) with both blocks formatted.

    Raises:
        html_format.HtmlFormatError: unknown profile, malformed or
        unreformattable block - named, never swallowed (R8). A refusal
        here is a renderer producing markup the formatter cannot prove
        DOM-equivalent: a bug to fix in the renderer, never silent markup.
    --------------------------------------------------------------------------
    """
    if format_profile is None:
        format_profile = html_format.default_profile()
    return (html_format.format_html(recent, format_profile),
            html_format.format_html(history, format_profile),
            notes)


def render_entry(entry, data, data_dir, settings, format_profile=None):
    """
    --------------------------------------------------------------------------
    Purpose:
        Dispatch one mapping.yaml entry to its renderer, applying extras,
        exclusions, the funding-status filter and the editorial opt-in
        first. The only function here that reads config/ (always through
        contained_path, R24).

    Inputs:
        entry (dict): one mapping.yaml entry (cv_path, renderer, and the
        split-mode keys of spec section 5).
        data (dict): the parsed cihr.json document.
        data_dir (Path): the resolved researcher data folder.
        settings (RenderSettings): passed through to the chosen renderer.
        format_profile (str or None): D-U8.2 seam. None (every production
        caller) formats the block pair through html_format at THIS exit,
        the single place the readable-HTML rule is applied (both modes,
        every renderer). html_format.RAW (preview.py's condensed baseline
        ONLY) skips the format, reproducing the pre-D-U8 bytes so the
        preview's formatting_only comparison has its condensed side; the
        identity profile is the only way to reach an unformatted block and
        nothing that pushes or plans uses it.

    Outputs:
        (recent_html, history_html, notes) (tuple[str, str, list[str]]) -
        the HTML formatted (or raw, per format_profile), notes unchanged.

    Raises:
        WpSyncError: entry["cv_path"] is absent from data (cv source), or
        phq's required keys are missing (render_phq's own contract).
        WpRefusal: renderer is "phq" WITHOUT source: dataset (D2); renderer
        outside PHASE1_RENDERERS+phq; history_static escapes the data
        folder; a *_extra.yaml record is malformed (M3); or a dataset item
        misses a renderer key (dataset_items). An entry with
        source: dataset takes its records from data["_datasets"] (plan 2,
        spec D-U3) instead of the cv_path node. html_format.HtmlFormatError
        (a WpRefusal, exit 2): the formatter refuses a block whose shape it
        cannot reformat without changing what the editor shows (R8) - a
        renderer that could produce one is a bug to fix in the renderer,
        never silent markup to swallow.
    --------------------------------------------------------------------------
    """
    cv_path = entry["cv_path"]
    renderer = entry.get("renderer")
    dataset_sourced = entry.get("source") == "dataset"
    if renderer == "phq" and not dataset_sourced:
        raise WpRefusal(
            "renderer 'phq' is refused: supervision is published from ThesisTracker, never from the CV XML (D2)"
        )
    if renderer not in PHASE1_RENDERERS and renderer != "phq":
        raise WpRefusal("unknown renderer %r (expected one of %s)" % (renderer, PHASE1_RENDERERS))
    if not dataset_sourced and cv_path not in data:
        raise WpSyncError("cv_path %r absent from data (keys: %s)" % (cv_path, list(data.keys())))

    subkey = entry.get("subkey")
    items, notes = split_entry_items(entry, data, data_dir, settings)

    if renderer == "phq":
        recent, history, notes = render_phq(items, settings, entry["owner_name"])
        return _format_exit(recent, history, notes, format_profile)

    if renderer == "financement":
        contributions = {}
        if entry.get("editorial_texts") is True:
            raw = _load_yaml_list_or_dict(data_dir, "config/contributions.yaml")
            if raw is not None:
                contributions = {_norm_title(k): v for k, v in (raw.get("contributions", {}) or {}).items()}
            else:
                notes.append("editorial_texts: true mais config/contributions.yaml absent")
        recent, history = render_financement(items, settings, contributions)
        if entry.get("editorial_texts") is True:
            title_chars = config_value(load_config(), "render.missing_contribution_title_chars", CONFIG_NAME)
            missing = [
                _norm_title(g["titre"])[:title_chars]
                for g in items
                if not (contributions.get(_norm_title(g["titre"])) or "").strip()
            ]
            if missing:
                notes.append("%d projets sans texte de contribution : %s" % (len(missing), missing))
    elif renderer == "implications":
        recent, history = render_implications(items, settings)
    elif renderer == "services":
        recent, history = render_services(items, settings)
    else:  # distinctions
        recent, history = render_distinctions({subkey: items}, subkey, settings)

    history_static = entry.get("history_static")
    if history_static:
        resolved = contained_path(data_dir, history_static)
        if resolved.is_file():
            static_html = md_to_html(resolved.read_text(encoding="utf-8"))
            history = (history + "\n" + static_html).strip() if history else static_html
        else:
            notes.append("fichier historique introuvable : %s" % history_static)

    return _format_exit(recent, history, notes, format_profile)
