"""Params: the typed, keyword-only input of every operation, how raw input becomes them, and
what run history keeps of them."""

from __future__ import annotations

import dataclasses
import functools
import inspect
import json
import math
import re
import types
import typing
from collections import Counter
from collections.abc import Callable, Container, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

from toft.core.config import (
    Config,
    as_declared,
    field_choices,
    field_default,
    field_types,
    fix_hint,
    is_choice,
    is_union,
    matches_type,
    mismatch,
    required,
    type_text,
    union_members,
)
from toft.core.days import IN_PATH, TODAY, date_word, run_day
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.paths import home_hidden
from toft.core.redact import REDACTED, is_secret_name, redact
from toft.core.scoped_paths import Outside, OutsidePath, OutsidePlacement, scope_path
from toft.core.shell import quotes_lost

# CLI numbers are ASCII: int() and float() would also take `١`, `1_000` and spaces.
_INT_TEXT = re.compile(r"[+-]?[0-9]+")
_FLOAT_TEXT = re.compile(r"[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][+-]?[0-9]+)?")
_TRUE = {"true", "yes", "1"}
_FALSE = {"false", "no", "0"}
# Fields whose values are bound into a statement: never recorded.
BIND_FIELDS = ("binds", "values")

# The types a params field may have: what the CLI, the facade and run history all handle.
_SCALARS = (str, int, float, bool, type(None))
_CONTAINERS = (list, tuple, Sequence, dict, Mapping)
TYPES_TEXT = (
    "str, int, float, bool, None, a Literal or a StrEnum, a Sequence or Mapping of those "
    "(their items may "
    "be Any), a Config, or an OutsidePath (only the operations the architecture checker "
    "lists take one)"
)
# The CLI's global flags (`--json`, `--tenant`, ...). A public field may share one of these
# names only if it is an option block: the CLI spells it --<name>-opts (FileSource.json).
GLOBAL_FLAG_NAMES = ("json", "tenant", "environment", "help", "version")
# The most lists, tuples, sets, mappings and configs a param's value nests, one inside another.
# What reads a value walks it a Python frame or two a level (its secrets, what run history
# keeps, a ticket's JSON), and Python stops at 1000 frames, fewer in a deep stack (a child
# call, a notebook's kernel): `parse` refuses a deeper value before anything walks it.
MAX_NESTING = 100
_TOO_DEEP = f"lists or mappings nested deeper than {MAX_NESTING}"
_HOLDERS = (Config, Mapping, list, tuple, set, frozenset)
_NOTHING: tuple[Any, ...] = ([], (), {}, set())  # an empty list, tuple, mapping or set
_LEAVES = frozenset(_SCALARS)  # by exact type: a much cheaper test than against Mapping


@dataclass(frozen=True, kw_only=True)
class Params:
    """Frozen base for operation params. Field metadata keys: help, secret (never recorded),
    unrecorded (run history keeps how many items the field holds, never the items: a batch's
    names, or a text's length), bound (beside unrecorded: values the caller gives by name, one
    or a list under each, bound into what the call runs, so what each holds is redacted wherever
    a run writes it, and a date, a time or a decimal crosses to a runtime as one), day_words (beside
    bound: a value may be a date word, `@yesterday`, which is no secret, so it is kept; it names the
    field that has the day such words count from, which a call with a word that is given none gets,
    `on_day`), day_always (of that field: a call without a word gets it too, as what it names may
    have some: a pipeline's document; its handler says when none had, `Planner.day_unused`),
    complete (what the shell completes: "profile", "scope", "operation"), offers (beside complete:
    the type that has only those the call can take, as the documents in the trash are what one that
    brings a document back takes), internal (child dispatch
    only), positional, ask (the CLI asks for the optional field in a terminal when it is not given,
    hidden when it is secret; Enter leaves it out), confirm (a terminal asks for the value twice and
    compares, as for a passphrase whose typo can't be undone), names_only (a mapping whose names run
    history keeps, never its values, and only what looks like a name: a profile's settings, which a
    person types and may put a secret in by mistake), bound_keys (keys, at any depth of the field's
    mappings, whose values are bound into a query: run history keeps how many items each
    holds, `<3 values>`, and every other key as given: a quality rule's values and bounds),
    params_of (the field holds the params of the operation another field names), outside (an
    `OutsidePath` field's `Outside`: a folder or a file, written or only read), rest (a
    positional list of the words an operation passes on to a tool, kept as given: the CLI gives
    it every word after `--`, options too) and was (a flag the field replaced, or that people
    expect, and what to type now: `{"--overwrite": "--if-exists overwrite"}`, which the CLI
    names when it is given) and ask_after (the codes of the refusals the field answers when it
    is left out: a terminal shows the refusal, then asks for the field once) and mends (the codes
    of other refusals that a value of this field puts right: a form shows them on it). ask_unless
    names the fields that stand in for an `ask` field: it is not asked when one of them is given
    (a lake table, when an SQL query is). asks_first names the field's values that lose
    something, each with what is lost, in a sentence (`{"overwrite": "The file ..."}`): the
    console asks before it runs a call that gives one (`Handler.asks_first`). deletes_for_good names
    those of them that delete for good: the command line asks a person too. piped: a text the
    CLI reads from stdin, all of it and exactly, when it is given as `-` (a document's).
    asked_by: the read that says what a terminal asks for the field, by what is typed already
    (`AskedBy`: a new profile's settings, by its platform).
    revision_of names the field whose thing this one gives a revision of (`rev` of `name`), or
    another mark that only one level's has, and is_id, beside it, that this one is the thing's id:
    it says which one is meant, whatever that is called by now, and never gets old. So a call made
    again keeps it, and is refused when another thing has the name; and two calls are of the same
    thing when they have the same one, and of two when they have two (`toft.core.kept.id_of`).
    as_seen marks one that says only what its caller saw, so that nothing else runs in its place
    (a pipeline's latest revision): it is no part of what was asked for, so the same call may have
    another one the next time, and a call made again has none (`toft.core.kept`). Not one that a
    change is refused by: made again, it would undo what came in between. only_how marks one that
    says only how the caller is given what it asked for (how many rows at a time): with another one
    it is the same call, and one made again keeps it. And
    lookups says that a text in the field may read a lookup, as `{{lookup:NAME}}`, and makes that
    the call makes the thing it names when there is none (a lake table that rows are written to):
    with `complete`, they say what a call names (`toft.dispatch.given_names`).

    A params object's repr is what run history keeps of it (`sanitize`): a secret is never
    shown, in a log, a traceback or a notebook."""

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        # before @dataclass runs on the subclass: it keeps a __repr__ the class already has
        if "__repr__" not in cls.__dict__:
            cls.__repr__ = Params.__repr__  # type: ignore[method-assign]

    def __repr__(self) -> str:
        kept = sanitize(self)
        shown = ", ".join(f"{f.name}={kept[f.name]!r}" for f in dataclasses.fields(self) if f.repr)
        return f"{type(self).__qualname__}({shown})"


