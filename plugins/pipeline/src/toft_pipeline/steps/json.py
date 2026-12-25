"""The steps for JSON held in a text column: `json_flatten` and `json_explode`.

DuckDB reads the JSON, and what it takes without a word is looked for here:

- **Text that is no JSON** would fail the whole step, with the text in the error. Only what is JSON
  is given to a function that reads it; the rest is null, and counted (`Unread`). DuckDB takes
  `NaN`, `Infinity` and a comma after the last too, which JSON has not: they count as broken.
- **A number with a fraction or an exponent** is a DOUBLE to it, which drops the digits past some
  15. A long one is put in quotes first, so it is read as the text it is written as (`_Json`).
- **A key that an object has twice:** DuckDB takes the first, other readers the last. Neither is
  taken here: the row is not read, and it is counted.

Values are texts.

Light: no driver."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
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
    refuse_clash,
    refuse_names,
    refuse_unknown,
    same_columns,
    several,
    sql_op,
)
from toft_pipeline.steps.types import ONLY_NULLS, said

# From the whole text down: a key of an object, or a place in a list
type _Path = tuple[str | int, ...]

_MOST_PARTS = 100  # of a path
_MEND = "Mend it where the JSON is made: one reader takes the first of the two, another the last."

# A text in JSON, and the numbers a DOUBLE may not hold: those of 16 digits and more, and those with
# an exponent that is past its range
_TEXT = r'"(?:[^"\\]|\\.)*"'
_LONG = r"-?[0-9.]{16,}(?:[eE][-+]?[0-9]+)?|-?[0-9.]+[eE][-+]?[0-9]{3,}"
_MAY_BE_LONG = r"[0-9.]{16}|[0-9][eE][-+]?[0-9]{3}"
# What DuckDB takes for JSON and is none, once the texts are out: NaN, Infinity, a last comma
_LAX = r"(?i)nan|inf|,\s*[\]}]"


class _Json:
    """The JSON in a text column of `rows`, as a SELECT reads it. `twice` says of a text of JSON
    whether an object that the step looks into has a key twice: from the text and from what a
    lambda may call its item. `source` is `rows` with more columns: `whole` is the text, or null
    when it is no JSON; `text` is null too when a key is there twice, so it has the rows that are
    read; `exact` is that text once more, in which a function of DuckDB loses no digit; and `mark`,
    null in a row with no long number, stands round each one there. It is the text's own MD5, and
    nobody knows how to write a text that holds its own."""

    def __init__(self, rows: Input, column: str, twice: Callable[[str, str], str]) -> None:
        held = rows.columns[column]
        if held not in TEXTS and held != ONLY_NULLS:
            raise bad_args(
                f"`column` holds {said(held)}, and this step reads JSON from text",
                "Write a list or a struct as JSON in an `add` step before this one: to_json(tags).",
            )
        self.rows, self.column = rows, ident(column)
        names = ("_whole", "_text", "_mark", "_exact", "_item")
        self.whole, self.text, self.mark, self.exact, self.item = (
            ident(free_name(name, rows)) for name in names
        )
        text = f"CAST({self.column} AS VARCHAR)"
        # A CASE, as DuckDB works out both sides of an AND for each row: it took eight times as long
        strict = (
            f"CASE WHEN regexp_matches({text}, {literal(_LAX)}) THEN NOT {_lax(text)} ELSE true END"
        )
        long = f"regexp_matches({self.text}, {literal(_MAY_BE_LONG)})"
        self.source = (
            f"(SELECT *, {self._marked()} AS {self.exact} FROM "
            f"(SELECT *, CASE WHEN {long} THEN md5({self.text}) END AS {self.mark} FROM "
            "(SELECT *, CASE WHEN NOT "
            f"{twice(self.whole, self.item)} THEN {self.whole} END AS {self.text} FROM "
            f"(SELECT *, CASE WHEN json_valid({text}) AND {strict} THEN {text} END AS {self.whole} "
            f"FROM {rows.view}))))"
        )

    def _marked(self) -> str:
        """The text with each long number in it in quotes, between two marks. The texts in it are
        gone over as wholes, so a number in one is left as it is."""
        opened, closed = f"'\"' || {self.mark}", f"{self.mark} || '\"'"
        cut = (
            f"regexp_replace({self.text}, {literal(f'({_TEXT})|({_LONG})')}, "
            rf"'\1' || {opened} || '\2' || {closed}, 'g')"
        )
        numbers = f"replace({cut}, {opened} || {closed}, '')"  # a text has both behind it
        return f"CASE WHEN {self.mark} IS NULL THEN {self.text} ELSE {numbers} END"

    def unmarked(self, values: str) -> str:
        """The list of texts `values`, which come out of `exact`, with no mark left in them."""
        item, mark = self.item, self.mark
        bare = f"replace(replace({item}, '\"' || {mark}, ''), {mark} || '\"', '')"
        return (
            f"CASE WHEN {mark} IS NULL THEN {values} ELSE "
            f"list_transform({values}, lambda {item}: replace({bare}, {mark}, '')) END"
        )

    def count(self, *tests: str) -> list[int]:
        """How many rows have a text that is no JSON, how many of those DuckDB takes for it, how
        many have a key twice, and how many are true for each of `tests`."""
        assert self.rows.look is not None  # wherever a step runs, DuckDB is asked
        broken = f"{self.column} IS NOT NULL AND {self.whole} IS NULL"
        lax = f"{broken} AND json_valid({self.column})"
        twice = f"{self.whole} IS NOT NULL AND {self.text} IS NULL"
        counts = ", ".join(f"count(*) FILTER ({test})" for test in (broken, lax, twice, *tests))
        ((*found,),) = self.rows.look(f"SELECT {counts} FROM {self.source}")
        return found

    def broken(self, rows: int, lax: int, null: str) -> Unread:
        """What is said of `rows` whose text is no JSON, `lax` of which DuckDB takes for it; `null`
        says what is null for them."""
        test = f"NOT json_valid({self.column})" + f" OR {_lax(self.column)}" * (lax > 0)
        return Unread(
            "valid_json",
            rows,
            f"with text that is no JSON: {null}",
            f"A `sql` step on the same rows shows them: SELECT * FROM input WHERE {test}.",
        )


def _paths(paths: Sequence[_Path]) -> str:
    """The list of `paths`, as DuckDB's JSON functions take it."""
    return f"[{', '.join(literal(_path(path)) for path in paths)}]"


