"""Every `toft ...` that a README, the design, a help, a hint or a page of the console shows is a
command that there is, with flags that it takes. Nothing is run here: `toft`'s own parser says what
it knows. That the examples do what their README says is each README's own test."""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
from collections.abc import Iterator
from contextlib import suppress
from difflib import get_close_matches
from functools import cache
from pathlib import Path
from typing import Any

import pytest

import toft_echo
from toft import RESERVED
from toft.cli.main import ArgError, build_parser
from toft.core.params import describe
from toft.session import Session, operations
from toft.testing import inline_session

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
PARCELS = "docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md"
SHARING = "docs/superpowers/specs/2027-01-01-sharing-between-computers-design.md"
# what these designs name and a ticket will build: once it is there, it leaves this list
TO_COME = {
    (PARCELS, "toft docs get-drawio"): "ticket 179",
    (SHARING, "toft share send THING… --to NAME"): "ticket 182",
    (SHARING, "toft share receive"): "ticket 182",
    (SHARING, "toft share new-key"): "ticket 182",
    (SHARING, "toft.share('sales.orders', to=\"Anna's laptop\")"): "ticket 189",
}
# the kits' READMEs are generated from the kits, and name no command of toft's
KIT = re.compile(r"toolkit/(?:tools|utils)/[^/]+/")  # the folder of one, whose README is generated
PLANS = "docs/superpowers/plans/"  # what was to be built, as it was said then
# how a sentence goes on after the name, in a drawing or a message
PROSE = "(?:only|command|can|main|reads|wrote|to|runs (?:on|in|from))"
GLOBAL = r"(?: --(?:json|escaped)| --(?:tenant|environment)[ =]\S+)*"
COMMAND = re.compile(
    rf"(?<![\w./@\"-])toft({GLOBAL}) (?!{PROSE}\b)([a-z][\w-]*)"
    rf"(?:{GLOBAL} ([a-z][\w-]*))?([^`\n|;#]*)"
)
END = re.compile(r"\.\s+(?=\w)|[)]| && | -- |, (?!\w+=)|: | and (?:toft|send) | or (?:toft|leave) ")
INLINE = re.compile(r"(`+)(.+?)\1", re.S)
FLAG = re.compile(r"(?<!\S)(--[a-z][\w-]*)")
# a value in quotes, whose commas, bars and dashes are its own
QUOTED = re.compile(r"""(?<=[\s=])(["'])(?:(?!\1|\n|\btoft ).)*\1(?=[\s),.\]]|$)""")
CONTINUED = re.compile(r"\s+[\\`]$")  # a command that goes on in the next line
# what a command follows in a line of a shell: nothing, a prompt, or another command
BEFORE = re.compile(r"(?:^|[|;&$(=]|\b(?:uv run|winpty|do))\s*$")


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


def files(*patterns: str) -> list[str]:
    """The files of the repository, by their paths in it: also a new one that no `git add` has
    named yet, and none that git ignores or that is deleted."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *patterns],
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        check=True,
    ).stdout.split("\0")
    return sorted({f for f in listed if f and (ROOT / f).is_file()})


def blanked(text: str) -> str:
    """`text` with nothing but `_` in its quotes, as long as it was."""
    return QUOTED.sub(lambda m: m[1] + "_" * (len(m[0]) - 2) + m[1], text)


def wrong(text: str) -> Iterator[tuple[int, str, str]]:
    """Each command in `text` that toft would refuse for its words or flags: where it stands, the
    command and what toft doesn't know of it."""
    plain, at = blanked(text), 0
    while m := COMMAND.search(plain, at):
        own = END.split(m[4], maxsplit=1)[0]
        at = m.end(3) if m[3] and not own else m.start(4) + len(own)
        shown, parser = text[m.start() : m.end()].strip(), words_under(top()).get(m[2])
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
        for flag in FLAG.findall(own):
            if flag not in flags(parser) | flags(top()):
                yield m.start(), shown, f"no flag {flag}"


@cache
def every_operation() -> frozenset[str]:
    """The words that follow a module's in a command."""
    return frozenset(w for module in words_under(top()).values() for w in words_under(module))


def is_a_sentence(text: str, at: int, why: str) -> bool:
    """Whether `toft WORD` at `at`, where WORD is no command, is no command that is misspelled but
    says what toft does (`toft keeps it`). A command stands in backticks, or has a flag or an
    operation's name after a word that looks like a module's (`toft valtb list`)."""
    if "no command" not in why:
        return False
    _, word, after, *_ = [*text[at:].split(maxsplit=3), "", ""]
    looks = bool(get_close_matches(word, words_under(top()), cutoff=0.6))
    after = after.rstrip(".,:;)`")
    return not (
        text[:at].endswith("`") or after.startswith("--") or (looks and after in every_operation())
    )