@dataclass(frozen=True)
class AskedBy:
    """The hidden read that says what a terminal asks for a field (metadata `asked_by`), by what is
    typed so far of the params in `given`: what a new profile needs, say, by its platform.

    Its report has `asks`, by field: None (nothing), what the terminal says it is (`help`, and
    `required` when an optional one is needed by what there is now), or, for a field of KEY=VALUE,
    each key (`name`, `help`, `required`, and `number`: whether it is a whole number or a text;
    None: what is typed is read as after the flag); and `also`, by field, the keys that are named
    and not asked for. When it is refused nothing more is asked, as the call is refused too; when
    that comes with an answer, the answer is asked for again."""

    operation: str
    given: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class FieldInfo:
    """One public field of a params class, as the CLI, the facade and completion see it."""

    name: str
    type: Any
    required: bool
    default: Any
    help: str
    choices: tuple[Any, ...] | None
    secret: bool
    complete: str | None
    ask: bool
    confirm: bool
    positional: bool
    params_of: str | None = None
    ask_unless: tuple[str, ...] = ()  # an `ask` field is not asked when one of these is given
    # a positional list of the words an operation passes on to a tool, kept as given: the
    # CLI gives it every word after `--`, options too (`toft storage test SCOPE -- -k name`)
    rest: bool = False
    # flags the operation once took (or people expect) and what to type now, which the CLI
    # names when one is given: (("--overwrite", "--if-exists overwrite"),)
    was: tuple[tuple[str, str], ...] = ()
    # the codes of refusals the field answers when it is left out: a terminal shows the
    # refusal, then asks for it once (files' `format`, for FORMAT_REQUIRED)
    ask_after: tuple[str, ...] = ()
    # the codes of other refusals a value of the field puts right: a form shows them on it (a
    # secret typed in a profile's settings goes to its `secret`)
    mends: tuple[str, ...] = ()
    # the values that lose something, each with what: a form asks before it runs one
    asks_first: tuple[tuple[Any, str], ...] = ()
    # those of them that delete for good, which a typed command asks about as well
    deletes_for_good: tuple[Any, ...] = ()
    # of a `params_of` field that names no operation but a call kept earlier (a run, a preset):
    # the operation that says what was kept of it, its operation and its params (`runs.kept`)
    kept_by: str | None = None
    # a `params_of` field that keeps a call for later: one that history keeps no value of
    # (`toft.core.kept.given_again`) may be left out, though the call needs it
    for_later: bool = False
    piped: bool = False  # a text the CLI reads from stdin, whole, when it is given as `-`
    # its flag's name in the CLI, when that is not its own: `--var K=V` gives one of `vars`
    flag: str | None = None
    revision_of: str | None = None  # the field whose thing it gives a revision or the id of
    lookups: bool = False  # a text in it may read a lookup, as `{{lookup:NAME}}`
    makes: bool = False  # the call makes what it names, when there is none
    # which of them are listed for it, when the call can't take each: those in the trash, say
    offers: str | None = None
    asked_by: AskedBy | None = None

    @property
    def cli_name(self) -> str:
        """What the CLI calls it, before it is spelled as a flag: `as_` is a Python keyword."""
        return self.flag or self.name.rstrip("_")

    @property
    def listed(self) -> str | None:
        """The type whose names a terminal, Tab and a form list for it."""
        return self.offers or self.complete


