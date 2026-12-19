# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

"""
Static suite for .github/workflows/license-header.yml and .github/CODEOWNERS (Issue #137): the
pull-request gate that runs the licence header check with the checker, data and LICENSE taken from
the BASE branch, so the change under review cannot weaken the check that judges it.

It reads both files as text with line and regular-expression checks (no YAML module, R21) and finds
them from the repository root. Each rule is a function over the text, applied to the real files and
then to a mutated copy that breaks that one rule (R20). Proves: every `uses:` is pinned to a 40-hex
commit, the trigger is pull_request, the permissions are read-only, the checker runs from the
.license-guard folder with that folder's config and licence file, the second checkout takes the base
ref into that folder, the sparse checkout lists the six deciding files, the code owners file covers
the deciding files, and a missing checker on the base branch is a bootstrap warning only until the
checker has existed, and the untracked base-branch copy is left out of the universe. Does not prove: that GitHub runs the workflow as written.
"""

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
WORKFLOW = REPO / ".github" / "workflows" / "license-header.yml"
CODEOWNERS = REPO / ".github" / "CODEOWNERS"
DECIDING_FILES = (
    "scripts/docs/license_header.py",
    "scripts/docs/license_header_core.py",
    "scripts/docs/license_header_git.py",
    "scripts/docs/license_header_manifest.py",
    "scripts/docs/license-header.json",
    "LICENSE",
)
OWNED_PATTERNS = (
    "/.github/workflows/",
    "/scripts/docs/license_header*.py",
    "/scripts/docs/license-header.json",
    "/LICENSE",
    "/.claude/hooks/",
)


def uses_are_pinned(text: str) -> bool:
    """Purpose: every `uses:` value ends in an at sign and 40 hexadecimal characters."""
    values = re.findall(r"^\s*-?\s*uses:\s*(\S+)", text, re.MULTILINE)
    return bool(values) and all(re.search(r"@[0-9a-f]{40}$", v) for v in values)


def trigger_is_pull_request(text: str) -> bool:
    """Purpose: the only trigger is pull_request."""
    block = re.search(r"^on:\s*\n((?:[ \t]+.*\n|\n)+)", text, re.MULTILINE)
    if not block:
        return False
    keys = re.findall(r"^  ([a-z_]+):", block.group(1), re.MULTILINE)
    return keys == ["pull_request"]


def permissions_are_read_only(text: str) -> bool:
    """Purpose: contents: read, and no write permission anywhere."""
    return bool(re.search(r"^permissions:\s*\n\s+contents:\s*read\s*$", text, re.MULTILINE)) and not re.search(
        r":\s*write\b", text)


def checker_runs_from_the_guard_folder(text: str) -> bool:
    """Purpose: each line that starts the checker goes through .license-guard with its config and licence file."""
    runs = [line for line in text.splitlines() if "license_header.py" in line and "--check" in line]
    return bool(runs) and all(
        re.search(r"python3?\s+\.license-guard/scripts/docs/license_header\.py\b", line)
        and "--config .license-guard/scripts/docs/license-header.json" in line
        and "--licence-file .license-guard/LICENSE" in line
        for line in runs)


def second_checkout_uses_the_base_ref(text: str) -> bool:
    """Purpose: a checkout step with ref from github.base_ref and the path .license-guard."""
    for step in re.split(r"\n      - ", text):
        if "actions/checkout" in step and "path: .license-guard" in step:
            return "ref: ${{ github.base_ref }}" in step
    return False


def sparse_checkout_lists_the_deciding_files(text: str) -> bool:
    """Purpose: the guard checkout names the six files of the spec."""
    for step in re.split(r"\n      - ", text):
        if "path: .license-guard" in step:
            return "sparse-checkout:" in step and all(re.search(rf"^\s+{re.escape(f)}\s*$", step, re.MULTILINE) for f in DECIDING_FILES)
    return False


def checker_never_runs_from_the_checkout(text: str) -> bool:
    """Purpose: no line starts the checker from a path that is not under .license-guard."""
    for line in text.splitlines():
        if re.search(r"license_header\.py", line) and re.search(r"\bpython3?\b", line):
            if ".license-guard/scripts/docs/license_header.py" not in line:
                return False
    return True


def bootstrap_is_limited_to_a_checker_that_never_existed(text: str) -> bool:
    """Purpose: a missing checker is a warning only when the base branch has no history of it, else an error."""
    return ("::warning::" in text and "::error::" in text and "git -C .license-guard log" in text)


