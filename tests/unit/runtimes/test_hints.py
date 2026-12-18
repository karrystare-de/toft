"""Every command a hint names works today: each `toft ...` command in the runtimes module's
text, and in the text of storage's runtime operations (`storage.env_*`), parses with the real
CLI parser. A hint naming an operation nobody built yet fails here, not in a person's
terminal."""

from __future__ import annotations

import ast
import re
import shlex
from collections.abc import Iterator
from pathlib import Path

import pytest

import toft.runtimes as runtimes_package
import toft.storage as storage_package
from toft.cli.commands import top_command
from toft.cli.main import ArgError, _parse, build_parser
from toft.session import operations

SAMPLE = "dev"  # what a hint's {...} is filled with
RUNTIMES = Path(runtimes_package.__file__).parent
STORAGE = Path(storage_package.__file__).parent
FILES = sorted(RUNTIMES.glob("*.py")) + sorted([*STORAGE.glob("env*.py"), STORAGE / "wheels.py"])
# a command's text ends at the end of its sentence, clause or brackets
END = re.compile(r"[.;,:](?:\s|$)|\)|\s\(|\s(?:then|or|and|for|if|in|with)\s|\n|$")
# commands only operations nobody can run yet show: each ticket builds its own
NOT_YET = {("runtimes", "test"): "ticket 28: runtimes test runs env_test, which shows it"}


def texts(path: Path) -> Iterator[str]:
    """The strings in `path` (each f-string whole, its fields filled with SAMPLE), without
    docstrings and the comments written into generated files."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            skip |= {id(v) for v in node.values}
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr):
            skip.add(id(body[0].value))
    for node in ast.walk(tree):
        if id(node) in skip:
            continue
        if isinstance(node, ast.JoinedStr):
            yield "".join(v.value if isinstance(v, ast.Constant) else SAMPLE for v in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield from () if node.value.startswith("#") else (node.value,)


def commands(text: str, groups: set[str]) -> Iterator[str]:
    """Each `toft GROUP ...` command in `text`, as words after `toft`."""
    for found in re.finditer(r"\btoft ([a-z]+)\b", text):
        if found[1] in groups:
            rest = text[found.start(1) :]
            yield rest[: END.search(rest).start()]  # type: ignore[union-attr]


def problem(parser, argv: list[str]) -> str | None:
    """Why `argv` is no command the CLI runs, or None."""
    if "--help" in argv:  # a group's or an operation's help: the rest must parse
        argv = [a for a in argv if a != "--help"]
    try:
        args, extra = _parse(parser, argv)
    except ArgError as exc:
        return exc.message
    if extra:
        return f"words it does not take: {extra}"
    if getattr(args, "info", None) is None and top_command(args.command) is None:
        return None if argv == [args.command] else "no such operation"
    return None


@pytest.fixture(scope="module")
def parser():
    return build_parser(operations())


@pytest.fixture(scope="module")
def named(parser) -> dict[str, list[str]]:
    """Every command the scanned files name -> where."""
    groups = set(parser._subparsers._group_actions[0].choices)  # every group and top command
    found: dict[str, list[str]] = {}
    for path in FILES:
        for text in texts(path):
            for command in commands(text, groups):
                found.setdefault(command, []).append(path.name)
    return found


def test_the_scan_finds_the_hints(named):
    said = set(named)
    assert {"runtimes reset dev", "runtimes plugins --kind kit", "runtimes list"} <= said
    assert any(c.startswith("runtimes download") for c in said)
    assert any(c.startswith("runtimes install dev") for c in said)


def test_every_command_a_hint_names_parses(parser, named):
    wrong = {}
    for command, where in sorted(named.items()):
        argv = shlex.split(command)
        if tuple(argv[:2]) in NOT_YET:
            continue
        if (why := problem(parser, argv)) is not None:
            wrong[command] = (why, sorted(set(where)))
    assert wrong == {}


def test_a_reset_hint_names_the_runtime_itself(named):
    """A runtime to rebuild is always known where a hint names reset: never a placeholder."""
    resets = [shlex.split(c) for c in named if c.startswith("runtimes reset")]
    assert resets and all(argv[2:] == [SAMPLE] for argv in resets), resets


def test_the_commands_not_built_yet_still_fail(parser, named):
    """When a ticket builds one, this fails: take it out of NOT_YET."""
    for command in named:
        argv = shlex.split(command)
        if tuple(argv[:2]) in NOT_YET:
            assert problem(parser, argv) is not None, command


def test_a_missing_operation_or_a_wrong_word_is_caught(parser):
    assert problem(parser, ["runtimes", "reset", "dev"]) is None
    assert problem(parser, ["runtimes", "download", "db", "--package", "x"]) is None
    assert problem(parser, ["runtimes"]) is None and problem(parser, ["runtimes", "--help"]) is None
    assert problem(parser, ["runtimes", "rebuild", "dev"]) is not None
    assert problem(parser, ["runtimes", "reset", "dev", "--force"]) is not None
    assert problem(parser, ["runtimes", "reset", "dev", "extra"]) is not None
