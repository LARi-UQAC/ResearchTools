# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-05

"""ugs_config - reads the work-ugs-audit configuration."""

import json
import os
import re
from pathlib import Path

_PROFILE_RE = re.compile(r"^active_profile:[ \t]*([A-Za-z0-9_-]+)[ \t]*$", re.MULTILINE)


class ConfigError(ValueError):
    """Raised when a configuration value is missing or malformed."""


REQUIRED_KEYS = (
    "annotation.colors",
    "references.url_timeout_s",
    "references.max_retries",
    "batch.outlier_z",
    "driver.audit_retries",
    "driver.request_timeout_s",
    "driver.count_timeout_s",
    "driver.evict_request_timeout_s",
    "driver.evict_wait_s",
    "driver.evict_poll_s",
    "driver.keep_models_loaded",
    "driver.parallel_calls",
    "sections.wait_for_owner",
    "grade.whole_report",
    "files.replace_attempts",
    "files.replace_pause_s",
    "rubric.section_heading_regex",
    "rubric.total_regex",
    "rubric.min_check_words",
    "rubric.loose_heading_regex",
    "rubric.element_regexes",
    "vision.min_word_share",
    "language.comment_min_words",
    "vision.kind_aliases",
)


def default_path() -> Path:
    """
    Purpose: The configuration file that every script reads when its caller names none.
    Inputs: None (variable RT_ENGINE_HOME, the data folder of the fast engines).
    Outputs: Path: when config/ugs_config.json of that folder exists (written by rt-dashboard), the file of
        assets that its key `settings` names, or that file itself when it holds settings.
        assets/ugs_config.json otherwise.
    Raises: ConfigError: the named file is not one of assets.
    """
    assets = Path(__file__).resolve().parent.parent / "assets"
    home = os.environ.get("RT_ENGINE_HOME")
    chosen = Path(home) / "config" / "ugs_config.json" if home else None
    if chosen is None or not chosen.is_file():
        return assets / "ugs_config.json"
    try:
        held = json.loads(chosen.read_text(encoding="utf-8"))
    except ValueError:
        return chosen  # load() refuses it by name
    if not isinstance(held, dict) or "settings" not in held:
        return chosen
    # The name comes from a file (R24): compared with the names that exist, never joined first.
    if held["settings"] not in [path.name for path in assets.glob("ugs_config*.json")]:
        raise ConfigError(f"{chosen} names settings that the skill does not have: {held['settings']}")
    return assets / held["settings"]


def load(path: Path) -> dict:
    """Reads and validates the UGS configuration file.

    Purpose: Load and validate the UGS configuration from a JSON file.
    Inputs: path (Path): The path to the configuration JSON file.
    Outputs: dict: A dictionary mapping each dotted key to its "value".
    Raises: ConfigError: If the file is missing, contains invalid JSON,
        is not a dict, or any entry lacks required structure or keys.
    """
    if not path.exists():
        raise ConfigError(f"missing file: {path}")

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise ConfigError(f"invalid JSON: {path}")

    if not isinstance(raw, dict):
        raise ConfigError(f"top level must be a dict: {path}")

    result = {}
    for dotted_key, entry in raw.items():
        if not isinstance(entry, dict):
            raise ConfigError(f"entry for {dotted_key} must be a dict: {path}")
        if "value" not in entry:
            raise ConfigError(f"missing 'value' for {dotted_key}: {path}")
        if "provenance" not in entry or not isinstance(entry["provenance"], str) or not entry["provenance"]:
            raise ConfigError(f"missing or empty 'provenance' for {dotted_key}: {path}")
        result[dotted_key] = entry["value"]

    for key in REQUIRED_KEYS:
        if key not in result:
            raise ConfigError(f"missing required key '{key}': {path}")

    _check_element_rules(result, path)
    return result


def _check_element_rules(config: dict, path: Path) -> None:
    """
    Purpose: Check that each rubric element rule compiles and has a capture group (review round 1, finding 13), so a bad
        rule is a named error at load and never a silent empty element list at grading time.
    Inputs:
        config: dict - The loaded configuration, dotted key to value.
        path: Path - The file, for the message.
    Outputs:
        None.
    Raises:
        ConfigError: If a rule is not a text, does not compile, or has no capture group.
    """
    rules = config.get("rubric.element_regexes")
    if not isinstance(rules, list) or not rules:
        raise ConfigError(f"'rubric.element_regexes' must be a non-empty list of patterns: {path}")
    for rule in rules:
        if not isinstance(rule, str):
            raise ConfigError(f"'rubric.element_regexes' holds a rule that is not text: {path}")
        try:
            compiled = re.compile(rule)
        except re.error as exc:
            raise ConfigError(f"'rubric.element_regexes' holds a rule that does not compile ({exc}): {path}")
        if compiled.groups < 1:
            raise ConfigError(f"'rubric.element_regexes' holds a rule without a capture group: {path}")

def annotation_author(repo_root: Path) -> str:
    """
    Purpose: Return the author name from the active profile in CLAUDE.md.
    Inputs: repo_root (Path): root directory of the repository.
    Outputs: str: the stripped author name.
    Raises: ConfigError: if any required file, key, or value is missing or invalid.
    """
    import yaml

    claude_path = repo_root / ".claude" / "CLAUDE.md"
    if not claude_path.is_file():
        raise ConfigError(f"Missing file: {claude_path}")

    content = claude_path.read_text(encoding="utf-8")
    match = _PROFILE_RE.search(content)
    if not match:
        raise ConfigError("active_profile line is missing from CLAUDE.md")

    profile_name = match.group(1)
    profile_path = repo_root / "profiles" / f"{profile_name}.yaml"
    if not profile_path.is_file():
        raise ConfigError(f"Missing profile file: {profile_path}")

    data = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "author" not in data:
        raise ConfigError(f"Missing 'author' block in {profile_path}")

    author = data["author"]
    if not isinstance(author, dict) or "name" not in author:
        raise ConfigError(f"Missing 'name' key in author block of {profile_path}")

    name = author["name"]
    if not isinstance(name, str) or not name.strip():
        raise ConfigError(f"Invalid 'name' value in {profile_path}")

    return name.strip()