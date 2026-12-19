#!/bin/sh
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

# Licence header stage - installed by install-git-hooks.ps1 beside the privacy hook, which calls it
# after its privacy refusal (Issue #137, R40, gate 2 of the guarantee for new files).
#
# Runs `scripts/docs/license_header.py --check --staged` against the repository being committed.
# TRUST (review finding, R35 round 1, 2026-12-19): this hook is global, so it runs in every
# repository of the machine, third-party clones included, and it must never execute anything that
# sits in the repository being committed. The checker and the interpreter therefore come ONLY from
# the clone named by the user-scope variable RESEARCHTOOLS_ROOT, and only a repository that shares
# its git common folder with that clone (the clone, or one of its worktrees) is judged. The
# repository's own data (the data file, LICENSE, the record) is read by the checker as data.
# A staged file with no valid header, a foreign licence, an unknown kind or bytes that are not
# UTF-8 refuses the commit (exit 1), prints the offending paths and the command that adds the
# missing headers. The interpreter is LICENSE_HEADER_PYTHON, else the .venv-skills of the MAIN
# checkout of the trusted clone (R37). Variable unset, no tool, another repository or no interpreter:
# exit 0 and print nothing (R11). A tool that fails (a broken data file, a git error) warns once and
# lets the commit through, the CI workflow is the backstop. Emergency bypass: `git commit --no-verify`.
# Exit codes (R12): 0 allowed, 1 refused.

trusted=$RESEARCHTOOLS_ROOT
[ -n "$trusted" ] || exit 0
tool="$trusted/scripts/docs/license_header.py"
[ -f "$tool" ] || exit 0

top=$(git rev-parse --show-toplevel 2>/dev/null) || exit 0
# The installer also copies the privacy hook as pre-merge-commit. A merge brings in files the
# committer did not write (those of a branch that predates the rule), and the only fix the stage
# could print would rewrite a colleague's files inside the merge commit: leave merges to CI.
# The privacy hook passes its own name as the first argument; a conflicted merge finished with
# `git commit` has MERGE_HEAD, a clean merge runs as pre-merge-commit.
gitdir=$(git rev-parse --git-dir 2>/dev/null) || exit 0
[ "$1" = "pre-merge-commit" ] && exit 0
[ -f "$gitdir/MERGE_HEAD" ] && exit 0
mine=$(cd "$(git rev-parse --git-common-dir 2>/dev/null)" 2>/dev/null && pwd -P) || exit 0
theirs=$(cd "$trusted" 2>/dev/null && cd "$(git rev-parse --git-common-dir 2>/dev/null)" 2>/dev/null && pwd -P) || exit 0
[ "$mine" = "$theirs" ] || exit 0

py=$LICENSE_HEADER_PYTHON
[ -n "$py" ] || py="$theirs/../.venv-skills/Scripts/python.exe"
[ -f "$py" ] || exit 0

out=$("$py" "$tool" --check --staged --repo-root "$top" 2>&1)
rc=$?
[ $rc -eq 0 ] && exit 0

if [ $rc -ne 2 ]; then
    echo "licence header stage: the check could not run (exit $rc), commit allowed; CI still checks:" >&2
    printf '%s\n' "$out" | head -5 >&2
    exit 0
fi

echo "licence header stage: commit refused, these staged files have no valid licence header (R40):" >&2
printf '%s\n' "$out" | awk -F '\t' 'NF == 2 { printf "  %s  %s\n", $1, $2 }' >&2
paths=$(printf '%s\n' "$out" | awk -F '\t' '$1 == "missing" && NF == 2 { printf " --path %s", $2 }')
if [ -n "$paths" ]; then
    echo "Add the missing headers, then stage the files again:" >&2
    echo "  python scripts/docs/license_header.py --apply$paths" >&2
fi
exit 1