def describe(cls: type[Params]) -> list[FieldInfo]:
    """Public fields in declaration order (internal fields are hidden)."""
    hints = _types(cls)
    out = []
    for f in dataclasses.fields(cls):
        if f.metadata.get("internal"):
            continue
        ann = hints[f.name]
        default = None if required(f) else field_default(f)
        out.append(
            FieldInfo(
                name=f.name,
                type=ann,
                required=required(f),
                default=default,
                help=f.metadata.get("help", ""),
                choices=field_choices(ann),
                secret=bool(f.metadata.get("secret")),
                complete=f.metadata.get("complete"),
                ask=bool(f.metadata.get("ask")),
                confirm=bool(f.metadata.get("confirm")),
                positional=bool(f.metadata.get("positional")),
                params_of=f.metadata.get("params_of"),
                ask_unless=tuple(f.metadata.get("ask_unless", ())),
                rest=bool(f.metadata.get("rest")),
                was=tuple(f.metadata.get("was", {}).items()),
                ask_after=tuple(f.metadata.get("ask_after", ())),
                mends=tuple(f.metadata.get("mends", ())),
                asks_first=tuple(f.metadata.get("asks_first", {}).items()),
                deletes_for_good=tuple(f.metadata.get("deletes_for_good", ())),
                kept_by=f.metadata.get("kept_by"),
                for_later=bool(f.metadata.get("for_later")),
                piped=bool(f.metadata.get("piped")),
                flag=f.metadata.get("flag"),
                revision_of=f.metadata.get("revision_of"),
                lookups=bool(f.metadata.get("lookups")),
                makes=bool(f.metadata.get("makes")),
                offers=f.metadata.get("offers"),
                asked_by=f.metadata.get("asked_by"),
            )
        )
    return out


def parameters(
    fields: Iterable[FieldInfo], kind: Any = inspect.Parameter.KEYWORD_ONLY
) -> list[inspect.Parameter]:
    """`fields` as the parameters of a method made from them, each with its type and default:
    a facade's method, or a pipeline's step."""
    empty = inspect.Parameter.empty
    return [
        inspect.Parameter(
            f.name, kind, default=empty if f.required else f.default, annotation=f.type
        )
        for f in fields
    ]


def help_lines(fields: Iterable[FieldInfo]) -> list[str]:
    """A line for each of `fields`, for the docstring of a method made from them."""
    return [
        f"    {f.name}: {f.help or '-'}" + ("" if f.required else f" (default: {f.default!r})")
        for f in fields
    ]


@functools.cache
def _types(cls: type[Params]) -> dict[str, Any]:
    """Each field's annotation, once every one is a type params may have."""
    hints = field_types(cls)
    for f in dataclasses.fields(cls):
        if not _allowed(hints[f.name]):
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "PARAMS_TYPE_UNSUPPORTED",
                f"{cls.__name__}.{f.name}: {type_text(hints[f.name])} is not a params type",
                hint=f"Use {TYPES_TEXT}.",
            )
    return hints


def _allowed(annotation: Any, *, item: bool = False) -> bool:
    if annotation in _SCALARS or annotation is OutsidePath or (item and annotation is Any):
        return True
    if isinstance(annotation, type) and issubclass(annotation, Config):
        return True
    origin, args = typing.get_origin(annotation), typing.get_args(annotation)
    if origin is Literal or is_choice(annotation):
        return True
    if is_union(annotation):
        return all(_allowed(a, item=item) for a in args)
    if (origin or annotation) in _CONTAINERS:
        return all(a is Ellipsis or _allowed(a, item=True) for a in args)
    return False


def is_option_block(annotation: Any) -> bool:
    """Whether a field holds an option block: a Config, maybe in a union (`CsvOptions | dict`)."""
    return any(isinstance(a, type) and issubclass(a, Config) for a in union_members(annotation))


def global_flag_clashes(cls: type[Params]) -> list[str]:
    """The public fields the CLI could not tell from a global flag: named like one (`tenant`,
    or `version_`, which is --version too) without being an option block."""
    return list(_global_flag_clashes(cls))


@functools.cache
def _global_flag_clashes(cls: type[Params]) -> tuple[str, ...]:
    """Kept for each class: every Dispatcher asks it of every operation as it registers it, and
    working it out each time was most of what opening a session took."""
    return tuple(
        f.name
        for f in describe(cls)
        if f.name.rstrip("_") in GLOBAL_FLAG_NAMES and not is_option_block(f.type)
    )


def _coerce(value: Any, annotation: Any) -> Any:
    """CLI text as the annotated type where one fits (`5` for an int, `yes` for a bool, `none`
    for None, a Literal's value, JSON for a list or a mapping); else the text, for
    `matches_type` to refuse. What is no text stays as it is, for it to look at too."""
    if not isinstance(value, str) or matches_type(value, annotation):
        # a match first, so `str | None` keeps the word "none" as a string
        return value
    for a in union_members(annotation):
        if a is type(None) and value.lower() in ("none", "null"):
            return None
        if typing.get_origin(a) is Literal:
            for lit in typing.get_args(a):
                if str(lit) == value:
                    return lit
        if a is bool and value.lower() in _TRUE | _FALSE:
            return value.lower() in _TRUE
        if a is int and _INT_TEXT.fullmatch(value):
            return int(value)
        if a is float and _FLOAT_TEXT.fullmatch(value) and math.isfinite(float(value)):
            return float(value)  # 1e400 is inf: it stays text, and is refused
        if _holds_several(a):
            try:
                return json.loads(value)  # a list for a tuple too: the caller reshapes it
            except ValueError:
                continue
            except RecursionError:  # JSON deeper than Python reads: refused as too deep
                raise _TooDeep from None
    return value


