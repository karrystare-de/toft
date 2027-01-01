"""The cells of the notebook a new pipeline begins as (`toft_pipeline.new`): the session, the
source, the steps, the rules and the table, a dry run, and `p.save()`. Run from the top as it is,
it reads the first rows of its source and writes to no table: the real run, `p.run()`, is named in
its text alone.

What a person named (a query, a file, a table) goes into the code as a literal of Python's own, and
into the text as code, so no quote or mark in it means anything there."""

from __future__ import annotations

import keyword
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from toft_pipeline.dates import path_as_letters

PRODUCTION = "prod"  # the environment a person is told of before anything reads it
_A_PERMISSION = "allow_classification"  # of `Pipeline.run`, beside the values
STEPS = """\
rows = rows.trim()
# rows = rows.filter("amount > 0")
# rows = rows.add({"day": "cast(order_date, 'date')"})"""
RULES = 'rows = rows.check([{"type": "row_count", "min": 1, "level": "warn"}])'


@dataclass(frozen=True, kw_only=True)
class QuerySource:
    """A saved query, the names its values are bound to, and the profile it is asked with, with
    the environment the profile is of; no profile for one over the lakes."""

    query: str
    profile: str | None = None
    binds: tuple[str, ...] = ()
    environment: str | None = None

    @property
    def production(self) -> bool:
        return self.environment == PRODUCTION

    def said(self) -> str:
        by = f"with the profile {as_code(self.profile)}" if self.profile else "over the lakes"
        return f"the saved query {as_code(self.query)} {by}"

    def code(self) -> str:
        binds = f", binds={literal(dict.fromkeys(self.binds))}" if self.binds else ""
        profile = "" if self.profile is None else f"{literal(self.profile)}, "
        return f"rows = p.source({profile}saved_query={literal(self.query)}{binds})"


@dataclass(frozen=True, kw_only=True)
class FileSource:
    """A file of a scope."""

    scope: str
    file: str
    binds: tuple[str, ...] = ()
    environment: str | None = None
    production: bool = False

    def said(self) -> str:
        return f"the file {as_code(self.file)} of the scope {as_code(self.scope)}"

    def code(self) -> str:
        return f"rows = p.file({literal(self.scope)}, {literal(path_as_letters(self.file))})"


type Source = QuerySource | FileSource


def cells(name: str, source: Source, table: str, *, there: bool) -> list[Mapping[str, str]]:
    """The notebook of the new pipeline `name`, which reads `source` and writes `table`, one that
    is `there` or that its first run makes."""
    environment = f"environment={literal(source.environment)}" if source.environment else ""
    given = f"vars={literal(dict.fromkeys(source.binds))}" if source.binds else ""
    return [
        _text(f"# {name}", _what(source, table), *_told_of_production(source)),
        _code(
            "import toft",
            "",
            f"toft.init({environment})",
            f"p = toft.pipeline.Pipeline({literal(name)})",
        ),
        _text("## 1. The source", *_told_of_binds(source.binds)),
        _code(source.code()),
        _text(
            "## 2. The steps",
            "What happens to the rows on the way. Change the lines, take them out, or add your "
            "own. `trim()` takes the spaces off both ends of each text.",
        ),
        _code(STEPS),
        _text(
            "## 3. The rules and the table",
            "This rule warns when there are no rows. Take `\"level\": \"warn\"` out of it, and no "
            "rows stop the run before anything is written.",
            f"{_of_table(table, there)} This cell only says where the rows go: nothing is written "
            "until the pipeline runs.",
        ),
        _code(RULES, f'rows.write({literal(table)}, mode="append")'),
        _text(
            "The dry run reads the first rows of the source, takes them through every step and "
            "writes nothing.",
            *(["Give each value here too, to see rows."] if given else []),
        ),
        _code(f"p.dry_run({given})"),
        _text(
            "## 4. Keep it",
            "Run this cell when the dry run looks right. It saves the pipeline, or a new revision "
            "of it, and runs nothing. "
            f"{_starts_it(name, source.binds)} starts it, and so does the Pipelines screen: that "
            f"writes to {as_code(table)}.",
            f"If a pipeline called {as_code(name)} was saved after this notebook was made, this "
            "cell adds a revision to that one. "
            f"{as_code(f'toft.pipeline.show(name={literal(name)})')} shows its revisions.",
        ),
        _code("p.save()"),
    ]  # fmt: skip


def _what(source: Source, table: str) -> str:
    return (
        f"Reads {source.said()} and writes {as_code(table)}. Run the cells one by one with "
        "Shift+Enter. The last one keeps the pipeline."
    )


def _told_of_production(source: Source) -> list[str]:
    if not isinstance(source, QuerySource) or not source.production:
        return []
    return [
        f"**This is production.** The profile {as_code(source.profile)} is of `{PRODUCTION}`, so "
        f"the first cell opens a `{PRODUCTION}` session, and the dry run reads the production "
        "database."
    ]


def _told_of_binds(binds: Sequence[str]) -> list[str]:
    if not binds:
        return []
    names = ", ".join(as_code(one) for one in binds)
    return [
        f"The query asks for {names}. A value written here is kept with the pipeline; one that is "
        "`None` is given as it runs."
    ]


def _of_table(table: str, there: bool) -> str:
    if there:
        return (
            f"{as_code(table)} is there already, and a run adds its rows to it: change `mode` for "
            "another way."
        )
    return f"{as_code(table)} is new: the first run makes it, with the columns of the rows."


def _starts_it(name: str, binds: Sequence[str]) -> str:
    """The real run, with a place for each value. One that is called as a word of Python's own
    (`from`) or as the permission `run` takes can't be named as the others are."""
    if _A_PERMISSION in binds:
        values = "{" + ", ".join(f"{literal(one)}: ..." for one in binds) + "}"
        return as_code(f"toft.pipeline.run(name={literal(name)}, vars={values})")
    plain = [f"{one}=..." for one in binds if not keyword.iskeyword(one)]
    words = [f"{literal(one)}: ..." for one in binds if keyword.iskeyword(one)]
    given = [*plain, *(["**{" + ", ".join(words) + "}"] if words else [])]
    return as_code(f"p.run({', '.join(given)})")


def _text(*paragraphs: str) -> dict[str, str]:
    return {"text": "\n\n".join(paragraphs)}


def _code(*lines: str) -> dict[str, str]:
    return {"code": "\n".join(lines)}


def literal(value: Any) -> str:
    """`value` as Python writes it, a text in double quotes as the rest of the code is."""
    if isinstance(value, dict):
        return "{" + ", ".join(f"{literal(k)}: {literal(v)}" for k, v in value.items()) + "}"
    said = repr(value)
    return f'"{said[1:-1]}"' if said[0] == "'" and '"' not in value else said


def as_code(text: str) -> str:
    """`text` as code in Markdown, whatever is in it: fenced by more backticks than it holds."""
    fence = "`" * (max(map(len, re.findall("`+", text)), default=0) + 1)
    pad = " " if text[:1] == "`" or text[-1:] == "`" else ""
    return f"{fence}{pad}{text}{pad}{fence}"
