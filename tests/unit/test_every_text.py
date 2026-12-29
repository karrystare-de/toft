"""No text of toft's own is taken for a secret. The scrubber hides `secret: WORD` and `password=X`
wherever they stand, and it can't know who wrote them: "Set each one's secret: toft vault edit ..."
stood in run history as "Set each one's secret: <redacted> vault edit ...", a hint that nobody can
follow. So this reads the source, and each text that a person may see goes through the scrubber
unchanged, with a name put in for what is filled in when it is said."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from itertools import product

from toft.core.redact import redact

from .test_every_hint import sources

FILLED = "\ue000"  # where something is filled in when the text is said
PLAIN = "erp-prod-7"  # a profile's name, a folder, a command's end: what no rule takes for a word
# Names that people give to a login, after which a `:` or a `=` hides the next word. Put in where a
# text names one: "profile api-token: `port` is kept as ..." stood in run history without the port.
LOGINS = ("api-token", "my-password")
NAMES_A_LOGIN = re.compile(rf"(\b(?:profiles?|logins?|vault [a-z]+) ['\"`]?){FILLED}")
SQL = "a statement, which nobody is shown"
HEADER = "what is sent to the server: the scrubber hides it on purpose, wherever it is said"
FILE = "a line of a project's .gitignore, which no answer holds"
# (file, the text's beginning) -> why the scrubber may take a part of it
NOT_SAID = {
    ("toft/core/sql.py", "SET secret_directory = "): SQL,
    ("toft/sessions/catalog.py", "SELECT "): SQL,
    ("toft/sessions/catalog.py", "UPDATE sessions"): SQL,
    ("toft/dispatch/http/access.py", "Bearer "): HEADER,
    ("toft_httpapi/logins.py", "Bearer "): HEADER,
    ("toft_httpapi/logins.py", "Basic "): HEADER,
    ("toft/storage/template.py", "# the context package"): FILE,
    ("toft/storage/updating.py", "# settings and secrets"): FILE,
    ("toft_db/types/sqlite/faults.py", 'unrecognized token: "'): "a pattern of SQLite's own words",
}


def said(node: ast.expr) -> list[str] | None:
    """What `node` says, each way that it may come out, or None when it is no text here."""
    match node:
        case ast.Constant(value=str(text)):
            return [text]
        case ast.JoinedStr(values=values):
            return joined([said(v) for v in values])
        case ast.FormattedValue(value=value):
            return said(value) if isinstance(value, ast.IfExp) else None
        case ast.BinOp(op=ast.Add(), left=left, right=right):
            both = [said(left), said(right)]
            return None if both == [None, None] else joined(both)
        case ast.IfExp(body=body, orelse=orelse):
            either = [said(body), said(orelse)]
            return (
                None if either == [None, None] else [t for one in either for t in one or [FILLED]]
            )
    return None


def joined(parts: list[list[str] | None]) -> list[str]:
    return ["".join(each) for each in product(*(part or [FILLED] for part in parts))]


def texts(node: ast.AST) -> Iterator[tuple[int, str]]:
    """Each whole text under `node`, but for a docstring that is for who reads the code: an
    operation's is its help."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.Expr) and isinstance(child.value, ast.Constant):
            if isinstance(node, ast.ClassDef) and is_operation(node):
                yield child.lineno, str(child.value.value)
        elif isinstance(child, ast.expr) and (ways := said(child)) is not None:
            yield from ((child.lineno, way) for way in ways)
        else:
            yield from texts(child)


def is_operation(node: ast.ClassDef) -> bool:
    named = (line.targets[0] for line in node.body if isinstance(line, ast.Assign))
    return "params_cls" in {ast.unparse(target) for target in named}


def with_names(text: str) -> Iterator[str]:
    """`text` as it is said, with a name in each place that is filled in."""
    for login in (PLAIN, *LOGINS) if NAMES_A_LOGIN.search(text) else (PLAIN,):
        yield NAMES_A_LOGIN.sub(rf"\g<1>{login}", text).replace(FILLED, PLAIN)


def spoilt() -> Iterator[tuple[str, int, str, str]]:
    for file, module in sources().items():
        for line, text in ((n, each) for n, one in texts(module) for each in with_names(one)):
            # one word is no sentence: an address with its token, a pattern
            if " " in text and (left := redact(text)) != text:
                yield file, line, text, left


def test_no_text_of_tofts_own_is_taken_for_a_secret():
    found = list(spoilt())
    excused = {
        (file, line): key
        for file, line, text, _ in found
        for key in NOT_SAID
        if key[0] == file and text.lstrip().startswith(key[1])
    }
    assert [
        f"{file}:{line}: {left!r}" for file, line, _, left in found if (file, line) not in excused
    ] == []
    assert set(excused.values()) == set(NOT_SAID), "one that is no more"


def test_the_walk_finds_each_way_that_a_text_comes_out():
    source = """
fixes = "; ".join(names)
raise Refused(f"Set each one's secret: {fixes}" + (" (and so on)" if more else ""))
hint = f"Give it {'its secret: ' if one else 'nothing'}{name}"
"""
    spoken = {each for _, text in texts(ast.parse(source)) for each in with_names(text)}
    assert {
        f"Set each one's secret: {PLAIN} (and so on)",
        f"Set each one's secret: {PLAIN}",
        f"Give it its secret: {PLAIN}",
        f"Give it nothing{PLAIN}",
    } <= spoken
    assert sum(redact(text) != text for text in spoken) == 3


def test_a_login_that_is_named_as_a_secret_is_named_where_a_text_says_so():
    source = """
said = f"profile {name!r}: {why}"
said = f"with profile {name!r}, {why}"
hint = f"See it (toft vault show {word(name)}: `login`), for {scope}: {why}"
"""
    spoken = {each for _, text in texts(ast.parse(source)) for each in with_names(text)}
    left = {redact(text) for text in spoken if redact(text) != text}
    assert left == {
        "profile api-token: <redacted>",
        "profile my-password: <redacted>",
        f"See it (toft vault show api-token: `<redacted>`), for {PLAIN}: {PLAIN}",
        f"See it (toft vault show my-password: `<redacted>`), for {PLAIN}: {PLAIN}",
    }