class _TooDeep(Exception):
    """A value nested deeper than `MAX_NESTING`, or CLI JSON too deep for Python to read:
    `parse` refuses either with the same words."""


def _taken(value: Any, annotation: Any, *, from_cli: bool) -> Any:
    """`value`, CLI words read as `annotation` when `from_cli` (`cli_value`); `_TooDeep`
    when it nests deeper than `MAX_NESTING`, before anything walks it."""
    if from_cli:
        value = cli_value(value, annotation)
    if nested_too_deep(value):
        raise _TooDeep
    return value


def nested_too_deep(value: Any) -> bool:
    """Whether `value` nests more than `MAX_NESTING` lists, tuples, sets, mappings or configs,
    one inside another. Found a level at a time, never by recursing, so a value that holds
    itself is too deep too."""
    level = [value]
    for _ in range(MAX_NESTING + 1):
        level = [v for v in level if type(v) not in _LEAVES and isinstance(v, _HOLDERS)]
        if not level:
            return False
        level = [item for v in level for item in _held(v)]
    return True


def too_deep(cls: type[Params], key: str) -> HandlerError:
    """INVALID_PARAMS for `key` of `cls` nested deeper than `MAX_NESTING`, in `parse`'s
    words: for a value an operation reads from a param's text (JSON it was given as text),
    which `parse` checked as text. Check it with `nested_too_deep`."""
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_PARAMS",
        f"{cls.__name__}: `{key}`: {_TOO_DEEP}",
        hint=_too_deep_fix(key),
    )


def _too_deep_fix(key: str) -> str:
    return (
        f"Give `{key}` at most {MAX_NESTING} lists or mappings one inside another; keep data "
        "nested deeper in a file."
    )


def _held(value: Any) -> Iterable[Any]:
    """What a list, tuple, set, mapping (its values) or config (its fields) holds."""
    if isinstance(value, Config):
        return [getattr(value, f.name) for f in dataclasses.fields(value)]
    return value.values() if isinstance(value, Mapping) else value


def _is_container(annotation: Any, kind: type | types.UnionType) -> bool:
    """Whether `annotation` (`tuple[int, ...]`, `Mapping[str, Any]`) is a `kind` of container
    (`Sequence`, `Mapping`); text is no list here, a StrEnum's included."""
    origin = typing.get_origin(annotation) or annotation
    return (
        isinstance(origin, type)
        and not issubclass(origin, str | bytes)
        and issubclass(origin, kind)
    )


def _holds_several(annotation: Any) -> bool:
    """Whether `annotation` is a list or a mapping type."""
    return _is_container(annotation, Sequence | Mapping)


def list_type(annotation: Any) -> Any | None:
    """The list or tuple type a field takes several values as (`tuple[int, ...]`), or None.
    The CLI takes such a field as a repeated flag, or as several positional words. None too for
    one that takes a mapping as well, and no text (a request's JSON body): its words are
    KEY=VALUE (`pairs_type`), or one JSON value, and a word that is neither is a mistake, not
    a list's one text."""
    if pairs_type(annotation) is not None and str not in union_members(annotation):
        return None
    for a in union_members(annotation):
        if _is_container(a, Sequence):
            return a
    return None


def pairs_type(annotation: Any) -> Any | None:
    """The mapping type a field takes as KEY=VALUE words (`Mapping[str, int]`), or None: a
    mapping with text keys, in a field that is no option block (that one takes JSON)."""
    if is_option_block(annotation):
        return None
    for a in union_members(annotation):
        args = typing.get_args(a)
        if _is_container(a, Mapping) and (not args or args[0] in (str, Any)):
            return a
    return None


class _Changed(ValueError):
    """A number JSON would write back differently (3.10 -> 3.1): the VALUE stays text."""


def _same_int(literal: str) -> int:
    value = int(literal)
    if str(value) != literal:  # -0
        raise _Changed(literal)
    return value


def _same_float(literal: str) -> float:
    value = float(literal)
    if not math.isfinite(value) or json.dumps(value) != literal:  # 3.10, 1e3, 1e400
        raise _Changed(literal)
    return value


def _no_constant(literal: str) -> Any:
    raise _Changed(literal)  # NaN, Infinity: no setting is a number that isn't one


def _json_word(text: str) -> Any:
    """A KEY=VALUE word's VALUE: JSON when it is JSON and every number in it reads back the
    same (1521, 2.5, true, null, "01", [1, 2]), else the text itself: `3.10` (a version),
    `1e3`, `-0`, `01` and `True` stay as typed, never silently changed."""
    try:
        return json.loads(
            text, parse_int=_same_int, parse_float=_same_float, parse_constant=_no_constant
        )
    except (ValueError, RecursionError):  # not JSON, _Changed, or nested too deep to read
        return text


def _pairs(words: Sequence[str]) -> dict[str, Any] | None:
    """KEY=VALUE words as a mapping (the last of a repeated key wins), or None when a word
    is not KEY=VALUE with a key."""
    out: dict[str, Any] = {}
    for word in words:
        if not isinstance(word, str):
            return None
        key, eq, text = word.partition("=")
        if not eq or not key.strip():
            return None
        out[key.strip()] = _json_word(text)
    return out


def _mapping(words: Sequence[str], annotation: Any) -> Any:
    """CLI words as a mapping: one JSON object (a list where the field takes one, or `none`),
    else KEY=VALUE words; anything else as it is, for the type check to refuse."""
    if len(words) == 1 and matches_type(one := _coerce(words[0], annotation), annotation):
        return one
    pairs = _pairs(words)
    if pairs is not None:
        return pairs
    return words[0] if len(words) == 1 else list(words)


