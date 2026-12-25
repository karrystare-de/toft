"""The steps for JSON held in a text column: `json_flatten` and `json_explode`.

DuckDB reads the JSON, and what it takes without a word is looked for here:

- **Text that is no JSON** would fail the whole step, with the text in the error. Only what is JSON
  is given to a function that reads it; the rest is null, and counted (`Unread`).
- **A number with a fraction or an exponent** is a DOUBLE to it, which drops the digits past some
  15. A long one is put in quotes first, so it is read as the text it is written as (`_Json`).
- **A key that an object has twice:** DuckDB takes the first, other readers the last. Neither is
  taken here, and it is counted.

Values are texts, as `json_get` of an expression gives them.

Light: no driver."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from toft.core.dsl import Compiled
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.redact import holds_unmistakable_credential
from toft.core.sql import TEXTS, ident, literal
from toft_pipeline._common import bad_args
from toft_pipeline.ops import Columns, Input, Reading, Unread
from toft_pipeline.steps.shared import (
    free_name,
    is_column_name,
    made,
    named,
    refuse_unknown,
    same_columns,
    several,
    sql_op,
)
from toft_pipeline.steps.types import ONLY_NULLS, said

# From the whole text down: a key of an object, or a place in a list
type _Path = tuple[str | int, ...]

_MOST_PARTS = 100  # of a path
_BOM = 0xFEFF  # some programs begin a file with it; JSON has none

# A text in JSON, and the numbers a DOUBLE may not hold: those of 16 digits and more, and those with
# an exponent that is past its range
_TEXT = r'"(?:[^"\\]|\\.)*"'
_LONG = r"-?[0-9.]{16,}(?:[eE][-+]?[0-9]+)?|-?[0-9.]+[eE][-+]?[0-9]{3,}"
_MAY_BE_LONG = r"[0-9.]{16}|[0-9][eE][-+]?[0-9]{3}"
_CUT = "chr(1)"  # in no JSON: a control character is written `\u0001` there
_MARK = "toft:"  # after that character, what a long number in quotes begins with


class _Json:
    """The JSON in a text column of `rows`, as a SELECT reads it. `source` is `rows` with two
    more columns, which are null when the text is no JSON: `text`, and `exact`, in which a function
    of DuckDB loses no digit."""

    def __init__(self, rows: Input, column: str) -> None:
        held = rows.columns[column]
        if held not in TEXTS and held != ONLY_NULLS:
            raise bad_args(
                f"`column` holds {said(held)}, and this step reads JSON from text",
                "Write a list or a struct as JSON in an `add` step before this one: to_json(tags).",
            )
        self.rows, self.column = rows, ident(column)
        self.text = ident(free_name("_text", rows))
        self.item = ident(free_name("_item", rows))  # what a lambda calls one
        self.exact = ident(free_name("_exact", rows))
        text = f"ltrim(CAST({self.column} AS VARCHAR), chr({_BOM}))"
        self.source = (
            f"(SELECT *, {self._marked()} AS {self.exact} FROM "
            f"(SELECT *, CASE WHEN json_valid({text}) THEN {text} END AS {self.text} "
            f"FROM {rows.view}))"
        )

    def _marked(self) -> str:
        """The text with each long number in it in quotes, marked. The texts in it are gone over as
        wholes, so a number in one is left as it is."""
        cut = (
            f"regexp_replace({self.text}, {literal(f'({_TEXT})|({_LONG})')}, "
            rf"'\1' || {_CUT} || '\2' || {_CUT}, 'g')"
        )
        numbers = f"replace({cut}, {_CUT} || {_CUT}, '')"  # a text has both behind it
        quoted = (
            f"regexp_replace({numbers}, {_CUT} || '([^' || {_CUT} || ']*)' || {_CUT}, "
            rf"""'"\\u0001{_MARK}\1"', 'g')"""
        )
        return (
            f"CASE WHEN regexp_matches({self.text}, {literal(_MAY_BE_LONG)}) THEN {quoted} "
            f"ELSE {self.text} END"
        )

    def unmarked(self, values: str) -> str:
        """The list of texts `values`, which come out of `exact`, with no mark left in them."""
        item, mark = self.item, f"{_CUT} || '{_MARK}'"
        inside = rf"""'"\\u0001{_MARK}([^"]*)"'"""
        return (
            f"list_transform({values}, lambda {item}: "
            f"CASE WHEN starts_with({item}, {mark}) THEN substr({item}, {len(_MARK) + 2}) "
            rf"""WHEN contains({item}, '"\u0001{_MARK}') """
            rf"THEN regexp_replace({item}, {inside}, '\1', 'g') ELSE {item} END)"
        )

    def twice(self, path: _Path) -> str:
        """Whether a key of `path` is there twice, where it is looked for."""
        keys = [n for n, part in enumerate(path) if isinstance(part, str)]
        if not keys:
            return "false"
        held = f"json_keys({self.text}, {_paths([path[:n] for n in keys])})"
        tests = (
            f"len(list_filter({held}[{at}], lambda {self.item}: "
            f"{self.item} = {literal(str(path[n]))})) > 1"
            for at, n in enumerate(keys, 1)
        )
        return f"coalesce({' OR '.join(tests)}, false)"

    def count(self, *tests: str) -> list[int]:
        """How many rows are true for each of `tests`, the first of all those whose text is no
        JSON."""
        assert self.rows.look is not None  # wherever a step runs, DuckDB is asked
        broken = f"{self.column} IS NOT NULL AND {self.text} IS NULL"
        counts = ", ".join(f"count(*) FILTER ({test})" for test in (broken, *tests))
        ((*found,),) = self.rows.look(f"SELECT {counts} FROM {self.source}")
        return found

    def see(self, test: str) -> str:
        """A SELECT, for a hint, of the rows that are true for `test`."""
        return f"SELECT * FROM input WHERE {test}"

    def broken(self, rows: int, null: str) -> Unread:
        """What is said of `rows` whose text is no JSON; `null` says what is null for it."""
        return Unread(
            "valid_json",
            rows,
            f"hold{'s' * (rows == 1)} text that is no JSON: {null}",
            "A `sql` step on the same rows shows them: "
            f"{self.see(f'NOT json_valid({self.column})')}.",
        )


def _paths(paths: Sequence[_Path]) -> str:
    """The list of `paths`, as DuckDB's JSON functions take it."""
    return f"[{', '.join(literal(_path(path)) for path in paths)}]"


