"""Every `toft ...` that a README, the design, a help, a hint or a page of the console shows is a
command that there is, with flags that it takes. Nothing is run here: `toft`'s own parser says what
it knows. That the examples do what their README says is each README's own test."""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import textwrap
from collections.abc import Iterator
from contextlib import suppress
from functools import cache
from pathlib import Path

import pytest

from toft.cli.main import ArgError, build_parser
from toft.core.params import describe
from toft.session import operations

ROOT = Path(__file__).parents[2]
DESIGN = "docs/superpowers/specs/2026-12-13-toft-design.md"
CLI = "src/toft/cli/README.md"
# (document, command) -> why it stands there and toft refuses it all the same
NOT_TOFTS = {
    (CLI, "toft storage write-parquet"): "it is refused there, and the README shows with what",
    (CLI, "toft echo fetch-many --n 2500 --size 1000"): "echo is there for tests alone",
    (CLI, "toft --json echo fetch-many --n 2500 --size 1000 > first.json"): "the same",
    (DESIGN, "toft backup doctor --repair"): "an option that was not taken",
    (CLI, 'toft tenant create acme --dispay-name "Acme Corp"'): "a word mistyped on purpose",
}
# the kits' READMEs are generated from the kits, and name no command of toft's
KITS = ("toolkit/tools/", "toolkit/utils/")
PLANS = "docs/superpowers/plans/"  # what was to be built, as it was said then
# how a sentence goes on after the name, in a drawing or a message
PROSE = "(?:only|command|can|reads|wrote|to|runs (?:on|in|from))"
GLOBAL = r"(?: --(?:json|escaped)| --(?:tenant|environment)[ =]\S+)*"
COMMAND = re.compile(
    rf"(?<![\w./@\"-])toft({GLOBAL}) (?!{PROSE}\b)([a-z][\w-]*)"
    rf"(?:{GLOBAL} ([a-z][\w-]*))?([^`\n|;#]*)"
)
END = re.compile(r"\.\s+(?=\w)|[)]| && | -- |, (?!\w+=)|: | and (?:toft|send) | or (?:toft|leave) ")
INLINE = re.compile(r"(`+)(.+?)\1", re.S)
FLAG = re.compile(r"(?<!\S)(--[a-z][\w-]*)")


@cache
def top() -> argparse.ArgumentParser:
    return build_parser(operations())