def item_type(many: Any) -> Any | None:
    """What each value of list type `many` is (`tuple[int, ...]` -> int); None: anything."""
    origin, args = typing.get_origin(many) or many, typing.get_args(many)
    if not args or (origin is tuple and not (len(args) == 2 and args[1] is Ellipsis)):
        return None
    return args[0]


def cli_value(value: str | Sequence[Any], annotation: Any) -> Any:
    """CLI words as the annotated type. A list field gets one word per value (a repeated
    flag, several positional words), each read as its item type; one word is first read
    whole (a JSON list, `none`), else taken as the one item. A mapping field with text keys
    (`pairs_type`) takes KEY=VALUE words, or one JSON object. Anything else is one word. What is
    no text among the words (a number in the JSON of the console's page) stays as it is."""
    words = [value] if isinstance(value, str) else list(value)
    many = list_type(annotation)
    if many is None:
        if pairs_type(annotation) is not None:
            return _mapping(words, annotation)
        return _coerce(value, annotation) if isinstance(value, str) else value
    if len(words) == 1 and isinstance(words[0], str):
        one = as_declared(_coerce(words[0], annotation), annotation)  # a JSON list for a tuple
        if matches_type(one, annotation):
            return one
    item = item_type(many)
    return as_declared([w if item is None else _coerce(w, item) for w in words], annotation)


def cli_mismatch(text: str, annotation: Any) -> str | None:
    """None when CLI text is a value of `annotation`, else what was expected
    (`expected int`) or that it is nested too deep: a terminal asks again, whose reader may never
    have seen Python's word for a mapping."""
    try:
        value = as_declared(_taken(text, annotation, from_cli=True), annotation)
    except _TooDeep:
        return _TOO_DEEP
    if matches_type(value, annotation):
        return None
    if pairs_type(annotation) is not None and _pairs([text]) is None:
        return "expected KEY=VALUE, such as host=db1, or one JSON object"
    return f"expected {type_text(annotation)}"


def _cli_hint(field: dataclasses.Field[Any], annotation: Any, given: Any) -> str:
    """The hint for CLI text that is not the field's type, when the CLI spells it its own
    way or an example helps (a whole number: the field's default, when it is one); ""
    otherwise. A positional field has no flag to name: the word itself is given."""
    key, default = field.name, field.default
    flag = "" if field.metadata.get("positional") else f"--{key.replace('_', '-')} "
    one = given[0] if isinstance(given, list) and len(given) == 1 else given
    if (many := list_type(annotation)) is not None:
        item = item_type(many)
        each = f" (each {type_text(item)})" if item is not None else ""
        again = "repeat the flag, or list the words" if flag else "list the words"
        said = f"Give `{key}` once per value{each}: {again}"
        if item is None or not any(_is_container(a, Mapping) for a in union_members(item)):
            return f"{said}."
        example = f"{flag}'[{{\"k\": 1}}]'"
        return f"{said}, or as one JSON list, e.g. {example}.{quotes_lost(one, example)}"
    if pairs_type(annotation) is not None:
        again = " (repeat the flag)" if flag else ""
        example = f'{flag}\'{{"host": "db1"}}\''
        return (
            f"Give `{key}` once per key: {flag}KEY=VALUE{again}, e.g. {flag}host=db1; or as one "
            f"JSON object, e.g. {example}.{quotes_lost(one, example)}"
        )
    candidates = union_members(annotation)
    if any(_is_container(a, Mapping) for a in candidates):
        example = f"{flag}'{{\"k\": 1}}'"
        return f"Pass `{key}` as JSON, e.g. {example}.{quotes_lost(one, example)}"
    if bool in candidates:
        return f"Set `{key}` to one of: true/false/yes/no/1/0."
    if float in candidates:
        return f"Set `{key}` to a finite number (not nan or inf)."
    if int in candidates:
        example = default if isinstance(default, int) and not isinstance(default, bool) else 1
        return f"Set `{key}` to a whole number, e.g. {flag}{example}."
    return ""


class Wrong(StrEnum):
    """What can be wrong with a parameter of raw input."""

    MISSING = "missing"
    TYPE = "type"  # not a value of its type, or none of its choices
    TOO_DEEP = "too_deep"
    UNKNOWN = "unknown"
    INTERNAL = "internal"  # only a child call gives it


@dataclass(frozen=True)
class Problem:
    """What is wrong with one parameter of raw input, and how to fix it on the command line or in
    code; never its value. `kind` is for whoever says it another way: a form of the console."""

    field: str
    kind: Wrong
    message: str
    fix: str


def parse[P: Params](
    cls: type[P],
    raw: Mapping[str, Any],
    *,
    from_cli: bool = False,
    caller: str | None = None,
) -> P:
    """Build params from raw input; report every problem at once, never echoing values. Text
    becomes an int, float or bool only `from_cli`, and words a list or a mapping
    (`cli_value`); a list is taken for a tuple field from any caller. An `internal` field is
    taken only from a child call (`caller` is set)."""
    values, problems = _read(cls, raw, from_cli=from_cli, caller=caller)
    _refuse(cls, problems, caller)
    return cls(**values)


