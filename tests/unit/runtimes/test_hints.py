"""Every command a hint names works today: each `toft ...` command in the runtimes module's
text, in the text of storage's runtime operations (`storage.env_*`), and in every file that
builds a hint about a runtime (the worker's channel, its values, the worker, the Dispatcher),
parses with the real CLI parser. A hint naming an operation nobody built yet fails here, not
in a person's terminal.

An f-string's fields are filled with SAMPLE, except a call to a hint builder (`doctor_hint`,
`fetch_hint`, ...): that is the builder's real text for sample names, so a command a builder
writes is checked too."""

from __future__ import annotations

import ast
import inspect
import re
import shlex
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

import toft.dispatch as dispatch_package
import toft.runtimes as runtimes_package
import toft.storage as storage_package
import toft.worker as worker_package
from toft.cli.commands import top_command
from toft.cli.main import ArgError, _parse, build_parser
from toft.dispatch import channel
from toft.runtimes import common
from toft.session import operations
from toft.storage import envuv

SAMPLE = "dev"  # what a hint's {...} is filled with
RUNTIMES = Path(runtimes_package.__file__).parent
STORAGE = Path(storage_package.__file__).parent
DISPATCH = Path(dispatch_package.__file__).parent
FILES = [
    *sorted(RUNTIMES.glob("*.py")),
    *sorted([*STORAGE.glob("env*.py"), STORAGE / "wheels.py"]),
    *(DISPATCH / f for f in ("channel.py", "values.py", "calls.py", "dispatcher.py")),
    Path(worker_package.__file__).parent / "__main__.py",
]
# what builds a hint's command: a field calling one is filled with its real text
BUILDERS: dict[str, Callable[..., str]] = {
    "doctor_hint": channel.doctor_hint,
    "fetch_hint": envuv.fetch_hint,
    "download_command": envuv.download_command,
    "install_command": common.install_command,
}
# a command's text ends at the end of its sentence, clause, brackets or backticks
END = re.compile(r"[.;,:](?:\s|$)|\)|`|\s\(|\s(?:then|or|and|for|if|in|with)\s|\n|$")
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
            yield "".join(_filled(v) for v in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield from () if node.value.startswith("#") else (node.value,)
        elif (built := _built(node)) is not None:  # a builder called outside an f-string
            yield built


def _filled(part: ast.expr) -> str:
    if isinstance(part, ast.Constant):
        return str(part.value)
    called = _built(getattr(part, "value", None))
    return SAMPLE if called is None else called


def _built(node: Any) -> str | None:
    """What a call to a hint builder writes, for sample names; None for anything else."""
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
    builder = BUILDERS.get(name or "")
    return None if builder is None else built(builder, node.args)


def built(builder: Callable[..., str], args: list[ast.expr]) -> str:
    """`builder`'s text with a sample for each argument: None where the call passes None,
    a list of SAMPLE for a sequence, 7 for a number, else SAMPLE."""
    params = list(inspect.signature(builder).parameters.values())
    values: list[Any] = []
    for param, arg in zip(params, args, strict=False):
        kind = str(param.annotation)
        if isinstance(arg, ast.Constant) and arg.value is None:
            values.append(None)
        elif "Sequence" in kind or "tuple" in kind:
            values.append([SAMPLE])
        elif kind.startswith("int"):
            values.append(7)
        else:
            values.append(SAMPLE)
    return builder(*values)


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
    assert "runtimes download dev" in said  # fetch_hint's own text, through its call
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


def test_a_reset_hint_names_the_runtime_or_leaves_it_to_the_prompt(named):
    """A reset hint names the runtime to rebuild, or, where the hint can't know it (a value
    file main reads), names none, so the person is asked for it: never a placeholder."""
    resets = [shlex.split(c) for c in named if c.startswith("runtimes reset")]
    assert resets and all(argv[2:] in ([SAMPLE], []) for argv in resets), resets


@pytest.mark.parametrize("runtime", [SAMPLE, None])
def test_the_hint_builders_name_commands_that_run(parser, runtime):
    groups = set(parser._subparsers._group_actions[0].choices)
    texts = [
        channel.doctor_hint(runtime),
        envuv.fetch_hint([SAMPLE], ["requests>=2"]),
        common.install_command(SAMPLE, ["db[oracle]"], 7),
    ]
    found = [c for t in texts for c in commands(t, groups)]
    assert len(found) >= len(texts)
    assert {c: problem(parser, shlex.split(c)) for c in found} == dict.fromkeys(found)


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