def _path(path: _Path) -> str:
    """A path as DuckDB reads one, with each key in quotes, so that no character in it is a sign."""
    parts = (f"[{one}]" if isinstance(one, int) else f".{_quoted(one)}" for one in path)
    return f"${''.join(parts)}"


def _quoted(key: str) -> str:
    escaped = key.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


# -- json_explode -----------------------------------------------------------------------------

_PART = re.compile(
    r"""\.(?P<plain>[\w-]+) | \."(?P<quoted>(?:[^"\\\0]|\\["\\])+)" | \[(?P<place>[0-9]{1,9})\]""",
    re.VERBOSE,
)


def _read_path(path: str) -> _Path:
    """The parts of the arg `path`: keys, plain or in quotes, and places in a list."""
    parts: list[str | int] = []
    at = 1
    while path.startswith("$") and at < len(path):
        found = _PART.match(path, at)
        if found is None or len(parts) == _MOST_PARTS:
            break
        at = found.end()
        if found["place"] is not None:
            parts.append(int(found["place"]))
        else:
            parts.append(found["plain"] or re.sub(r"\\(.)", r"\1", found["quoted"]))
    if not path.startswith("$") or at < len(path):
        raise bad_args(
            "`path` is no path to one list",
            "Write it from the whole text, `$`, down: $.items, $.data.items, $.pages[0].items. A "
            "key with another character than letters, digits, _ and - goes in quotes: "
            '$."order lines". For the lists in each element of a list, use this step twice.',
        )
    return tuple(parts)


