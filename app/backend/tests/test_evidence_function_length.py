"""Keep every function in the evidence package short enough to read as one pass.

K-01 cut the three long ABX functions into named checks; plan 07.09.26 close-out §5.3
did the same for `runs.py::_validate_reference_closure` (232 lines) and set this guard
so that no function or method in the package grows past 200 lines again.
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
EVIDENCE_ROOT = REPO_ROOT / "app" / "backend" / "app" / "evidence"
MAX_FUNCTION_LINES = 200


def _function_lengths() -> list[tuple[str, int, str, int]]:
    lengths: list[tuple[str, int, str, int]] = []
    for path in sorted(EVIDENCE_ROOT.rglob("*.py")):
        relative = path.relative_to(REPO_ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                assert node.end_lineno is not None
                length = node.end_lineno - node.lineno + 1
                lengths.append((relative, node.lineno, node.name, length))
    return lengths


def test_no_evidence_function_is_longer_than_the_limit() -> None:
    lengths = _function_lengths()
    assert (
        "app/backend/app/evidence/runs.py",
        "_validate_reference_closure",
    ) in {(relative, name) for relative, _, name, _ in lengths}

    too_long = [
        f"{relative}:{line} {name} has {length} lines"
        for relative, line, name, length in lengths
        if length > MAX_FUNCTION_LINES
    ]
    assert too_long == []