def parse_part(
    cls: type[Params], raw: Mapping[str, Any], may_lack: Container[str], *, from_cli: bool = False
) -> Params:
    """The params of a call that is not made yet (a preset's), refused as `parse` refuses them
    but for a required field in `may_lack` that is missing. They have the fields a caller sets,
    but for such a one, for `sanitize` and `secret_values`."""
    values, problems = _read(cls, raw, from_cli=from_cli, caller=None)
    left = [p for p in problems if not (p.kind is Wrong.MISSING and p.field in may_lack)]
    _refuse(cls, left, None)
    fields = {f.name: f for f in dataclasses.fields(cls) if not f.metadata.get("internal")}
    values = {
        name: values[name] if name in values else field_default(f)
        for name, f in fields.items()
        if name in values or not required(f)
    }
    part = dataclasses.make_dataclass(
        cls.__name__,
        [(name, Any, field(metadata=fields[name].metadata)) for name in values],
        bases=(Params,),
        frozen=True,
        kw_only=True,
    )
    return part(**values)


def _refuse(cls: type[Params], problems: Sequence[Problem], caller: str | None) -> None:
    if problems:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"{cls.__name__}: " + "; ".join(p.message for p in problems),
            hint=" ".join(p.fix for p in problems)
            + f" Valid parameters: {', '.join(_settable(cls, caller))}.",
        )


def problems_in(
    cls: type[Params], raw: Mapping[str, Any], *, from_cli: bool = False
) -> list[Problem]:
    """What `parse` would refuse `raw` for, each problem by its parameter: a form shows it
    there, before anything runs."""
    return _read(cls, raw, from_cli=from_cli, caller=None)[1]


def _settable(cls: type[Params], caller: str | None) -> list[str]:
    """The parameters a call may give: a child call's (`caller`), the internal ones too."""
    return [
        f.name
        for f in dataclasses.fields(cls)
        if caller is not None or not f.metadata.get("internal")
    ]


def _read(
    cls: type[Params], raw: Mapping[str, Any], *, from_cli: bool, caller: str | None
) -> tuple[dict[str, Any], list[Problem]]:
    """`raw`'s values as `cls` declares them, and every problem with it."""
    hints = _types(cls)
    fields = {f.name: f for f in dataclasses.fields(cls)}
    allowed = _settable(cls, caller)
    problems: list[Problem] = []
    values: dict[str, Any] = {}

    def refuse(key: str, kind: Wrong, message: str, fix: str) -> None:
        problems.append(Problem(key, kind, message, fix))

    for key, value in raw.items():
        if key not in fields:
            fix = did_you_mean(str(key), allowed) or f"Remove `{key}`."
            refuse(str(key), Wrong.UNKNOWN, f"unknown parameter `{key}`", fix)
        elif key not in allowed:
            what = f"`{key}` is internal and cannot be set directly"
            refuse(key, Wrong.INTERNAL, what, f"Remove `{key}`.")
        else:
            meta = fields[key].metadata
            if from_cli and meta.get("as_typed") and isinstance(value, str):
                value = [value]
            words = isinstance(value, str | list) and not (meta.get("rest") or meta.get("as_typed"))
            try:  # a `rest` or an `as_typed` field's words stay as given
                value = _taken(value, hints[key], from_cli=from_cli and words)
            except _TooDeep:
                refuse(key, Wrong.TOO_DEEP, f"`{key}`: {_TOO_DEEP}", _too_deep_fix(key))
                continue
            value = as_declared(value, hints[key])
            if matches_type(value, hints[key]):
                values[key] = value
            else:
                cli = _cli_hint(fields[key], hints[key], raw[key]) if from_cli else ""
                refuse(
                    key,
                    Wrong.TYPE,
                    f"`{key}`: {mismatch(value, hints[key])}",
                    cli or fix_hint(value, hints[key], key),
                )
    for name, f in fields.items():
        if name in raw or not required(f):
            continue
        if name in allowed:
            fix = f"Pass `{name}` ({type_text(hints[name])})."
            refuse(name, Wrong.MISSING, f"missing required parameter `{name}`", fix)
        else:  # internal and required: the operation is only ever a child call
            fix = f"Run this operation through the one that passes `{name}`."
            what = f"missing `{name}`, which only a child call can pass"
            refuse(name, Wrong.INTERNAL, what, fix)
    return values, problems


def sanitize(params: Params, scrub: Callable[[str], str] | None = None) -> dict[str, Any]:
    """Dict of params with secret fields and `binds`/`values` replaced by '<redacted>' (None and
    an empty list or mapping stay: they say that none was given), an
    `unrecorded` field by how many items it holds, and the value of each key that names a
    secret (`is_secret_name`) at any depth of its mappings, nested configs (kept as mappings),
    lists and tuples. `scrub` rewrites each text that is kept (a run's history passes
    `Scrubber.scrub`, for a secret quoted in a plain field)."""
    return _walked(params, scrub or _same)[0]


def secret_values(params: Params) -> set[str]:
    """The text of every value `sanitize` leaves out (a secret field, each bind value, each
    value under a key that names a secret, at any depth): what is redacted wherever else a
    run writes it down."""
    return _walked(params, _same)[1]


def texts_of(value: Any) -> set[str]:
    """The text of each value in `value`, as `secret_values` gives those of a bind."""
    hidden: set[str] = set()
    _walk(value, True, hidden, _same)
    return hidden