def guard_folder_is_left_out_of_the_universe(text: str) -> bool:
    """Purpose: the base-branch copy is untracked in the checkout, so it is excluded before the check judges the tree."""
    exclude = re.search(r'echo\s+"?\.license-guard/"?\s*>>\s*\.git/info/exclude', text)
    run = text.find("python3 .license-guard/scripts/docs/license_header.py")
    return exclude is not None and 0 <= exclude.start() < run


def codeowners_cover_the_deciding_files(text: str) -> bool:
    """Purpose: each deciding pattern starts a line of the code owners file."""
    lines = [line.strip() for line in text.splitlines()]
    return all(any(line.startswith(p + " ") for line in lines) for p in OWNED_PATTERNS)


RULES = (
    (uses_are_pinned, "workflow"),
    (trigger_is_pull_request, "workflow"),
    (permissions_are_read_only, "workflow"),
    (checker_runs_from_the_guard_folder, "workflow"),
    (second_checkout_uses_the_base_ref, "workflow"),
    (sparse_checkout_lists_the_deciding_files, "workflow"),
    (checker_never_runs_from_the_checkout, "workflow"),
    (bootstrap_is_limited_to_a_checker_that_never_existed, "workflow"),
    (guard_folder_is_left_out_of_the_universe, "workflow"),
    (codeowners_cover_the_deciding_files, "codeowners"),
)


def mutate(rule, text: str) -> str:
    """Purpose: break exactly the one thing a rule protects, so the rule must say no."""
    name = rule.__name__
    if name == "uses_are_pinned":
        return re.sub(r"(uses:\s*actions/checkout)@[0-9a-f]{40}", r"\1@v4", text, count=1)
    if name == "trigger_is_pull_request":
        return text.replace("on:\n  pull_request:", "on:\n  pull_request_target:", 1)
    if name == "permissions_are_read_only":
        return text.replace("contents: read", "contents: write", 1)
    if name == "checker_runs_from_the_guard_folder":
        return text.replace("python3 .license-guard/scripts/docs/license_header.py", "python3 scripts/docs/license_header.py")
    if name == "second_checkout_uses_the_base_ref":
        return text.replace("ref: ${{ github.base_ref }}", "ref: ${{ github.head_ref }}")
    if name == "sparse_checkout_lists_the_deciding_files":
        return re.sub(r"^\s+scripts/docs/license_header_core\.py\s*\n", "", text, count=1, flags=re.MULTILINE)
    if name == "checker_never_runs_from_the_checkout":
        return text + "\n          python3 scripts/docs/license_header.py --check\n"
    if name == "bootstrap_is_limited_to_a_checker_that_never_existed":
        return text.replace("git -C .license-guard log", "true")
    if name == "guard_folder_is_left_out_of_the_universe":
        return text.replace(".git/info/exclude", ".git/info/other")
    if name == "codeowners_cover_the_deciding_files":
        return text.replace("/LICENSE @LARi-UQAC\n", "")
    raise AssertionError(name)


class TestLicenseHeaderCi(unittest.TestCase):
    """Each rule holds on the real files and fails on its mutated copy."""

    @classmethod
    def setUpClass(cls):
        cls.texts = {"workflow": WORKFLOW.read_text(encoding="utf-8"), "codeowners": CODEOWNERS.read_text(encoding="utf-8")}

    def test_every_rule_holds_on_the_real_files(self):
        for rule, which in RULES:
            with self.subTest(rule=rule.__name__):
                self.assertTrue(rule(self.texts[which]), rule.__doc__)

    def test_every_rule_fails_on_its_mutated_copy(self):
        for rule, which in RULES:
            with self.subTest(rule=rule.__name__):
                mutated = mutate(rule, self.texts[which])
                self.assertNotEqual(mutated, self.texts[which], "the mutation changed nothing")
                self.assertFalse(rule(mutated), "the rule accepted a weakened copy")

    def test_the_workflow_is_named_license_header(self):
        self.assertRegex(self.texts["workflow"], r"(?m)^name:\s*license-header\s*$")

    def test_the_timeout_matches_the_privacy_workflow(self):
        privacy = (REPO / ".github" / "workflows" / "privacy-scan.yml").read_text(encoding="utf-8")
        wanted = re.search(r"timeout-minutes:\s*(\d+)", privacy).group(1)
        self.assertRegex(self.texts["workflow"], rf"timeout-minutes:\s*{wanted}\b")

    def test_the_pinned_checkout_is_the_one_of_the_privacy_workflow(self):
        privacy = (REPO / ".github" / "workflows" / "privacy-scan.yml").read_text(encoding="utf-8")
        pinned = re.search(r"uses:\s*(actions/checkout@[0-9a-f]{40})", privacy).group(1)
        self.assertEqual(set(re.findall(r"uses:\s*(\S+)", self.texts["workflow"])), {pinned})


if __name__ == "__main__":
    unittest.main()