def code(text: str) -> Iterator[tuple[int, str]]:
    """The code of a Markdown text: each line of a fence, one that goes on in the next with it, and
    each `piece` in a paragraph; with the line it is on."""
    fence, block, begun = "", list[str](), 1
    cut = ""  # the lines before that go on in this one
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
            elif fence and CONTINUED.search(line):
                cut += CONTINUED.sub(" ", line)
            elif fence:
                yield number, cut + (line.lstrip() if cut else line)
                cut = ""
            continue
        block.append(line)


def documents() -> list[str]:
    return [f for f in files("*.md") if not f.startswith(PLANS) and not KIT.match(f)]


def not_there(document: str) -> Iterator[tuple[int, str, str]]:
    """Each command that a document shows and toft would refuse: the line, the command and why."""
    for line, piece in code((ROOT / document).read_text("utf-8")):
        for at, shown, why in wrong(piece):
            if BEFORE.search(piece[:at]) or not is_a_sentence(piece, at, why):
                yield line, shown, why


@pytest.mark.parametrize("document", documents())
def test_a_command_a_document_shows_is_one_that_there_is(document):
    said = [
        f"{document}:{line}: {why}: {shown}"
        for line, shown, why in not_there(document)
        if (document, shown) not in {*NOT_TOFTS, *TO_COME}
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
                    if not is_a_sentence(text, at, why)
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


PROMPT = re.compile(r"(?m)^(?:>>>|\.\.\.) ?")
CALL = re.compile(r"(?:\w+ = )?(?:s|toft)\.\w.*\)$")


def python_blocks(text: str) -> Iterator[str]:
    """The Python of a Markdown text: each fence that says so, what is typed in one with prompts,
    and a call that stands in a paragraph."""
    for m in re.finditer(r"^( *)```(\w*)[^\n]*\n(.*?)^\1```", text, re.S | re.M):
        block = re.sub(rf"(?m)^{m[1]}", "", m[3])
        if m[2] == "python":
            yield block
        elif m[2] == "pycon":
            typed = [one for one in block.splitlines() if PROMPT.match(one)]
            yield PROMPT.sub("", "\n".join(typed))
    for _, piece in code(re.sub(r"(?ms)^( *)```.*?^\1```", "", text)):
        with suppress(SyntaxError):  # `s.db.fetch_all(...`: a piece of one
            if CALL.match(piece) and ast.parse(piece):
                yield piece


def calls(block: str) -> Iterator[tuple[list[str], ast.Call]]:
    """The calls in a Python example of what has a name, by its parts: `s.dataset.show(...)`."""
    for node in ast.walk(ast.parse(block)):
        if isinstance(node, ast.Call) and re.fullmatch(r"\w+(\.\w+)+", ast.unparse(node.func)):
            yield ast.unparse(node.func).split("."), node


def wrong_call(parts: list[str], call: ast.Call, session: Session) -> str | None:
    """What toft doesn't know of a call: its name, or a param."""
    known = {o.name: o for o in operations()}
    name = f"{parts[-2]}.{parts[-1].rstrip('_')}"
    if name in known and not known[name].hidden:
        if name in {".".join(more) for more in takes_more()}:
            return None
        fields = {f.name for f in describe(known[name].params_cls)} | {"value"}  # the rows
        return next(
            (f"no param {k.arg}" for k in call.keywords if k.arg not in {None, *fields}), None
        )
    if parts[0] not in ("s", "toft") or (parts[0] == "toft" and parts[1] in RESERVED):
        return None
    of: Any = session
    for part in parts[1:]:
        of = getattr(of, part, None)
    return None if callable(of) else "nothing of that name to call"


@pytest.fixture(scope="module")
def session(tmp_path_factory) -> Iterator[Session]:
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("TOFT_HOME", str(tmp_path_factory.mktemp("home")))
        with inline_session("acme", modules=(toft_echo.MODULE,)) as s:
            yield s


def calls_not_there(document: str, session: Session) -> Iterator[tuple[str, str]]:
    """Each call in a document's Python that toft would refuse, and why."""
    for block in python_blocks((ROOT / document).read_text("utf-8")):
        for parts, call in calls(block):
            if why := wrong_call(parts, call, session):
                yield ast.unparse(call), why


@pytest.mark.parametrize("document", documents())
def test_a_call_in_a_python_example_is_one_that_there_is_with_its_params(document, session):
    said = [
        f"{document}: {why}: {shown}"
        for shown, why in calls_not_there(document, session)
        if (document, shown) not in TO_COME
    ]
    assert said == []


def test_what_is_to_come_leaves_the_list_once_it_is_there(session):
    for document in sorted({document for document, _ in TO_COME}):
        listed = {shown for of, shown in TO_COME if of == document}
        missing = {shown for _, shown, _ in not_there(document)}
        missing |= {shown for shown, _ in calls_not_there(document, session)}
        assert listed <= missing, "built by now, or no longer in the document"
