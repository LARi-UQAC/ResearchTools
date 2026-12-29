# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Purpose: run a function written by a model against hidden tests, without giving it access to the computer.

Input: JSON on the standard input with `code` (answer of the model) and `tests` (assertions of the bench).
Output: one line on the standard output. Exit codes: 0 all tests pass, 1 wrong code, 2 refused (forbidden import or
name), 3 invalid input. The caller sets the time limit and stops the program.
"""
from __future__ import annotations

import ast
import json
import sys

# Pure computation only: no file, network, process or introspection module.
ALLOWED = {
    "__future__", "abc", "bisect", "collections", "copy", "dataclasses", "decimal", "enum", "fractions", "functools",
    "heapq", "itertools", "math", "operator", "re", "statistics", "string", "typing",
}
FORBIDDEN = {
    "open", "exec", "eval", "compile", "input", "breakpoint", "globals", "locals", "vars", "getattr", "setattr", "delattr",
    "exit", "quit", "help", "memoryview",
}
# Modules and calls that an allowed module could lead to.
REACHABLE = {"sys", "os", "modules", "builtins", "system", "popen", "inspect", "importlib", "subprocess", "format_map", "io", "random"}
# Dunder names that ordinary classes need. Any other one is a way out of the restrictions.
DUNDERS = {
    "__init__", "__repr__", "__str__", "__len__", "__iter__", "__next__", "__eq__", "__lt__", "__le__", "__gt__", "__ge__",
    "__hash__", "__contains__", "__getitem__", "__setitem__", "__delitem__", "__call__", "__name__", "__post_init__",
    "__slots__", "__bool__", "__add__", "__sub__", "__mul__", "__neg__", "__enter__", "__exit__",
}


def refusal(code: str) -> str | None:
    """Purpose: look for a forbidden construct before anything runs.

    Inputs: code, Python source. Outputs: the reason of the refusal, or None. Raises: SyntaxError for invalid code.
    """
    for node in ast.walk(ast.parse(code)):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or "."]
        for name in names:
            if name.split(".")[0] not in ALLOWED:
                return f"import {name}"
        word = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
        if word and (word in FORBIDDEN and isinstance(node, ast.Name) or word.startswith("__") and word not in DUNDERS):
            return f"name {word}"
        # An allowed module holds references to the others (collections._sys, statistics.random._os).
        if isinstance(node, ast.Attribute) and node.attr.lstrip("_") in REACHABLE:
            return f"attribute {node.attr}"
    return None


def main() -> int:
    """Purpose: check one answer. Inputs: None (standard input). Outputs: exit code, see the module header."""
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        code, tests = data["code"], data["tests"]
    except (ValueError, KeyError, TypeError) as error:
        print(f"INVALID INPUT {error}")
        return 3
    space: dict = {"__name__": "answer"}
    try:
        reason = refusal(code)
        if reason:
            print(f"REFUSED {reason}")
            return 2
        exec(compile(code, "answer.py", "exec"), space)  # noqa: S102 - checked above, that is the purpose
        # Own names for the tests: a helper of a test must not replace a function of the answer that has the same name.
        exec(compile(tests, "tests.py", "exec"), dict(space))  # noqa: S102 - written by us
    except AssertionError as error:
        print(f"WRONG RESULT {error}")
        return 1
    except BaseException as error:  # noqa: BLE001 - SystemExit and RecursionError are failures of the answer too
        print(f"ERROR {type(error).__name__}: {error}")
        return 1
    print("PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
