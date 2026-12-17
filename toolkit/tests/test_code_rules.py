"""Rules AGENTS.md sets for all code, checked on the toolkit's own: annotations are postponed,
and every text read, write and text-mode subprocess names its encoding (Windows would
otherwise use the console's code page)."""

from __future__ import annotations

import ast
from pathlib import Path

from tool_harness import TOOLKIT_DIR

OWN = sorted(
    [
        *(TOOLKIT_DIR / "src").rglob("*.py"),
        *(TOOLKIT_DIR / "template").rglob("*.py"),
        *(TOOLKIT_DIR / "tests").rglob("*.py"),
        TOOLKIT_DIR / "conftest.py",
    ]
)
FUTURE = "from __future__ import annotations"


def _relative(path: Path) -> str:
    return path.relative_to(TOOLKIT_DIR).as_posix()


def test_every_module_postpones_annotations():
    assert OWN
    assert [_relative(p) for p in OWN if FUTURE not in p.read_text(encoding="utf-8")] == []


def _unnamed_encodings(path: Path) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "attr", getattr(node.func, "id", ""))
        keywords = {keyword.arg for keyword in node.keywords}
        text_io = name in ("read_text", "write_text") or "text" in keywords
        if text_io and "encoding" not in keywords:
            found.append(f"{_relative(path)}:{node.lineno} {name}")
    return found


def test_every_text_read_write_and_subprocess_names_its_encoding():
    assert [problem for path in OWN for problem in _unnamed_encodings(path)] == []


def test_every_expected_failure_says_how_to_fix_it():
    """AGENTS.md: errors say how to fix them. Every KitError the kit package raises has a
    hint."""
    found = []
    for path in sorted((TOOLKIT_DIR / "src").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            name = getattr(getattr(node, "func", None), "id", "")
            keywords = {keyword.arg for keyword in getattr(node, "keywords", ())}
            if name in ("InvalidInput", "ExecutionFailed", "KitError") and "hint" not in keywords:
                found.append(f"{_relative(path)}:{node.lineno}")
    assert found == []