def _same(text: str) -> str:
    return text


def _walked(params: Params, scrub: Callable[[str], str]) -> tuple[dict[str, Any], set[str]]:
    """What run history keeps of `params`, and the text of every value it leaves out."""
    hidden: set[str] = set()
    kept = {}
    for f in dataclasses.fields(params):
        value = getattr(params, f.name)
        if f.metadata.get("day_words") and (words := date_words_in(value)):
            left = {k: v for k, v in value.items() if k not in words}
            kept[f.name] = {**words, **({OTHERS: _count(left)} if left else {})}
            _walk(left, True, hidden, scrub)
        elif f.metadata.get("unrecorded") and value is not None:
            count = len(value) if hasattr(value, "__len__") else 1  # a number is one
            kept[f.name] = f"<{count} not recorded>"
            if f.metadata.get("bound"):
                _walk(value, True, hidden, scrub)
        elif f.metadata.get("names_only") and isinstance(value, Mapping):
            kept[f.name] = sorted(_name_only(k) for k in value)
        elif f.metadata.get("bound_keys"):
            counted = _bound_counted(value, frozenset(f.metadata["bound_keys"]))
            kept[f.name] = _walk(counted, False, hidden, scrub)
        else:
            secret = bool(f.metadata.get("secret")) or f.name in BIND_FIELDS
            kept[f.name] = _walk(value, secret, hidden, scrub)
    return kept, hidden


OTHERS = "..."  # the values beside the date words that are kept of a mapping: how many they are


def date_words_in(value: Any) -> dict[str, Any]:
    """The date words that a mapping of values has, by their names: each one, or a list of them
    alone, as it was typed: what it stands for is worked out where it is used. One under what is
    no name is not among them: that may be a value, typed in its place."""
    if not isinstance(value, Mapping):
        return {}
    found = {k: _words(v) for k, v in value.items() if isinstance(k, str) and _name_only(k) == k}
    return {name: words for name, words in found.items() if words}


def _words(value: Any) -> Any:
    if isinstance(value, list | tuple):
        words = [_words(one) for one in value]
        return words if all(isinstance(word, str) for word in words) else None
    return value if isinstance(value, str) and date_word(value) is not None else None


def on_day[P: Params](params: P, day: date) -> tuple[P, frozenset[str]]:
    """`params` with `day` for their date words to count from (the field that `day_words` names),
    when they say none or `@today`; and the names of the fields that have it from here. The
    Dispatcher does so before anything else is done for a call, so all of it has one day, and run
    history keeps that day with the words. A call without a date word gets none, as nothing in it
    counts from a day: made again tomorrow it is the same call. But for one whose file is named by
    the day (`named_by_day`): made again, it makes the file of the day that it was of."""
    given = {name: getattr(params, name) for name in day_fields(type(params)).values()}
    said = {n for n, v in given.items() if v is None or (type(v) is str and date_word(v) == TODAY)}
    counted = said - _without_words(params)
    days = {name: day.isoformat() if name in counted else None for name in said}
    if all(given[name] == value for name, value in days.items()):
        return params, frozenset()
    return dataclasses.replace(params, **days), frozenset(counted)


def day_of_call(params: Params) -> date | None:
    """The day that a call with `params` counts from, once `on_day` was asked; None when nothing in
    it counts from one."""
    given = (getattr(params, name) for name in day_fields(type(params)).values())
    return next((run_day(day) for day in given if day is not None), None)


def unused_days(params: Params) -> list[str]:
    """The days that `params` give and that change nothing, as no value of theirs is a date word and
    no file is named by the day."""
    idle = _without_words(params)
    return [name for name in sorted(idle) if getattr(params, name) is not None]


def _without_words(params: Params) -> set[str]:
    """The fields for a day that nothing in `params` counts from. What a call names may have date
    words of its own, as a pipeline's document has: then the field says so (`day_always`)."""
    if named_by_day(params):
        return set()
    always = {f.name for f in dataclasses.fields(params) if f.metadata.get("day_always")}
    days = day_fields(type(params))
    used = {day for name, day in days.items() if has_date_word(getattr(params, name))}
    return set(days.values()) - used - always


def named_by_day(params: Params | Mapping[str, Any]) -> list[str]:
    """Which of the names of a file and its folder that `params` give, or those that history kept of
    a call, have its day in them (`toft.dispatch.files.named_at`)."""
    given = params if isinstance(params, Mapping) else vars(params)
    names = {name: given.get(name) for name in ("to_dir", "to_name")}
    return [name for name, one in names.items() if isinstance(one, str) and IN_PATH in one]


def has_date_word(value: Any) -> bool:
    """Whether `value`, or one in it, is a date word, under whatever name it is."""
    if isinstance(value, Mapping):
        return any(map(has_date_word, value.values()))
    if isinstance(value, list | tuple):
        return any(map(has_date_word, value))
    return isinstance(value, str) and date_word(value) is not None


def day_fields(cls: type[Params]) -> dict[str, str]:
    """The fields of `cls` whose values may be date words, each with the one that has their day."""
    fields = dataclasses.fields(cls)
    return {f.name: day for f in fields if (day := f.metadata.get("day_words")) is not None}