def words_under(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    """The parsers of the words that may follow, by word."""
    held = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    return dict(held[0].choices) if held else {}


def flags(parser: argparse.ArgumentParser) -> set[str]:
    return {flag for action in parser._actions for flag in action.option_strings}


@cache
def takes_more() -> set[tuple[str, str]]:
    """The commands that take flags which their parser doesn't name: those of the operation that
    they run, and those of a kit's own script."""
    more = (o for o in operations() if o.late or any(f.params_of for f in describe(o.params_cls)))
    return {(o.module, o.name.partition(".")[2]) for o in more}


def wrong(text: str) -> Iterator[tuple[int, str, str]]:
    """Each command in `text` that toft would refuse for its words or flags: where it stands, the
    command and what toft doesn't know of it."""
    for m in COMMAND.finditer(text):
        shown, parser = m[0].strip(), words_under(top()).get(m[2])
        if parser is None:
            yield m.start(), shown, f"no command {m[2]}"
            continue
        below = words_under(parser)
        if below:
            if m[3] is None:
                continue  # `toft vault ...`: the module, as such
            if m[3] not in below:
                yield m.start(), shown, f"no operation {m[2]} {m[3]}"
                continue
            if (m[2], m[3].replace("-", "_")) in takes_more():
                continue
            parser = below[m[3]]
        with suppress(ArgError):  # an operation's flags are added when it first parses
            parser.parse_known_args([])
        for flag in FLAG.findall(END.split(m[4], maxsplit=1)[0]):
            if flag not in flags(parser) | flags(top()):
                yield m.start(), shown, f"no flag {flag}"


def code(text: str) -> Iterator[tuple[int, str]]:
    """The code of a Markdown text: each line of a fence, and each `piece` in a paragraph; with
    the line it is on."""
    fence, block, begun = "", list[str](), 1
    for number, line in enumerate([*text.splitlines(), ""], start=1):
        marks = re.match(r"\s*(`{3,})", line)
        if fence or marks or not line.strip():
            paragraph = "\n".join(block)
            for piece in INLINE.finditer(paragraph):
                yield begun + paragraph.count("\n", 0, piece.start()), " ".join(piece[2].split())
            block, begun = [], number + 1
            if marks and not fence:
                fence = marks[1]
            elif marks and line.strip() == fence:
                fence = ""
            elif fence:
                yield number, line
            continue
        block.append(line)


def documents() -> list[str]:
    listed = subprocess.run(
        ["git", "ls-files", "*.md"], cwd=ROOT, capture_output=True, encoding="utf-8", check=True
    ).stdout.split()
    return [f for f in listed if not f.startswith((PLANS, *KITS))]


@pytest.mark.parametrize("document", documents())
def test_a_command_a_document_shows_is_one_that_there_is(document):
    said = [
        f"{document}:{line}: {why}: {shown}"
        for line, piece in code((ROOT / document).read_text("utf-8"))
        for _, shown, why in wrong(piece)
        if (document, shown) not in NOT_TOFTS
    ]
    assert said == []


def texts(module: ast.Module) -> Iterator[tuple[int, str]]:
    """Each text of a source file, with an X for what is filled in when it is said."""
    inner = set[int]()
    for node in ast.walk(module):
        if isinstance(node, ast.JoinedStr):
            inner |= {id(v) for v in ast.walk(node) if v is not node}
            parts = (v.value if isinstance(v, ast.Constant) else "X" for v in node.values)
            yield node.lineno, "".join(str(p) for p in parts)
        elif (
            isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in inner
        ):
            yield node.lineno, node.value


def test_a_command_that_a_help_or_a_hint_names_is_one_that_there_is():
    said = []
    for folder in (ROOT / "src", *sorted(ROOT.glob("plugins/*/src"))):
        for file in sorted(folder.rglob("*.py")):
            for line, text in texts(ast.parse(file.read_text("utf-8"))):
                said += [
                    f"{file.relative_to(ROOT).as_posix()}:{line}: {why}: {shown}"
                    for at, shown, why in wrong(text)
                    if "no command" not in why or text[:at].endswith("`")  # else a sentence
                ]
    assert said == []


def page_commands(source: str) -> Iterator[tuple[int, str]]:
    """The commands in a page's source, with an X for what is filled in: those of `TypedCommand`,
    which writes the `toft` before them itself, and those in a `<code>`."""
    for m in re.finditer(
        r'<TypedCommand[^>]*? :command="`([^"]*)`"|<code>(toft [^<]*)</code>', source
    ):
        shown = f"toft {m[1]}" if m[1] else m[2]
        shown = re.sub(r"\$\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}|\{\{.*?\}\}", "X", shown)
        yield source.count("\n", 0, m.start()) + 1, shown.replace("&quot;", '"')


def test_a_command_that_a_page_of_the_console_shows_is_one_that_there_is():
    said, seen = [], 0
    for file in sorted((ROOT / "console/src").rglob("*.vue")):
        for line, shown in page_commands(file.read_text("utf-8")):
            seen += 1
            name = file.relative_to(ROOT).as_posix()
            assert COMMAND.match(shown), f"{name}:{line}: not read as a command: {shown}"
            said += [f"{name}:{line}: {why}: {shown}" for _, _, why in wrong(shown)]
    assert said == []
    assert seen > 30, "the pages' commands are no longer written as this test reads them"


def python_blocks(text: str) -> Iterator[str]:
    """Each fence of a Markdown text that says it is Python."""
    for m in re.finditer(r"^( *)```(\w*)[^\n]*\n(.*?)^\1```", text, re.S | re.M):
        if m[2] == "python":
            yield textwrap.dedent(m[3])


def calls(block: str) -> Iterator[tuple[str, ast.Call]]:
    """The calls of operations in a Python example, by the operation's name."""
    for node in ast.walk(ast.parse(block)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            module = ast.unparse(node.func.value).rpartition(".")[2]
            yield f"{module}.{node.func.attr.rstrip('_')}", node


@pytest.mark.parametrize("document", documents())
def test_a_call_in_a_python_example_gives_params_that_its_operation_has(document):
    known, said = {o.name: o for o in operations()}, []
    for block in python_blocks((ROOT / document).read_text("utf-8")):
        for name, call in calls(block):
            if name not in known or name in {".".join(more) for more in takes_more()}:
                continue
            fields = {f.name for f in describe(known[name].params_cls)} | {"value"}  # the rows
            said += [
                f"{document}: {name} has no {given.arg}: {ast.unparse(call)}"
                for given in call.keywords
                if given.arg is not None and given.arg not in fields
            ]
    assert said == []