def _lax(text: str) -> str:
    """Whether `text`, which DuckDB takes for JSON, has something that JSON has not. All of it may
    stand in a text, so each of those is a 0 first."""
    return f"regexp_matches(regexp_replace({text}, {literal(_TEXT)}, '0', 'g'), {literal(_LAX)})"


def _any_twice(objects: str, item: str) -> str:
    """Whether one of `objects`, each the list of its keys, has a key twice."""
    return (
        f"coalesce(len(list_filter({objects}, lambda {item}: "
        f"len({item}) <> len(list_distinct({item})))) > 0, false)"
    )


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


def _read_path(path: str) -> _Path | None:
    """The parts of `path`: keys, plain or in quotes, and places in a list. None if it is none."""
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
        return None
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
        parts = _read_path(self.path)
        if parts is None:
            raise bad_args(
                "`path` is no path to one list",
                "Write it from the whole text, `$`, down: $.items, $.data.items, "
                "$.pages[0].items. A key with another character than letters, digits, _ and - "
                'goes in quotes: $."order lines". For the lists in each element of a list, use '
                "this step twice.",
            )
        return parts


def _exploded(args: JsonExplodeArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("column", args.column, inputs[0])
    return same_columns(args, inputs)


def _explode(args: JsonExplodeArgs, inputs: tuple[Input, ...]) -> Reading:
    (rows,) = inputs
    path = args.parts
    held = _Json(rows, args.column, lambda text, item: _twice_on(path, text, item))
    kind = f"json_type({held.text}, {literal(_path(path))})"
    every = literal(f"{_path(path)}[*]")
    elements = held.unmarked(f"json_extract_string({held.exact}, {every})")
    listed = (
        f"(SELECT * REPLACE (CASE WHEN len({held.column}) > 0 THEN {held.column} ELSE [NULL] END "
        f"AS {held.column}) FROM (SELECT * REPLACE ({elements} "
        f"AS {held.column}) FROM {held.source}))"
    )
    columns = {name: ident(name) for name in rows.columns}
    query = several(
        Input(listed, rows.columns),
        columns | {args.column: f"unnest({held.column})"},
        f"len({held.column})",
    )
    return Reading(Compiled(query), _unlisted(held, kind))


def _twice_on(path: _Path, text: str, item: str) -> str:
    """Whether a key of `path` is twice in the object that it is looked for in."""
    keys = [n for n, part in enumerate(path) if isinstance(part, str)]
    if not keys:
        return "false"
    held = f"json_keys({text}, {_paths([path[:n] for n in keys])})"
    tests = (
        f"len(list_filter({held}[{at}], lambda {item}: {item} = {literal(str(path[n]))})) > 1"
        for at, n in enumerate(keys, 1)
    )
    return f"coalesce({' OR '.join(tests)}, false)"


def _unlisted(held: _Json, kind: str) -> tuple[Unread, ...]:
    """What is said of the rows with no list at the path; `kind` is the type of what is there."""
    broken, lax, two, other, nothing, something = held.count(
        f"{kind} NOT IN ('ARRAY', 'NULL')",
        f"{held.text} IS NOT NULL AND {kind} IS NULL",
        f"{kind} IS NOT NULL",
    )
    null = "each stays, with a null"
    why = f"with something else than a list at `path`: {null}"
    hint = 'Take one value out with a `json_flatten` step, as with keys=["total"].'
    if nothing and not something:
        other, why = nothing, f"with JSON, and none has anything at `path`: {null}"
        hint = "Look at the path: a key is found in its own case, and `$` is the whole text."
    return (
        held.broken(broken, lax, null),
        Unread("json_list", other, why, hint),
        Unread(
            "json_unique_keys",
            two,
            "with a key of `path` twice in one object, and nothing says which of them counts: "
            f"{null}",
            _MEND,
        ),
    )


# -- json_flatten -----------------------------------------------------------------------------

_MOST_DEPTH = 100
_MOST_KEYS = 1_000  # DuckDB goes through an object's keys once for each one asked for
_MOST_NAME = 1_000  # characters of a key
_ANOTHER_PREFIX = 'Set a `prefix` that makes other names, such as "body_".'
_WORDS = re.compile(r"[^\W\d]\w{0,60}(\.[^\W\d]\w{0,60})*")  # keys that a message may say


@dataclass(frozen=True, kw_only=True)
class JsonFlattenArgs(Params):
    """Add a column for each key of the objects in a column's JSON, in the order of their names.
    Every value is a text, a list or an object JSON; a key that a row has not is null there, and so
    is each of a row whose JSON is broken. The keys are those the rows hold, so other rows may give
    other columns: name them in `keys` for the same ones each time."""

    column: str = field(metadata={"help": "The text column with the JSON; it stays."})
    prefix: str | None = field(
        default=None,
        metadata={"help": 'What each new column\'s name begins with, such as "body_".'},
    )
    depth: int = field(
        default=1,
        metadata={
            "help": "How many levels of objects become columns: at 2, the keys of an object in the "
            "object too, as `customer.id`. It goes with no `keys`."
        },
    )
    keys: list[str] | None = field(
        default=None,
        metadata={
            "help": 'The keys to make columns of, in this order, and no others: "no", '
            '"customer.id" for one in an object, and \'"a.b"\', in quotes, for one with another '
            "character than letters, digits, _ and -."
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
        if self.keys is not None:
            self._refuse_keys(self.keys)

    def _refuse_keys(self, keys: list[str]) -> None:
        if not keys:
            raise bad_args(
                "`keys` names no key", "Name at least one, or leave it out to take every key."
            )
        if len(keys) > _MOST_KEYS:
            raise bad_args(
                f"`keys` has over {_MOST_KEYS:,} entries", "Take them in two steps, one part each."
            )
        if self.depth != 1:
            raise bad_args(
                "`depth` goes with no `keys`",
                "Leave it out: a key says itself how deep it is, as customer.id does.",
            )
        for n, path in enumerate(map(_read_key, keys), 1):
            if path is None:
                raise bad_args(
                    f"`keys`, entry {n} is no key",
                    "Write no, or customer.id for a key in an object. One with another character "
                    "than letters, digits, _ and - goes in double quotes: '\"a.b\"', "
                    "'customer.\"home town\"'. For what is in a list, use a `json_explode` step.",
                )
            if len(self.name(path)) > _MOST_NAME:
                raise bad_args(
                    f"`keys`, entry {n}: the column's name has over {_MOST_NAME:,} characters",
                    "Set a shorter `prefix`, or leave the key out.",
                )
        refuse_names("keys", map(self.name, self.paths), keys=False)

    @property
    def paths(self) -> list[_Path]:
        """Where the `keys` are, in their order."""
        return [path for path in map(_read_key, self.keys or ()) if path is not None]

    def name(self, path: _Path) -> str:
        """What the column of the key at `path` is called."""
        return (self.prefix or "") + ".".join(map(str, path))


def _read_key(key: str) -> _Path | None:
    """The path of an entry of `keys`, which is written as `path` of `json_explode` is, without the
    `$.` before it. None for what is no key, a place in a list too."""
    path = _read_path(f"$.{key}")
    return None if path is None or any(isinstance(part, int) for part in path) else path


def _flattened(args: JsonFlattenArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("column", args.column, inputs[0])
    if args.keys is None or inputs[0] is None:
        return None  # the keys are in the rows, or nobody knows the other columns
    names = [args.name(path) for path in args.paths]
    for n, name in enumerate(names, 1):
        refuse_clash(f"`keys`, entry {n}", name, inputs[0], _ANOTHER_PREFIX)
    return inputs[0] | set(names)


def _flatten(args: JsonFlattenArgs, inputs: tuple[Input, ...]) -> Reading:
    (rows,) = inputs
    if args.keys is None:
        held = _Json(rows, args.column, lambda text, item: _twice_within(args.depth, text, item))
        keys = _find(held, args.depth)
        names = _names(rows, keys.own, args)
    else:
        over = _paths(sorted({path[:n] for path in args.paths for n in range(len(path))}))
        held = _Json(
            rows, args.column, lambda text, item: _any_twice(f"json_keys({text}, {over})", item)
        )
        keys = _Keys(set(), args.paths)
        names = {args.name(path): path for path in args.paths}
    broken, lax, two, other = held.count(f"json_type({held.text}) NOT IN ('OBJECT', 'NULL')")
    null = "null in the new columns"
    unread = (
        held.broken(broken, lax, null),
        Unread(
            "json_object",
            other,
            f"with JSON that is no object: {null}",
            "Make rows of a list first, with a `json_explode` step.",
        ),
        Unread(
            "json_unique_keys",
            two,
            f"with a key twice in one object, and nothing says which of them counts: {null}",
            _MEND,
        ),
    )
    return Reading(Compiled(_with_columns(held, keys, names)), unread)


def _twice_within(depth: int, text: str, item: str) -> str:
    """Whether an object in the first `depth` levels has a key twice. A row in which one has is
    known by that alone, before its keys are looked at: they are no columns."""
    tests = [f"WHEN {_any_twice(f'[json_keys({text})]', item)} THEN true"]
    for level in range(1, depth):
        objects = f"json_keys({text}, '${'.*' * level}')"
        tests.append(f"WHEN len(flatten({objects})) = 0 THEN false")  # most texts end soon
        tests.append(f"WHEN {_any_twice(objects, item)} THEN true")
    return f"CASE {' '.join(tests)} ELSE false END"


def _with_columns(held: _Json, keys: _Keys, columns: dict[str, _Path]) -> str:
    """The SELECT of the input's columns and of `columns`, each a key's path by its name."""
    if not columns:
        return f"SELECT * FROM {held.rows.view}"
    both = {path: n for n, path in enumerate((p for p in keys.own if p in keys.opened), 1)}
    values, opened = (ident(free_name(name, held.rows)) for name in ("_values", "_opened"))
    ends = [path for path in keys.own if path[-1] == ""]  # DuckDB has a path of its own to these
    at = {path: n for n, path in enumerate([p for p in keys.own if p[-1] != ""] + ends, 1)}
    found = f"json_extract_string({held.exact}, {_paths(list(at)[: len(at) - len(ends)])})"
    if ends:
        last = (f"json_extract({held.exact}, {literal(_path(path[:-1]))})" for path in ends)
        found = (
            f"list_concat({found}, [{', '.join(f"json_extract_string({x}, '/')" for x in last)}])"
        )
    inner = f"{held.unmarked(found)} AS {values}"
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
    columns, and `own` are the columns. One that is in both holds something else in some rows, or an
    empty object, which the column has."""

    opened: set[_Path]
    own: list[_Path]


def _find(held: _Json, depth: int) -> _Keys:
    """Look for the keys in the rows, one level of objects after the other."""
    keys = _Keys(set(), [])
    places: list[_Path] = [()]
    for _ in range(depth):
        if not places:
            break
        found = _look(held, places)
        inner = []
        for place, of_place in zip(places, found, strict=True):
            names = [name for name in of_place if name is not None]
            if names:
                keys.opened.add(place)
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
        'Name those you need, as in keys=["no", "customer.id"], or make rows of them all in a '
        f"`sql` step: SELECT input.*, one.key, one.value FROM input, json_each(CASE WHEN "
        f"json_valid({held.column}) THEN {held.column} END) AS one.",
    )


def _names(rows: Input, paths: Iterable[_Path], args: JsonFlattenArgs) -> dict[str, _Path]:
    """The path of each new column by the column's name, in the order of the names: refused where
    one can be no column's, or is another's."""
    names = sorted((args.name(path), path) for path in paths)
    before = {name.casefold() for name in rows.columns}
    seen: dict[str, str] = {}
    for name, _ in names:
        if not is_column_name(name):
            raise _bad_key(
                "COLUMN_NOT_NAMED",
                "a key is empty, blank or holds a NUL: no column can be called so",
                'Set `prefix`, such as "body_", if it is empty or blank. Else name the keys you '
                'need, as in keys=["no", "customer.id"].',
            )
        if len(name) > _MOST_NAME:
            alone = len(name) - len(args.prefix or "") <= _MOST_NAME
            raise _bad_key(
                "JSON_TOO_WIDE",
                f"{'a key and the `prefix`' if alone else 'keys of nested objects'} make a name of "
                f"over {_MOST_NAME:,} characters",
                "Set a shorter `prefix`." if alone else "Set a smaller `depth`.",
            )
        if name.casefold() in before:
            raise _bad_key(
                "DUPLICATE_COLUMNS",
                f"a key makes a column called {_say(name)}, and there is one already",
                _ANOTHER_PREFIX,
            )
        if name.casefold() in seen:
            two = f"{_say(seen[name.casefold()])} and {_say(name)}"
            raise _bad_key(
                "DUPLICATE_COLUMNS",
                f"two keys make columns of one name, {two}",
                'Name the keys you need, as in keys=["a"]. A second step can take the other with '
                "another `prefix`: `a` and `A` are one to a lake.",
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
