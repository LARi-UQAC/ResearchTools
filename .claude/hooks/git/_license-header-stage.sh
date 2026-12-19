#!/bin/sh
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-19

# Licence header stage - installed by install-git-hooks.ps1 beside the privacy hook, which calls it
# after its privacy refusal (Issue #137, R40, gate 2 of the guarantee for new files).
#
# Runs `scripts/docs/license_header.py --check --staged` from the top of the repository being
# committed. A staged file with no valid header, a foreign licence, an unknown kind or bytes that
# are not UTF-8 refuses the commit (exit 1), prints the offending paths and the command that adds
# the missing headers. The interpreter is the one named by LICENSE_HEADER_PYTHON, else the
# .venv-skills of the MAIN checkout (found through the common git folder, as rt-venv.ps1 does,
# R37). A missing interpreter or tool exits 0 and prints nothing (R11); a tool that fails (a broken
# data file, a git error) warns once and lets the commit through, the CI workflow is the backstop.
# Emergency bypass: `git commit --no-verify`.
# Exit codes (R12): 0 allowed, 1 refused.

top=$(git rev-parse --show-toplevel 2>/dev/null) || exit 0
tool="$top/scripts/docs/license_header.py"
[ -f "$tool" ] || exit 0

py=$LICENSE_HEADER_PYTHON
if [ -z "$py" ]; then
    common=$(git rev-parse --git-common-dir 2>/dev/null) || exit 0
    main=$(cd "$common" 2>/dev/null && cd .. && pwd) || exit 0
    py="$main/.venv-skills/Scripts/python.exe"
fi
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