def _bound_counted(value: Any, keys: frozenset[str]) -> Any:
    """`value` with what each key in `keys` holds, in any mapping in it, as how many items
    (`<3 values>`; a value that is no list is one)."""
    if isinstance(value, Mapping):
        return {k: _count(v) if k in keys else _bound_counted(v, keys) for k, v in value.items()}
    if isinstance(value, tuple):
        return tuple(_bound_counted(v, keys) for v in value)
    if isinstance(value, list):
        return [_bound_counted(v, keys) for v in value]
    return value


def _count(value: Any) -> str:
    n = len(value) if isinstance(value, list | tuple | set | frozenset | Mapping) else 1
    return f"<{n} value{'s' * (n != 1)}>"


# what a names_only field keeps of a key: a name as a setting or a config field is one
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")


def _name_only(key: Any) -> str:
    """A key of a `names_only` mapping as history keeps it: a name, or `<redacted>` for
    anything no name looks like (`S3CRET-pw!`, a value typed where a name goes) and for a
    token core knows by its shape (`ghp_...`)."""
    plain = isinstance(key, str) and _NAME.fullmatch(key) and redact(key) == key
    return key if plain else REDACTED


def _walk(value: Any, hide: bool, hidden: set[str], scrub: Callable[[str], str]) -> Any:
    """`value` as history keeps it: '<redacted>' when `hide` (each text or number in it added
    to `hidden`), else with each value under a secret's name hidden the same way, and each
    text kept, a mapping's keys too, through `scrub`. A config is walked as a mapping of its
    fields, whose names are toft's own: they are kept as they are."""
    if isinstance(value, OutsidePath):  # as the caller gave it, the user's name left out
        value = home_hidden(value.given)
    walked: Any
    if isinstance(value, Config):
        walked = {
            f.name: _walk(getattr(value, f.name), hide or is_secret_name(f.name), hidden, scrub)
            for f in dataclasses.fields(value)
        }
    elif isinstance(value, Mapping):
        walked = {}
        met: Counter[Any] = Counter()  # two keys the scrub makes one are still two entries
        for k, v in value.items():
            secret = isinstance(k, str) and is_secret_name(k)
            key = scrub(k) if isinstance(k, str) and not hide else k
            met[key] += 1
            name = key if met[key] == 1 else f"{key} ({met[key]})"
            walked[name] = _walk(v, hide or secret, hidden, scrub)
    elif isinstance(value, tuple):  # a plain tuple: a NamedTuple's own class takes no iterable
        walked = tuple(_walk(v, hide, hidden, scrub) for v in value)
    elif isinstance(value, list | set | frozenset):
        walked = [_walk(v, hide, hidden, scrub) for v in value]
    elif isinstance(value, bool) or value is None or (isinstance(value, str) and not value):
        walked = value  # a yes/no, nothing or empty text says nothing
    elif isinstance(value, str | int | float):
        if hide:
            hidden.add(str(value))
        # what is hidden is not kept, so there is nothing to scrub: a call may bind 100,000 texts
        walked = scrub(value) if isinstance(value, str) and not hide else value
    else:
        walked = value
    # that nothing was given is no secret, and a re-run then has nothing to ask for
    return REDACTED if hide and value is not None and value not in _NOTHING else walked


def bind_outside_paths[P](
    params: P,
    home: Path,
    own: str,
    placed: Mapping[str, OutsidePlacement] | None = None,
) -> P:
    """`params` with each `OutsidePath` field (alone, in a union or in a list) bound to tenant
    `own` in `home`, reaching what the field declares (its `outside` metadata, an `Outside`: a
    file to read unless it says otherwise), and checked: OTHER_TENANT_PATH, INSIDE_TOFT_HOME
    or HARD_LINKED_FILE, naming the field, never the path. A field that takes `SCOPE:PATH`
    (`Outside(scope_paths=True)`) keeps one unbound, for its handler to read in the scope:
    a relative path is taken from the working folder, which may be inside TOFT_HOME. The
    Dispatcher calls it before a handler runs.

    In a runtime, `placed` holds what main found binding each path while planning, by the
    text given (the ticket's `outside`): each is bound from that (`OutsidePath.placed`), and
    `home` is never used, as a runtime has no TOFT_HOME and would only guess one. A path main
    did not bind is OUTSIDE_PATH_NOT_PLANNED.

    `params` may be a config with such a field too (backup's `dir`): the Dispatcher binds
    none of those, so its module does, with this."""

    def bind(value: OutsidePath, label: str, use: Outside) -> OutsidePath:
        if use.scope_paths and scope_path(value.given) is not None:
            return value
        if placed is None:
            return value.bound(home, own, label, use)
        placement = placed.get(value.given)
        if placement is None:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "OUTSIDE_PATH_NOT_PLANNED",
                f"`{label}` was not checked in main when the call was planned, and a runtime "
                "has no TOFT_HOME to check it against",
                "A job uses only the outside paths main planned: its own params' and its "
                "planned children's. Give the path to the call in main.",
            )
        return value.placed(placement, own, label, use)

    changes: dict[str, Any] = {}
    for f in dataclasses.fields(params):
        value, use = getattr(params, f.name), f.metadata.get("outside", Outside())
        if isinstance(value, OutsidePath):
            changes[f.name] = bind(value, f.name, use)
        elif isinstance(value, list | tuple) and any(isinstance(v, OutsidePath) for v in value):
            bound = [bind(v, f.name, use) if isinstance(v, OutsidePath) else v for v in value]
            changes[f.name] = type(value)(bound)
    return dataclasses.replace(params, **changes) if changes else params