@dataclass(frozen=True, kw_only=True)
class JsonExplodeArgs(Params):
    """Make a row of each element of a list in a column's JSON, in the list's order, with the other
    columns repeated. The column holds the element then: a text without its quotes, an object or a
    list as JSON. A row with no list there, an empty one or broken JSON stays, with a null."""

    column: str = field(
        metadata={"help": "The text column with the JSON; it holds one element in each row then."}
    )
    path: str = field(
        metadata={
            "help": 'Where the list is, from the whole text, `$`, down: "$.items", '
            '"$.data.items", "$" for a text that is one.'
        }
    )

    def __post_init__(self) -> None:
        _ = self.parts  # it is one

    @property
    def parts(self) -> _Path:
        """The keys, and places in a list, on the way to the list."""
        return _read_path(self.path)


def _exploded(args: JsonExplodeArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("column", args.column, inputs[0])
    return same_columns(args, inputs)


def _explode(args: JsonExplodeArgs, inputs: tuple[Input, ...]) -> Reading:
    (rows,) = inputs
    held, path = _Json(rows, args.column), args.parts
    twice, kind = held.twice(path), f"json_type({held.text}, {literal(_path(path))})"
    every = literal(f"{_path(path)}[*]")
    elements = held.unmarked(f"json_extract_string({held.exact}, {every})")
    listed = (
        f"(SELECT * REPLACE (CASE WHEN len({held.column}) > 0 THEN {held.column} ELSE [NULL] END "
        f"AS {held.column}) FROM (SELECT * REPLACE (CASE WHEN NOT {twice} THEN {elements} END "
        f"AS {held.column}) FROM {held.source}))"
    )
    columns = {name: ident(name) for name in rows.columns}
    query = several(
        Input(listed, rows.columns),
        columns | {args.column: f"unnest({held.column})"},
        f"len({held.column})",
    )
    return Reading(Compiled(query), _unlisted(held, path, twice, kind))


def _unlisted(held: _Json, path: _Path, twice: str, kind: str) -> tuple[Unread, ...]:
    """What is said of the rows with no list at `path`; `kind` is the type of what is there."""
    broken, other, two, nothing, something = held.count(
        f"NOT {twice} AND {kind} NOT IN ('ARRAY', 'NULL')",
        twice,
        f"{held.text} IS NOT NULL AND {kind} IS NULL",
        f"{kind} IS NOT NULL",
    )
    why = f"hold{'s' * (other == 1)} something else than a list at `path`: the row stays, with null"
    hint = "Take one value out with json_get(x, '$.a') in an `add` step."
    if nothing and not something:
        other, why = nothing, "with JSON, and none has anything at `path`: each stays, with a null"
        hint = "Look at the path: a key is found in its own case, and `$` is the whole text."
    return (
        held.broken(broken, "the row stays, with a null"),
        Unread("json_list", other, why, hint),
        Unread(
            "json_unique_keys",
            two,
            f"ha{'s' if two == 1 else 've'} a key of `path` twice in one object, and nothing says "
            "which of them counts: the row stays, with a null",
            "Mend it where the JSON is made, or take the first of them with json_get(x, '$.a').",
        ),
    )


# -- json_flatten -----------------------------------------------------------------------------

_MOST_DEPTH = 100
_MOST_KEYS = 1_000  # DuckDB goes through an object's keys once for each one asked for
_MOST_NAME = 1_000  # characters of a key
_WORDS = re.compile(r"[^\W\d]\w{0,60}(\.[^\W\d]\w{0,60})*")  # keys that a message may say


@dataclass(frozen=True, kw_only=True)
class JsonFlattenArgs(Params):
    """Add a column for each key of the objects in a column's JSON, in the order of their names.
    Every value is a text, a list or an object JSON; a key that a row has not is null there, and so
    is each of a row whose JSON is broken. The keys are those the rows hold: other rows may give
    other columns."""

    column: str = field(metadata={"help": "The text column with the JSON; it stays."})
    prefix: str | None = field(
        default=None,
        metadata={"help": 'What each new column\'s name begins with, such as "body_".'},
    )
    depth: int = field(
        default=1,
        metadata={
            "help": "How many levels of objects become columns: at 2, the keys of an object in the "
            "object too, as `customer.id`."
        },
    )

    def __post_init__(self) -> None:
        if not 1 <= self.depth <= _MOST_DEPTH:
            raise bad_args(
                f"`depth` is not from 1 to {_MOST_DEPTH}",
                "1 makes columns of the object's own keys, 2 of those in its objects too.",
            )
        if self.prefix and not is_column_name(f"{self.prefix}x"):
            raise bad_args(
                "`prefix`: no column's name can begin so", "Leave out the NUL and half characters."
            )


def _flattened(args: JsonFlattenArgs, inputs: tuple[Columns, ...]) -> Columns | None:
    refuse_unknown("column", args.column, inputs[0])
    return None  # the keys are in the rows


def _flatten(args: JsonFlattenArgs, inputs: tuple[Input, ...]) -> Reading:
    (rows,) = inputs
    held = _Json(rows, args.column)
    keys = _find(held, args.depth)
    twice = (
        f"coalesce(len(list_filter(json_keys({held.text}, {_paths(keys.opened)}), "
        f"lambda {held.item}: len({held.item}) <> len(list_distinct({held.item})))) > 0, false)"
    )
    broken, other, two = held.count(
        f"json_type({held.text}) NOT IN ('OBJECT', 'NULL')",
        twice,
    )
    unread = (
        held.broken(broken, "their new columns are null"),
        Unread(
            "json_object",
            other,
            f"hold{'s' * (other == 1)} JSON that is no object: their new columns are null",
            "Make rows of a list first, with a `json_explode` step.",
        ),
        Unread(
            "json_unique_keys",
            two,
            f"ha{'s' if two == 1 else 've'} a key twice in one object, and nothing says which of "
            "them counts: their new columns are null",
            "Mend it where the JSON is made, or take the first of them with json_get(x, '$.a') in "
            "an `add` step.",
        ),
    )
    return Reading(Compiled(_with_columns(held, keys, twice, args.prefix or "")), unread)


def _with_columns(held: _Json, keys: _Keys, twice: str, prefix: str) -> str:
    """The SELECT of the input's columns and, in the order of their names, one of each key."""
    columns = _names(held.rows, keys.own, prefix)
    if not columns:
        return f"SELECT * FROM {held.rows.view}"
    opened_too = set(keys.opened)
    both = {path: n for n, path in enumerate((p for p in keys.own if p in opened_too), 1)}
    values, opened = (ident(free_name(name, held.rows)) for name in ("_values", "_opened"))
    ends = [path for path in keys.own if path[-1] == ""]  # DuckDB has a path of its own to these
    at = {path: n for n, path in enumerate([p for p in keys.own if p[-1] != ""] + ends, 1)}
    found = f"json_extract_string({held.exact}, {_paths(list(at)[: len(at) - len(ends)])})"
    if ends:
        last = (f"json_extract({held.exact}, {literal(_path(path[:-1]))})" for path in ends)
        found = (
            f"list_concat({found}, [{', '.join(f"json_extract_string({x}, '/')" for x in last)}])"
        )
    inner = f"CASE WHEN NOT {twice} THEN {held.unmarked(found)} END AS {values}"
    if both:
        inner += f", json_keys({held.text}, {_paths(list(both))}) AS {opened}"

    def value(path: _Path) -> str:
        one = f"{values}[{at[path]}]"
        if path not in both:
            return one
        return f"CASE WHEN coalesce(len({opened}[{both[path]}]), 0) = 0 THEN {one} END"

    return (
        f"SELECT {named(held.rows.columns)}, "
        f"{made({name: value(path) for name, path in columns.items()})} "
        f"FROM (SELECT *, {inner} FROM {held.source})"
    )


@dataclass(frozen=True)
class _Keys:
    """The keys that the rows hold, by their paths: `opened` are the objects whose keys became
    columns, from the whole text down, and `own` are the columns. One that is in both holds
    something else in some rows, or an empty object, which the column has."""

    opened: list[_Path]
    own: list[_Path]


def _find(held: _Json, depth: int) -> _Keys:
    """Look for the keys in the rows, one level of objects after the other."""
    keys = _Keys([], [])
    places: list[_Path] = [()]
    for _ in range(depth):
        if not places:
            break
        found = _look(held, places)
        inner = []
        for place, of_place in zip(places, found, strict=True):
            names = [name for name in of_place if name is not None]
            if names or not place:
                keys.opened.append(place)
            if place and (None in of_place or not names):  # with no name it is null in every row
                keys.own.append(place)
            inner += [(*place, name) for name in names]
        # DuckDB has no path through an empty key: an object there stays JSON
        keys.own.extend(place for place in inner if place[-1] == "")
        places = [place for place in inner if place[-1] != ""]
        if len(keys.own) + len(places) > _MOST_KEYS or any(len(p[-1]) > _MOST_NAME for p in inner):
            raise _too_wide(held)
    keys.own.extend(places)
    return keys


def _look(held: _Json, places: list[_Path]) -> list[set[str | None]]:
    """What the rows hold at each of `places`: the keys of an object there, and None where some
    row has a value of its own, which is no null and no object with a key."""
    assert held.rows.look is not None
    paths = _paths(places)
    found = (
        "list_transform(names, lambda x, n: CASE WHEN len(x) > 0 THEN list_transform(x, "
        f"lambda name: struct_pack(n := n, name := left(name, {_MOST_NAME + 1}))) "
        "WHEN types[n] <> 'NULL' THEN [struct_pack(n := n, name := NULL::VARCHAR)] END)"
    )
    most = _MOST_KEYS + len(places) + 1  # one more is enough to refuse them
    out: list[set[str | None]] = [set() for _ in places]
    for (one_found,) in held.rows.look(
        f"SELECT DISTINCT unnest(flatten({found})) FROM (SELECT json_keys({held.text}, {paths}) AS "
        f"names, json_type({held.text}, {paths}) AS types FROM {held.source}) LIMIT {most}"
    ):
        out[one_found["n"] - 1].add(one_found["name"])
    return out


def _too_wide(held: _Json) -> HandlerError:
    return _bad_key(
        "JSON_TOO_WIDE",
        f"the JSON in `column` has over {_MOST_KEYS:,} keys, or a key of over {_MOST_NAME:,} "
        "characters: they are more like values than like columns' names",
        "Make rows of them in a `sql` step: SELECT input.*, one.key, one.value FROM input, "
        f"json_each(input.{held.column}) AS one.",
    )


def _names(rows: Input, paths: Iterable[_Path], prefix: str) -> dict[str, _Path]:
    """The path of each new column by the column's name, in the order of the names: refused where
    one can be no column's, or is another's."""
    names = sorted((prefix + ".".join(map(str, path)), path) for path in paths)
    before = {name.casefold() for name in rows.columns}
    seen: dict[str, str] = {}
    for name, _ in names:
        if not is_column_name(name):
            raise _bad_key(
                "COLUMN_NOT_NAMED",
                "a key is empty, blank or holds a NUL: no column can be called so",
                'Set `prefix`, such as "body_", if it is empty or blank. Else take what you need '
                "of the other keys with json_get(x, '$.a') in an `add` step.",
            )
        if len(name) > _MOST_NAME:
            raise _bad_key(
                "JSON_TOO_WIDE",
                f"keys of nested objects make a name of over {_MOST_NAME:,} characters",
                "Set a smaller `depth`.",
            )
        if name.casefold() in before:
            raise _bad_key(
                "DUPLICATE_COLUMNS",
                f"a key makes a column called {_say(name)}, and there is one already",
                'Set a `prefix` that makes other names, such as "body_".',
            )
        if name.casefold() in seen:
            two = f"{_say(seen[name.casefold()])} and {_say(name)}"
            raise _bad_key(
                "DUPLICATE_COLUMNS",
                f"two keys make columns of one name, {two}",
                "Take each with json_get(x, '$.a') in an `add` step, which gives it a name; `a` "
                "and `A` are one to a lake.",
            )
        seen[name.casefold()] = name
    return dict(names)


def _say(name: str) -> str:
    """A new column's name in a message, unless it may well be a value."""
    if _WORDS.fullmatch(name) is None or holds_unmistakable_credential(name):
        return "one with other signs than letters, digits and _"
    return f"`{name}`"


def _bad_key(code: str, message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, code, message, hint)


# -- the ops ----------------------------------------------------------------------------------

sql_op("json_flatten", JsonFlattenArgs, _flattened, _flatten)
sql_op("json_explode", JsonExplodeArgs, _exploded, _explode)
