"""toft.core.params: typed, keyword-only operation params, and what run history keeps."""

from __future__ import annotations

import dataclasses
import json
import re
import typing
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

import pytest

from toft.core.config import Config
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import (
    GLOBAL_FLAG_NAMES,
    MAX_NESTING,
    FieldInfo,
    Params,
    Wrong,
    cli_mismatch,
    cli_value,
    describe,
    global_flag_clashes,
    is_option_block,
    list_type,
    named_by_day,
    nested_too_deep,
    on_day,
    pairs_type,
    parse,
    problems_in,
    sanitize,
    secret_values,
    too_deep,
    unused_days,
)
from toft.core.scoped_paths import OutsidePath


@dataclass(frozen=True, kw_only=True)
class P(Params):
    table: str = field(metadata={"help": "Table name", "complete": "table", "positional": True})
    limit: int = 10
    ratio: float = 1.0
    dry: bool = False
    mode: Literal["a", "b"] = "a"
    opts: Mapping[str, int] = field(default_factory=dict)
    tags: list[str] | None = None
    token: str = field(default="", metadata={"secret": True})
    binds: tuple = ()
    ids: tuple[int, ...] = ()
    classification: str | None = field(default=None, metadata={"internal": True})


def err(raw, cls=P, **kw) -> HandlerError:
    with pytest.raises(HandlerError) as e:
        parse(cls, raw, **kw)
    assert e.value.code == "INVALID_PARAMS"
    assert e.value.category is ErrorCategory.INVALID_INPUT
    return e.value


def test_params_are_frozen_and_keyword_only():
    params = parse(P, {"table": "t"})
    with pytest.raises(dataclasses.FrozenInstanceError):
        params.table = "u"  # type: ignore[misc]
    with pytest.raises(TypeError):
        P("t")  # type: ignore[misc]


def test_an_unknown_key_names_the_closest_field():
    e = err({"table": "t", "tabel": 1})
    assert e.message == "P: unknown parameter `tabel`"
    assert e.hint.startswith("Did you mean `table`?")
    assert err({"table": "t", "zzz": 1}).hint.startswith("Remove `zzz`.")


def test_a_missing_required_key_is_refused():
    e = err({})
    assert e.message == "P: missing required parameter `table`"
    assert e.hint.startswith("Pass `table` (str).")


def test_every_problem_is_reported_at_once_without_echoing_values():
    e = err({"limit": "s3cret", "bogus": 1, "mode": "c"})
    assert all(s in e.message for s in ("limit", "bogus", "table", "mode"))
    assert "s3cret" not in e.message + e.hint
    assert e.hint.endswith(
        "Valid parameters: table, limit, ratio, dry, mode, opts, tags, token, binds, ids."
    )


def test_a_bool_is_never_taken_for_an_int():
    e = err({"table": "t", "limit": True})
    assert "`limit`: expected int, got bool" in e.message
    err({"table": "t", "ratio": False})
    assert parse(P, {"table": "t", "ratio": 2}).ratio == 2  # an int is a fine float


def test_cli_text_becomes_int_float_bool_none_or_a_choice():
    p = parse(
        P,
        {"table": "t", "limit": "5", "ratio": "2.5", "dry": "yes", "tags": "none", "mode": "b"},
        from_cli=True,
    )
    assert (p.limit, p.ratio, p.dry, p.tags, p.mode) == (5, 2.5, True, None, "b")
    for word, value in [("true", True), ("1", True), ("False", False), ("no", False)]:
        assert parse(P, {"table": "t", "dry": word}, from_cli=True).dry is value


def test_text_is_never_turned_into_a_number_outside_the_cli():
    e = err({"table": "t", "limit": "5", "ratio": "2.5", "dry": "yes"})
    assert "`limit`: expected int, got str" in e.message
    assert "`ratio`: expected float, got str" in e.message
    assert "`dry`: expected bool, got str" in e.message


def test_cli_text_that_is_not_the_type_is_refused_with_a_cli_hint():
    e = err({"table": "t", "dry": "maybe"}, from_cli=True)
    assert "Set `dry` to one of: true/false/yes/no/1/0." in e.hint
    e = err({"table": "t", "ratio": "nan"}, from_cli=True)
    assert "Set `ratio` to a finite number (not nan or inf)." in e.hint
    err({"table": "t", "ratio": "inf"}, from_cli=True)
    e = err({"table": "t", "limit": "five"}, from_cli=True)
    assert "Set `limit` to a whole number, e.g. --limit 10." in e.hint  # its default


def test_an_optional_str_keeps_the_word_none():
    @dataclass(frozen=True, kw_only=True)
    class Q(Params):
        s: str | None = None
        n: int | None = 1

    assert parse(Q, {"s": "none", "n": "null"}, from_cli=True) == Q(s="none", n=None)


def test_a_literal_is_named_in_the_error_with_its_choices():
    e = err({"table": "t", "mode": "aa"})
    assert "`mode`: expected one of a|b, got str" in e.message
    assert "Set `mode` to one of: a, b. Did you mean `a`?" in e.hint


def test_an_optional_literal_names_the_closest_choice_too():
    @dataclass(frozen=True, kw_only=True)
    class Staged(Params):
        stage: Literal["designed", "captured"] | None = None

    with pytest.raises(HandlerError) as e:
        parse(Staged, {"stage": "desgined"})
    assert "Set `stage` to one of: designed, captured. Did you mean `designed`?" in e.value.hint


def test_an_internal_field_is_refused_at_the_top_and_taken_from_a_child_call():
    e = err({"table": "t", "classification": "public"})
    assert e.message == "P: `classification` is internal and cannot be set directly"
    assert "classification" not in e.hint.partition("Valid parameters:")[2]
    child = parse(P, {"table": "t", "classification": "public"}, caller="storage")
    assert child.classification == "public"


def test_an_internal_field_is_not_suggested_to_a_top_level_caller():
    e = err({"table": "t", "classificaton": "public"})
    assert "Did you mean" not in e.hint


@dataclass(frozen=True, kw_only=True)
class Described(Params):
    table: str = field(metadata={"help": "Table name", "complete": "table", "positional": True})
    limit: int = 10
    mode: Literal["a", "b"] = "a"
    opts: Mapping[str, int] = field(default_factory=dict)
    passphrase: str | None = field(
        default=None,
        metadata={"help": "Pass phrase.", "secret": True, "ask": True, "confirm": True},
    )
    classification: str | None = field(default=None, metadata={"internal": True})


def test_describe_gives_every_public_field_in_order():
    info = describe(Described)
    assert [f.name for f in info] == ["table", "limit", "mode", "opts", "passphrase"]
    assert info[0] == FieldInfo(
        name="table",
        type=str,
        required=True,
        default=None,
        help="Table name",
        choices=None,
        secret=False,
        complete="table",
        ask=False,
        confirm=False,
        positional=True,
    )
    limit, mode, opts, passphrase = info[1:]
    assert (limit.required, limit.default, limit.help, limit.type) == (False, 10, "", int)
    assert mode.choices == ("a", "b")
    assert opts.default == {}
    assert passphrase == FieldInfo(
        name="passphrase",
        type=str | None,
        required=False,
        default=None,
        help="Pass phrase.",
        choices=None,
        secret=True,
        complete=None,
        ask=True,
        confirm=True,
        positional=False,
    )


class Level(StrEnum):
    LOW = "low"
    HIGH = "high"


@dataclass(frozen=True, kw_only=True)
class Leveled(Params):
    level: Level = Level.LOW
    maybe: Level | None = None


def test_a_str_enum_field_takes_its_values_from_any_caller():
    """A StrEnum is a field's choices as a Literal is (ticket 10's review: Classification),
    and the field holds the member, whichever way it came."""
    p = parse(Leveled, {"level": "high", "maybe": Level.LOW})
    assert p.level is Level.HIGH and p.maybe is Level.LOW
    assert parse(Leveled, {"level": "high"}, from_cli=True).level is Level.HIGH
    assert parse(Leveled, {"maybe": "none"}, from_cli=True).maybe is None
    info = {f.name: f for f in describe(Leveled)}
    assert info["level"].choices == info["maybe"].choices == (Level.LOW, Level.HIGH)
    assert sanitize(p) == {"level": "high", "maybe": "low"}


def test_a_str_enum_field_refuses_another_value_with_its_choices():
    with pytest.raises(HandlerError) as e:
        parse(Leveled, {"level": "hihg"})
    assert e.value.code == "INVALID_PARAMS"
    assert "one of low|high" in e.value.message and "hihg" not in e.value.message
    assert "Set `level` to one of: low, high. Did you mean `high`?" in e.value.hint
    with pytest.raises(HandlerError):
        parse(Leveled, {"level": 1})


def test_an_optional_literal_has_its_choices_in_describe():
    """`Literal[...] | None` lists its choices as a bare Literal does; a union with another
    type has none to list."""

    @dataclass(frozen=True, kw_only=True)
    class Optional(Params):
        when: Literal["skip", "rename"] | None = None
        level: typing.Optional[Literal["low", "high"]] = None  # noqa: UP045 (the old spelling)
        mixed: Literal["x"] | int | None = None
        wider: Literal["skip", "rename"] | Literal["all"] | None = None

    info = {f.name: f for f in describe(Optional)}
    assert info["when"].choices == ("skip", "rename")
    assert info["level"].choices == ("low", "high")
    assert info["mixed"].choices is None
    assert info["wider"].choices == ("skip", "rename", "all")
    with pytest.raises(HandlerError) as e:
        parse(Optional, {"wider": "al"})
    assert "Set `wider` to one of: skip, rename, all. Did you mean `all`?" in e.value.hint


def test_a_field_says_which_flags_it_replaced():
    """`was` maps a flag the operation once took (or people expect) to what to type now; the
    CLI names it when that flag is given."""

    @dataclass(frozen=True, kw_only=True)
    class Renamed(Params):
        if_exists: Literal["fail", "overwrite"] = field(
            default="fail", metadata={"was": {"--overwrite": "--if-exists overwrite"}}
        )
        other: int = 0

    info = {f.name: f for f in describe(Renamed)}
    assert info["if_exists"].was == (("--overwrite", "--if-exists overwrite"),)
    assert info["other"].was == ()


@dataclass(frozen=True, kw_only=True)
class Options(Config):
    delimiter: str = ","


@dataclass(frozen=True, kw_only=True)
class Allowed(Params):
    text: str = ""
    count: int = 0
    share: float = 0.0
    flag: bool = False
    nothing: None = None
    choice: Literal["a", 1, True, None] = "a"
    names: Sequence[str] = ()
    ids: tuple[int, ...] = ()
    pair: tuple[str, int] | None = None
    words: list[str] = field(default_factory=list)
    settings: Mapping[str, str | int | float | bool] = field(default_factory=dict)
    rules: list[dict[str, Any]] | None = None
    options: Options | dict[str, Any] = field(default_factory=Options)
    many: tuple[Options, ...] = ()
    loose: tuple = ()


def test_every_allowed_field_type_is_taken():
    assert [f.name for f in describe(Allowed)] == [f.name for f in dataclasses.fields(Allowed)]
    given = parse(Allowed, {"options": {"delimiter": ";"}, "many": [Options()], "pair": ["a", 1]})
    assert given.many == (Options(),) and given.pair == ("a", 1)


@pytest.mark.parametrize(
    ("annotation", "shown"),
    [
        (Path, "Path"),
        (date, "date"),
        (bytes, "bytes"),
        (Any, "Any"),
        (frozenset[str], "frozenset[str]"),
        (set[int], "set[int]"),
        (list[bytes], "list[bytes]"),
        (Mapping[str, Path], "Mapping[str, Path]"),
        (str | Path, "str | Path"),
    ],
)
def test_any_other_field_type_is_refused_by_parse_and_describe(annotation, shown):
    bad = dataclasses.make_dataclass(
        "Bad",
        [("x", annotation, dataclasses.field(default=None))],
        bases=(Params,),
        frozen=True,
        kw_only=True,
    )
    for use in (lambda: parse(bad, {}), lambda: describe(bad)):
        with pytest.raises(HandlerError) as e:
            use()
        assert e.value.code == "PARAMS_TYPE_UNSUPPORTED"
        assert e.value.category is ErrorCategory.INTERNAL
        assert e.value.message == f"Bad.x: {shown} is not a params type"
        assert "str, int, float, bool, None, a Literal" in e.value.hint


def test_sanitize_drops_secret_fields_and_binds():
    out = sanitize(parse(P, {"table": "t", "token": "pw", "binds": (1, 2)}))
    assert out["token"] == "<redacted>" and out["binds"] == "<redacted>"
    assert out["table"] == "t" and "pw" not in str(out)


def test_a_params_repr_hides_what_run_history_hides():
    """A repr reaches logs, tracebacks and notebooks: it shows the params as run history keeps
    them (`sanitize`), so a secret field, bind values and a value under a secret's name are
    `<redacted>`, in every params class, a subclass of one too."""
    p = parse(P, {"table": "t", "token": "HUNTER2xx", "binds": ("b1nd-v4lue",)})
    shown = repr(p)
    assert shown.startswith("P(table='t', ") and "token='<redacted>'" in shown
    assert "HUNTER2xx" not in shown and "b1nd-v4lue" not in shown

    @dataclass(frozen=True, kw_only=True)
    class More(P):
        extra: Mapping[str, str] = field(default_factory=dict)

    more = More(table="t", token="HUNTER2xx", extra={"db_password": "S3cretpw", "host": "h"})
    assert "HUNTER2xx" not in repr(more) and "S3cretpw" not in repr(more)
    assert "'host': 'h'" in repr(more)


def test_every_operations_params_class_hides_its_secrets_in_its_repr():
    """Each module's params classes get their repr from `Params`, which @dataclass keeps, so
    a secret field added later is covered too. A kit's is made when it is first read, and a
    kit that is not ready has none: plugins/toolkit/tests/test_every_kit.py reads those."""
    import toft_echo
    from toft import modules
    from toft.dispatch.handler import has_late_params

    for spec in (*modules.MODULES, toft_echo.MODULE):
        for handler in spec.handlers:
            if has_late_params(handler):
                assert spec.name == "toolkit", handler.name
                continue
            assert handler.params_cls.__repr__ is Params.__repr__, handler.name


def test_sanitize_drops_bind_values():
    @dataclass(frozen=True, kw_only=True)
    class Insert(Params):
        sql: str
        values: tuple = ()

    out = sanitize(parse(Insert, {"sql": "insert", "values": ("s3cret",)}))
    assert out == {"sql": "insert", "values": "<redacted>"}


@dataclass(frozen=True, kw_only=True)
class Checked(Params):
    rules: tuple[dict[str, Any], ...] | None = field(
        default=None, metadata={"bound_keys": ("values", "min", "expr")}
    )


def test_sanitize_counts_what_bound_keys_hold_at_any_depth():
    """A rule's values, bounds and expression are bound into SQL: run history keeps how many,
    and every other key as given (its kind, column and level)."""
    p = parse(
        Checked,
        {
            "rules": [
                {"type": "accepted_values", "column": "c", "values": ["s3cret", "b", "c"]},
                {"type": "range", "column": "c", "min": 7, "level": "warn"},
                {"type": "group", "nested": {"expr": "c == 's3cret'", "values": []}},
            ]
        },
    )
    assert sanitize(p) == {
        "rules": (
            {"type": "accepted_values", "column": "c", "values": "<3 values>"},
            {"type": "range", "column": "c", "min": "<1 value>", "level": "warn"},
            {"type": "group", "nested": {"expr": "<1 value>", "values": "<0 values>"}},
        )
    }
    assert "s3cret" not in repr(p)
    assert secret_values(p) == set()  # not secrets: a job holding them keeps its record
    assert sanitize(parse(Checked, {})) == {"rules": None}


@dataclass(frozen=True, kw_only=True)
class Batch(Params):
    names: tuple[str, ...] | list[str] = field(metadata={"help": "Paths.", "unrecorded": True})
    scope: str = "work"


def test_sanitize_counts_an_unrecorded_field():
    """A batch's names (storage.write_files: one per file) are kept as how many, never the
    names: 10,000 paths would make one run's row large and say little."""
    out = sanitize(parse(Batch, {"names": ["a.csv", "d/b.csv"]}))
    assert out == {"names": "<2 not recorded>", "scope": "work"}
    assert "a.csv" not in str(out)


@dataclass(frozen=True, kw_only=True)
class MaybeBatch(Params):
    names: tuple[str, ...] | None = field(
        default=None, metadata={"help": "Paths.", "unrecorded": True}
    )


@dataclass(frozen=True, kw_only=True)
class Profile(Params):
    settings: Mapping[str, Any] = field(default_factory=dict, metadata={"names_only": True})
    connector: Mapping[str, Any] | None = field(default=None, metadata={"names_only": True})


def test_sanitize_keeps_only_the_names_of_a_names_only_mapping():
    """A profile's settings and connector values are typed by a person, who may put a secret
    in the wrong place: run history (and the repr) keeps their names, sorted, never a value."""
    p = parse(Profile, {"settings": {"port": 1521, "host": "db1-value"}, "connector": {"r": "x1"}})
    assert sanitize(p) == {"settings": ["host", "port"], "connector": ["r"]}
    assert "db1-value" not in repr(p) and "x1" not in repr(p)
    assert sanitize(parse(Profile, {})) == {"settings": [], "connector": None}
    odd = parse(Profile, {"settings": {"S3CRET-pw!": 1, "host": "h"}})
    assert sanitize(odd)["settings"] == ["<redacted>", "host"]  # no name looks like that
    token = "ghp_" + "a1" * 18  # a token core knows by its shape, though it looks like a name
    assert sanitize(parse(Profile, {"settings": {token: 1}}))["settings"] == ["<redacted>"]


@dataclass(frozen=True, kw_only=True)
class Bound(Params):
    vars: Mapping[str, Any] = field(
        default_factory=dict, metadata={"unrecorded": True, "bound": True}
    )


def test_the_values_of_a_bound_mapping_are_counted_and_known_as_what_to_hide():
    """A run's variables: the caller chose the names, and one may be a value typed in the wrong
    place, so history keeps neither, and takes each value out of every other text it keeps."""
    p = parse(Bound, {"vars": {"since": "S3CRET-1", "SECRET-NAME": 1234567, "all": True}})
    assert sanitize(p) == {"vars": "<3 not recorded>"}
    assert secret_values(p) == {"S3CRET-1", "1234567"}
    assert "S3CRET" not in repr(p)
    assert sanitize(parse(Bound, {})) == {"vars": "<0 not recorded>"}


def test_sanitize_keeps_an_unrecorded_field_that_is_none():
    """An optional batch left out is recorded as None, not counted (None has no length)."""
    assert sanitize(parse(MaybeBatch, {})) == {"names": None}
    assert sanitize(parse(MaybeBatch, {"names": ["a"]})) == {"names": "<1 not recorded>"}


@dataclass(frozen=True, kw_only=True)
class AnyValue(Params):
    data: str | int | float | bool | Sequence[Any] = field(metadata={"unrecorded": True})


@pytest.mark.parametrize("data", [7, 2.5, True])
def test_an_unrecorded_value_with_no_length_counts_as_one(data):
    """A field that takes a number too (a lookup's value) is still never recorded: a value
    with no length is one item."""
    p = parse(AnyValue, {"data": data})
    assert sanitize(p) == {"data": "<1 not recorded>"}
    assert repr(data) not in repr(p)


@dataclass(frozen=True, kw_only=True)
class Pairs(Params):
    settings: Mapping[str, str | int | float | bool] = field(default_factory=dict)
    anything: Mapping[str, Any] | None = None


def test_sanitize_redacts_secret_looking_keys_of_a_mapping():
    """Run history keeps no value under a key that looks like a secret, even one an operation
    refuses (the vault's SECRET_IN_SETTINGS): the call is recorded before it fails."""
    raw = {"settings": {"host": "db1", "Password": "pw1", "secret_key": "pw2", "pwd": "pw3"}}
    out = sanitize(parse(Pairs, raw))
    assert out["settings"] == {
        "host": "db1",
        "Password": "<redacted>",
        "secret_key": "<redacted>",
        "pwd": "<redacted>",
    }
    assert sanitize(parse(Pairs, {})) == {"settings": {}, "anything": None}


SECRET_NAMES = [
    "password",
    "PASSWORD",
    "passwd",
    "pwd",
    "secret",
    "Secret",
    "secret_key",
    "secrets",
    "passphrase",
    "token",
    "Token",
    "access_token",
    "REFRESH_TOKEN",
    "api_key",
    "apikey",
    "APIKEY",
    "private_key",
    "privatekey",
    "credential",
    "credentials",
    "Credentials",
    "PGPASSWORD",
    "DB_PASSWORD",
    "client_secret",
    "sig",
    "auth",
]


@pytest.mark.parametrize("key", SECRET_NAMES)
def test_sanitize_redacts_every_secret_name_at_any_depth(key):
    out = sanitize(parse(Pairs, {"anything": {"deep": [{key: "pw9", "token_url": "u"}]}}))
    assert out["anything"] == {"deep": [{key: "<redacted>", "token_url": "u"}]}


@pytest.mark.parametrize(
    "key", ["token_url", "keyspace", "tokens", "monkey", "api", "credit", "my_password_hint"]
)
def test_sanitize_keeps_names_that_only_look_like_a_secret(key):
    assert sanitize(parse(Pairs, {"settings": {key: "v"}}))["settings"] == {key: "v"}


def test_sanitize_redacts_secret_keys_in_nested_mappings_lists_and_tuples():
    raw = {
        "anything": {
            "settings": {"host": "db1", "password": "pw1"},
            "logins": [{"user": "a", "pwd": "pw2"}, ({"Secret": "pw3"},), "plain"],
        }
    }
    out = sanitize(parse(Pairs, raw))
    assert out["anything"] == {
        "settings": {"host": "db1", "password": "<redacted>"},
        "logins": [{"user": "a", "pwd": "<redacted>"}, ({"Secret": "<redacted>"},), "plain"],
    }
    assert all(v not in str(out) for v in ("pw1", "pw2", "pw3"))
    pair = NamedPair("a", {"pwd": "pw4"})  # a NamedTuple too: walked, never rebuilt as one
    assert sanitize(parse(Pairs, {"anything": {"p": pair}}))["anything"] == {
        "p": ("a", {"pwd": "<redacted>"})
    }


class NamedPair(typing.NamedTuple):
    name: str
    extra: dict


def test_a_wrong_type_for_a_list_field_shows_the_list_form():
    @dataclass(frozen=True, kw_only=True)
    class Q(Params):
        keys: typing.Sequence[str]
        ids: tuple[int, ...] = ()

    e = err({"keys": "id"}, cls=Q)
    assert 'Set `keys` to a list or tuple of str, e.g. `keys=["id"]`' in e.hint
    e = err({"keys": ["id"], "ids": "7"}, cls=Q)
    assert "Set `ids` to a list or tuple of int, e.g. `ids=[1]`" in e.hint


@dataclass(frozen=True, kw_only=True)
class Tuples(Params):
    columns: tuple[str, ...] | None = None
    ids: tuple[int, ...] = ()
    pair: tuple[str, int] | None = None


def test_a_list_is_taken_for_a_tuple_field_and_stored_as_the_tuple():
    """A Python caller passes a list where the field is a tuple (a notebook's
    `columns=["id"]`); it is taken as the tuple, so the params stay hashable."""
    got = parse(Tuples, {"columns": ["id"], "ids": [1, 2], "pair": ["a", 1]})
    assert (got.columns, got.ids, got.pair) == (("id",), (1, 2), ("a", 1))
    assert hash(got) == hash(Tuples(columns=("id",), ids=(1, 2), pair=("a", 1)))
    assert parse(Tuples, {"ids": []}).ids == ()


@pytest.mark.parametrize(
    ("raw", "message", "hint"),
    [
        (
            {"ids": ["s3cret"]},
            "`ids`: expected tuple[int, ...], got list of str",
            "Set `ids` to a list or tuple of int, e.g. `ids=[1]`.",
        ),
        (
            {"columns": [1, "s3cret"]},
            "`columns`: expected tuple[str, ...] | None, got list of int, str",
            'Set `columns` to a list or tuple of str, e.g. `columns=["id"]`.',
        ),
        (
            {"pair": ["s3cret"]},
            "`pair`: expected tuple[str, int] | None, got list of str",
            'Set `pair` to a list or tuple of 2 values (str, int), e.g. `pair=["id", 1]`.',
        ),
        (
            {"ids": "s3cret"},
            "`ids`: expected tuple[int, ...], got str",
            "Set `ids` to a list or tuple of int, e.g. `ids=[1]`.",
        ),
    ],
)
def test_a_wrong_value_for_a_tuple_field_is_refused_naming_its_shape(raw, message, hint):
    """A list is right for a tuple field, so its refusal names what the items must be: never
    "expected tuple, got list" with a hint to pass a list. No value is echoed."""
    e = err(raw, cls=Tuples)
    assert message in e.message
    assert e.hint.startswith(hint)
    assert "s3cret" not in e.message + e.hint


def test_a_list_field_of_mappings_or_other_things_does_not_show_a_string_example():
    @dataclass(frozen=True, kw_only=True)
    class Q(Params):
        rules: list[dict[str, typing.Any]]
        tags: list[typing.Any] = field(default_factory=list)

    e = err({"rules": "id"}, cls=Q)
    assert 'Set `rules` to a list of dict[str, Any], e.g. `rules=[{"key": "value"}]`' in e.hint
    assert '["id"]' not in e.hint
    e = err({"rules": [{"a": 1}], "tags": "x"}, cls=Q)
    assert e.hint.startswith("Set `tags` to a list of values.")


@dataclass(frozen=True, kw_only=True)
class Login(Config):
    user: str = "app"
    api_key: str = ""


@dataclass(frozen=True, kw_only=True)
class Conn(Config):
    host: str = "db"
    password: str = ""
    login: Login = Login()


@dataclass(frozen=True, kw_only=True)
class Connect(Params):
    conn: Conn | dict[str, Any] | None = None
    conns: tuple[Conn, ...] = ()


def test_sanitize_redacts_secret_named_fields_of_a_nested_config_at_any_depth():
    """A Config holds what a mapping holds: run history keeps no value under a secret's name
    in either, and keeps the config as a plain mapping."""
    conn = Conn(password="hunter2", login=Login(api_key="hunter3"))
    out = sanitize(parse(Connect, {"conn": conn, "conns": [conn]}))
    redacted = {
        "host": "db",
        "password": "<redacted>",
        "login": {"user": "app", "api_key": "<redacted>"},
    }
    assert out == {"conn": redacted, "conns": (redacted,)}
    assert "hunter" not in str(out)
    as_dict = {"host": "db", "password": "hunter2"}  # the dict form, as before
    assert sanitize(parse(Connect, {"conn": as_dict}))["conn"]["password"] == "<redacted>"


@dataclass(frozen=True, kw_only=True)
class Step(Params):
    name: str
    origin: str = field(metadata={"internal": True})


def test_a_required_internal_field_is_refused_from_a_top_level_caller():
    e = err({"name": "x"}, cls=Step)
    assert e.message == "Step: missing `origin`, which only a child call can pass"
    assert e.hint.startswith("Run this operation through the one that passes `origin`.")
    assert "origin" not in e.hint.partition("Valid parameters:")[2]
    assert parse(Step, {"name": "x", "origin": "pipeline"}, caller="pipeline").origin == "pipeline"
    e = err({"name": "x"}, cls=Step, caller="pipeline")  # a child call must pass it
    assert e.message == "Step: missing required parameter `origin`"


def test_nested_lists_are_taken_for_nested_tuples():
    @dataclass(frozen=True, kw_only=True)
    class Groups(Params):
        groups: tuple[tuple[str, ...], ...] = ()

    assert parse(Groups, {"groups": [["a", "b"], []]}).groups == (("a", "b"), ())


@pytest.mark.parametrize("word", ["\u0663", "1_000", " 5", "5 ", "0x10", "+", "1e3", "\uff15"])
def test_cli_text_is_an_int_only_in_ascii_digits_with_an_optional_sign(word):
    e = err({"table": "t", "limit": word}, from_cli=True)
    assert "`limit`: expected int, got str" in e.message


@pytest.mark.parametrize("word", ["\u0663.5", "1_0.5", " 2.5", "0x1p3", ".", "e3", "1e"])
def test_cli_text_is_a_float_only_in_ascii(word):
    e = err({"table": "t", "ratio": word}, from_cli=True)
    assert "`ratio`: expected float, got str" in e.message


@pytest.mark.parametrize(
    ("word", "number"),
    [("-5", -5), ("+5", 5), ("007", 7)],
)
def test_cli_ints_may_carry_a_sign(word, number):
    assert parse(P, {"table": "t", "limit": word}, from_cli=True).limit == number


@pytest.mark.parametrize(
    ("word", "number"),
    [("2.5", 2.5), ("-0.5", -0.5), ("+.5", 0.5), ("5", 5.0), ("5.", 5.0), ("1e3", 1000.0)],
)
def test_cli_floats_are_ascii_decimals(word, number):
    assert parse(P, {"table": "t", "ratio": word}, from_cli=True).ratio == number


def test_a_wrong_mapping_reports_its_key_and_value_types():
    e = err({"table": "t", "opts": {"a": "s3cret", "b": 1}})
    assert "`opts`: expected Mapping[str, int], got dict of str to int, str" in e.message
    assert "s3cret" not in e.message + e.hint
    assert "got list" in err({"table": "t", "opts": []}).message


def test_params_that_are_not_a_frozen_keyword_only_dataclass_are_refused():
    @dataclass(frozen=True)
    class Positional(Params):
        table: str = "t"

    class Undecorated(Params):
        table: str = "t"

    for cls in (Positional, Undecorated):
        for use in (lambda c=cls: parse(c, {}), lambda c=cls: describe(c)):
            with pytest.raises(HandlerError) as e:
                use()
            assert e.value.code == "CLASS_NOT_FROZEN_KW_ONLY"
            assert e.value.category is ErrorCategory.INTERNAL
            assert cls.__name__ in e.value.message


def test_describe_gives_the_operation_a_field_holds_the_params_of():
    @dataclass(frozen=True, kw_only=True)
    class Explain(Params):
        operation: str = field(metadata={"help": "The operation.", "complete": "operation"})
        params: Mapping[str, Any] = field(
            default_factory=dict, metadata={"help": "Its params.", "params_of": "operation"}
        )

    operation, params = describe(Explain)
    assert params.params_of == "operation"
    assert operation.params_of is None


@dataclass(frozen=True, kw_only=True)
class Opts(Config):
    pretty: bool = False


@dataclass(frozen=True, kw_only=True)
class Clashing(Params):
    tenant: str
    version_: int = 1  # `version_` is --version on the CLI
    environment: str | None = None
    json: Opts | dict = field(default_factory=dict)  # an option block: --json-opts
    help: str = field(default="", metadata={"internal": True})  # never on the CLI
    table: str = ""


def test_a_field_named_like_a_global_cli_flag_clashes_unless_it_is_an_option_block():
    assert GLOBAL_FLAG_NAMES == ("json", "tenant", "environment", "help", "version")
    assert global_flag_clashes(Clashing) == ["tenant", "version_", "environment"]
    assert global_flag_clashes(P) == []
    assert is_option_block(Opts | dict) and is_option_block(Opts)
    assert not is_option_block(dict) and not is_option_block(str | None)


# -- several values and KEY=VALUE words from the CLI ------------------------------------------


def test_cli_list_fields_take_several_values():
    """A repeated flag or several positional words reach a list field as a list of words."""
    p = parse(P, {"table": "t", "tags": ["x", "y"], "ids": ["1", "2"]}, from_cli=True)
    assert p.tags == ["x", "y"] and p.ids == (1, 2)  # each word as the item type, in its type
    assert parse(P, {"table": "t", "binds": ["a"]}, from_cli=True).binds == ("a",)
    # one value: a plain word is one item; a JSON list or `none` still works
    assert parse(P, {"table": "t", "tags": ["x"]}, from_cli=True).tags == ["x"]
    assert parse(P, {"table": "t", "tags": "x"}, from_cli=True).tags == ["x"]  # a prompt
    assert parse(P, {"table": "t", "tags": ['["x", "y"]']}, from_cli=True).tags == ["x", "y"]
    assert parse(P, {"table": "t", "ids": "[3, 4]"}, from_cli=True).ids == (3, 4)
    assert parse(P, {"table": "t", "tags": ["none"]}, from_cli=True).tags is None
    e = err({"table": "t", "ids": ["1", "x"]}, from_cli=True)
    assert "`ids`" in e.message and "once per value" in e.hint and "JSON" not in e.hint
    err({"table": "t", "ids": ["1", "2"]})  # words become numbers only from the CLI


def test_a_list_without_a_flag_is_hinted_as_words():
    @dataclass(frozen=True, kw_only=True)
    class Pages(Params):
        pages: tuple[int, ...] = field(default=(), metadata={"positional": True})

    with pytest.raises(HandlerError) as raised:
        parse(Pages, {"pages": ["1", "x"]}, from_cli=True)
    assert "once per value (each int): list the words. " in raised.value.hint


def test_cli_mapping_with_int_values_is_still_one_json_object():
    e = err({"table": "t", "opts": "x"}, from_cli=True)
    assert "--opts KEY=VALUE" in e.hint and "--opts '{" in e.hint
    assert parse(P, {"table": "t", "opts": ['{"a": 1}']}, from_cli=True).opts == {"a": 1}
    assert parse(P, {"table": "t", "opts": ["a=1", "b=2"]}, from_cli=True).opts == {"a": 1, "b": 2}


def test_cli_mapping_takes_key_value_words():
    """A mapping with text keys takes KEY=VALUE words (a repeated flag), as cmd.exe and
    PowerShell 5.1 can't pass JSON: each VALUE is read as JSON when it is JSON, else as
    text. One JSON object still works."""
    words = ["host=db1", "port=1521", "ssl=true", 'code="01"', "path=a=b", "empty="]
    got = parse(Pairs, {"settings": words}, from_cli=True).settings
    assert got == {
        "host": "db1", "port": 1521, "ssl": True, "code": "01", "path": "a=b", "empty": ""
    }  # fmt: skip
    assert parse(Pairs, {"settings": ['{"host": "db2"}']}, from_cli=True).settings == {
        "host": "db2"
    }
    assert parse(Pairs, {"settings": "port=1"}, from_cli=True).settings == {"port": 1}  # a prompt
    assert parse(Pairs, {"anything": ["keys=[1,2]"]}, from_cli=True).anything == {"keys": [1, 2]}
    assert parse(Pairs, {"anything": ["none"]}, from_cli=True).anything is None
    assert parse(Pairs, {"settings": ["x=NaN"]}, from_cli=True).settings == {"x": "NaN"}
    assert parse(Pairs, {"settings": [" host =db3"]}, from_cli=True).settings == {"host": "db3"}


@dataclass(frozen=True, kw_only=True)
class Ruled(Params):
    rules: tuple[dict[str, Any], ...] | None = None
    more: list[dict[str, Any]] = field(default_factory=list, metadata={"positional": True})


def test_a_list_of_objects_is_hinted_as_json():
    e = err({"rules": ["not_null"]}, Ruled, from_cli=True)
    assert """or as one JSON list, e.g. --rules '[{"k": 1}]'.""" in e.hint
    e = err({"more": ["not_null"]}, Ruled, from_cli=True)
    assert """or as one JSON list, e.g. '[{"k": 1}]'.""" in e.hint
    (rule,) = parse(Ruled, {"rules": ['[{"k": 1}]']}, from_cli=True).rules
    assert rule == {"k": 1}


@pytest.mark.parametrize(
    ("cls", "raw", "said"),
    [
        (Pairs, {"settings": ["{path: D:/x.db}"]}, """--settings '{\\"host\\": \\"db1\\"}'"""),
        (Pairs, {"settings": "{path: D:/x.db}"}, """--settings '{\\"host\\": \\"db1\\"}'"""),
        (Ruled, {"rules": ["[{type: not_null, column: id}]"]}, """--rules '[{\\"k\\": 1}]'"""),
    ],
)
def test_json_whose_quotes_a_shell_took_out_is_told_so_wherever_the_hint_names_json(
    cls, raw, said, monkeypatch
):
    """The hint else names the very form that was typed."""
    monkeypatch.setattr("toft.core.shell.sys.platform", "win32")
    hint = err(raw, cls, from_cli=True).hint
    assert "Windows PowerShell 5.1" in hint and f"there write {said}" in hint
    monkeypatch.setattr("toft.core.shell.sys.platform", "linux")
    assert "PowerShell" not in err(raw, cls, from_cli=True).hint


def test_cli_mapping_keeps_the_text_of_a_value_json_would_change():
    """A VALUE is read as JSON only when it reads back the same: `3.10` (a version), `1e3`,
    `01`, `-0` and `True` stay text, so nothing is changed without a word."""
    words = ["python=3.10", "v=1e3", "zero=01", "neg=-0", "flag=True", "big=1e400", "f=2.5"]
    words += ["ok=true", "n=1521", "neg1=-1"]
    got = parse(Pairs, {"settings": words}, from_cli=True).settings
    assert got == {
        "python": "3.10", "v": "1e3", "zero": "01", "neg": "-0", "flag": "True",
        "big": "1e400", "f": 2.5, "ok": True, "n": 1521, "neg1": -1,
    }  # fmt: skip
    anything = ["xs=[3.10, 1]", "ys=[1,2]", 'obj={"v": 1.50}', 'o2={"v":1.5}', "nil=null"]
    assert parse(Pairs, {"anything": anything}, from_cli=True).anything == {
        "xs": "[3.10, 1]",
        "ys": [1, 2],
        "obj": '{"v": 1.50}',
        "o2": {"v": 1.5},
        "nil": None,
    }


def test_cli_mapping_keeps_json_nested_too_deep_to_read_as_text():
    """JSON nested past Python's recursion limit raises RecursionError, no ValueError: as a
    KEY=VALUE word's VALUE it is kept as the text, as any value JSON can't read, never a
    crash. One word read as the whole mapping is refused as nested too deep, as the same value
    given in Python is."""
    deep = "[" * 100_000 + "]" * 100_000
    got = parse(Pairs, {"anything": [f"deep={deep}", "n=1"]}, from_cli=True).anything
    assert got == {"deep": deep, "n": 1}
    in_python = err({"anything": {"v": _nested(5000, _in_list)}}, Pairs)
    for text in ('{"v": ' + deep + "}", '{"v": ' + "[" * 1500 + "]" * 1500 + "}"):
        e = err({"anything": text}, Pairs, from_cli=True)  # too deep to read, or to take
        assert (e.message, e.hint) == (in_python.message, in_python.hint)
        # a terminal asks again, saying why
        assert (
            cli_mismatch(text, Mapping[str, Any])
            == f"lists or mappings nested deeper than {MAX_NESTING}"
        )


def _in_list(value: Any) -> list[Any]:
    return [value]


def _in_tuple(value: Any) -> tuple[Any, ...]:
    return (value,)


def _in_mapping(value: Any) -> dict[str, Any]:
    return {"k": value}


def _nested(levels: int, wrap: Callable[[Any], Any]) -> Any:
    """`levels` containers, each `wrap` around the next: `[[]]` is 2."""
    value = wrap(None)
    for _ in range(levels - 1):
        value = wrap(value)
    return value


@dataclass(frozen=True, kw_only=True)
class Holder(Config):
    data: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class Held(Params):
    holder: Holder | None = None


@pytest.mark.parametrize("wrap", [_in_list, _in_tuple, _in_mapping])
def test_a_value_nested_deeper_than_the_bound_is_invalid_params_never_a_recursion_error(wrap):
    """Walks of a value (its secrets, what run history keeps, a ticket's JSON) recurse, and
    Python stops one about 1000 frames down, fewer in a deep stack (a child call, a notebook's
    kernel): a value nests at most MAX_NESTING lists, tuples, sets, mappings or configs, and
    one nested deeper is refused before anything walks it. The mapping is one level."""
    kept = parse(Pairs, {"anything": {"v": _nested(MAX_NESTING - 1, wrap)}})
    assert secret_values(kept) == set() and sanitize(kept)["anything"]["v"]
    for levels in (MAX_NESTING, 5000):
        e = err({"anything": {"v": _nested(levels, wrap)}}, Pairs)
        assert f"`anything`: lists or mappings nested deeper than {MAX_NESTING}" in e.message
        assert f"at most {MAX_NESTING}" in e.hint
    e = err({"holder": Holder(data={"v": _nested(5000, wrap)})}, Held)  # a config: a level
    assert "`holder`: lists or mappings nested deeper than" in e.message


def test_an_operation_refuses_a_value_it_reads_from_text_as_parse_refuses_one_too_deep():
    """JSON an operation was given as text (lookups' --json-value) is text to `parse`: the
    operation checks what it reads with `nested_too_deep` and refuses it with `too_deep`, in
    `parse`'s own words."""
    assert not nested_too_deep(_nested(MAX_NESTING, _in_list))
    assert nested_too_deep(_nested(MAX_NESTING + 1, _in_list))
    by_parse = err({"anything": _nested(MAX_NESTING + 1, _in_list)}, Pairs)
    mine = too_deep(Pairs, "anything")
    assert (mine.code, mine.category) == ("INVALID_PARAMS", ErrorCategory.INVALID_INPUT)
    assert mine.message == by_parse.message and by_parse.hint.startswith(mine.hint)


def test_a_value_that_holds_itself_is_nested_too_deep():
    loop: list[Any] = []
    loop.append(loop)
    assert "nested deeper than" in err({"anything": {"v": loop}}, Pairs).message


@pytest.mark.parametrize("words", [["host"], ["=s3cret"], ["host=s3cret", "port"], ["ok=[1]"]])
def test_cli_mapping_refuses_other_words_with_both_forms_in_the_hint(words):
    with pytest.raises(HandlerError) as e:
        parse(Pairs, {"settings": words}, from_cli=True)
    assert e.value.code == "INVALID_PARAMS" and "`settings`" in e.value.message
    assert "--settings KEY=VALUE" in e.value.hint and "--settings '{" in e.value.hint
    assert "s3cret" not in e.value.message + e.value.hint  # values are never echoed


def test_list_and_pairs_types_say_how_the_cli_takes_a_field():
    assert list_type(tuple[int, ...]) == tuple[int, ...]
    assert list_type(list[str] | None) == list[str]
    assert list_type(Sequence[str]) == Sequence[str]
    assert list_type(str) is None and list_type(Mapping[str, int]) is None
    assert list_type(Level | None) is None  # a StrEnum is text, though a str is a Sequence
    assert pairs_type(Mapping[str, int]) == Mapping[str, int]
    assert pairs_type(dict[str, Any] | None) == dict[str, Any]
    assert pairs_type(Mapping[int, str]) is None  # keys that are no text: JSON only
    assert pairs_type(Opts | None) is None  # an option block takes JSON
    either = Mapping[str, Any] | Sequence[Any] | None  # a request's body: KEY=VALUE, or JSON
    assert list_type(either) is None and pairs_type(either) == Mapping[str, Any]
    assert list_type(either | str) == Sequence[Any]  # it takes text too: words are text


def test_cli_words_for_a_mapping_or_a_list():
    either = Mapping[str, Any] | Sequence[Any] | None
    assert cli_value(['[{"id": 1}]'], either) == [{"id": 1}]
    assert cli_value(['{"id": 1}'], either) == {"id": 1}
    assert cli_value(["a=1", "b=x"], either) == {"a": 1, "b": "x"}
    assert cli_mismatch('[{"id": 1}', either) is not None  # not the list of one broken text
    assert cli_mismatch("none", either) is None


def test_cli_value_and_cli_mismatch_read_words_as_the_cli_does():
    assert cli_value(["1", "2"], tuple[int, ...]) == (1, 2)
    assert cli_value("7", int) == 7
    assert cli_mismatch("7", int) is None
    assert cli_mismatch("seven", int) == "expected int"
    assert cli_mismatch("a=1", Mapping[str, int]) is None
    pairs = "expected KEY=VALUE, such as host=db1, or one JSON object"
    assert cli_mismatch("D:/q.db", Mapping[str, Any] | None) == pairs
    assert cli_mismatch("a=x", Mapping[str, int]) != pairs  # that is one


def test_a_value_that_is_no_text_is_taken_as_it_is_among_cli_words():
    """The console reads a form's words as the CLI does, and its JSON can hold numbers too."""
    for given in ([4], (4,), ["4"]):
        assert cli_value(given, tuple[int, ...]) == (4,)
    assert cli_value([4, "5"], tuple[int, ...]) == (4, 5)
    assert cli_value([4], list[int]) == [4]
    assert parse(P, {"table": "t", "ids": [4]}, from_cli=True).ids == (4,)
    assert parse(P, {"table": "t", "opts": [{"a": 1}]}, from_cli=True).opts == {"a": 1}


@pytest.mark.parametrize(
    "raw",
    [{"ids": [None]}, {"ids": [[4]]}, {"ids": [{"a": 1}]}, {"tags": [4]}, {"tags": [None]},
     {"opts": [4]}, {"opts": ["a=1", 4]}, {"opts": [None]}],
)  # fmt: skip
def test_a_value_that_is_no_text_and_not_of_the_type_is_refused_among_cli_words(raw):
    e = err({"table": "t", **raw}, from_cli=True)
    (name,) = raw
    assert e.code == "INVALID_PARAMS" and f"`{name}`: expected" in e.message and e.hint


# -- outside paths ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class CopyInParams(Params):
    source: OutsidePath = field(metadata={"help": "A file or folder outside toft."})
    also: OutsidePath | None = None


def test_an_outside_path_field_takes_text_or_a_path_from_any_caller(tmp_path):
    for given in (str(tmp_path / "a.csv"), tmp_path / "a.csv"):
        p = parse(CopyInParams, {"source": given})
        assert isinstance(p.source, OutsidePath) and p.source.given == str(tmp_path / "a.csv")
        assert p.also is None
    p = parse(CopyInParams, {"source": "a.csv", "also": "b.csv"}, from_cli=True)
    assert (p.source.given, p.also.given) == ("a.csv", "b.csv")


def test_an_outside_path_field_refuses_anything_but_text_or_a_path():
    with pytest.raises(HandlerError) as e:
        parse(CopyInParams, {"source": 7})
    assert e.value.code == "INVALID_PARAMS" and "OutsidePath" in e.value.message


def test_run_history_keeps_an_outside_path_as_it_was_given_its_home_folder_hidden(
    tmp_path, monkeypatch
):
    """A path under the home folder holds the user's name (C:\\Users\\ann\\...): history
    keeps it with the home folder as `~`, as messages show it (`shown_home`)."""
    home = tmp_path / "Users" / "ann"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    elsewhere = tmp_path / "data" / "a.csv"
    given = {"source": str(elsewhere), "also": str(home / "Downloads" / "b.csv")}
    kept = sanitize(parse(CopyInParams, given))
    assert kept == {"source": str(elsewhere), "also": str(Path("~") / "Downloads" / "b.csv")}
    assert "ann" not in json.dumps(kept)


# -- redacting text: what a run's log and its errors keep -----------------------------------


@dataclass(frozen=True, kw_only=True)
class Sign(Params):
    user: str = "scott"
    token: str = field(default="", metadata={"secret": True})
    binds: Mapping[str, Any] = field(default_factory=dict)
    values: tuple = ()
    anything: Mapping[str, Any] | None = None
    conn: Conn | None = None
    count: int = 7


def test_sanitize_passes_each_text_it_keeps_through_scrub():
    """Run history scrubs what it keeps: a secret quoted in a plain field goes too."""
    params = parse(Sign, {"token": "tok-1111", "anything": {"note": "uses tok-1111", "n": 3}})
    kept = sanitize(params, scrub=lambda text: text.replace("tok-1111", "<redacted>"))
    assert kept["token"] == "<redacted>"
    assert kept["anything"] == {"note": "uses <redacted>", "n": 3}


def test_sanitize_scrubs_the_keys_of_a_mapping_too():
    """A secret typed where a name goes (a column of a rule) is a text it keeps as well."""

    @dataclass(frozen=True, kw_only=True)
    class Ruled(Params):
        rules: tuple[dict[str, Any], ...]

    params = Ruled(rules=({"expect": {"tok-1111": "integer", 3: "id"}},))
    kept = sanitize(params, scrub=lambda text: text.replace("tok-1111", "<redacted>"))
    assert kept == {"rules": ({"expect": {"<redacted>": "integer", 3: "id"}},)}


def test_sanitize_scrubs_nothing_that_it_leaves_out():
    """100,000 texts bound to a query were scrubbed one by one for each run, and thrown away."""

    @dataclass(frozen=True, kw_only=True)
    class Q(Params):
        sql: str
        binds: Mapping[str, Any]
        options: Mapping[str, Any]

    seen: list[str] = []

    def scrub(text: str) -> str:
        seen.append(text)
        return text

    params = Q(
        sql="select 1",
        binds={"ids": ["a-1", "a-2"], "by": {"inner": "a-3"}},
        options={"password": ["a-4"], "mode": "fast"},
    )
    kept = sanitize(params, scrub=scrub)
    assert kept == {
        "sql": "select 1",
        "binds": "<redacted>",
        "options": {"password": "<redacted>", "mode": "fast"},
    }
    assert seen == ["select 1", "password", "mode", "fast"]
    assert secret_values(params) == {"a-1", "a-2", "a-3", "a-4"}


def test_sanitize_keeps_a_configs_own_field_names():
    """A config's field names are toft's, never what the caller typed: a bind that holds one
    as its value (`host`) hides no option's name. Its values are scrubbed as any text."""
    params = parse(Connect, {"conn": Conn(host="host.example")})
    kept = sanitize(params, scrub=lambda text: text.replace("host", "<redacted>"))
    assert kept["conn"]["host"] == "<redacted>.example"
    assert set(kept["conn"]) == {f.name for f in dataclasses.fields(Conn)}


def test_sanitize_keeps_every_entry_whose_key_is_redacted():
    params = parse(Pairs, {"anything": {"tok-1": "a", "tok-2": "b", "tok-3": "c", "id": "d"}})
    kept = sanitize(params, scrub=lambda text: re.sub(r"tok-\d", "<redacted>", text))
    assert kept["anything"] == {
        "<redacted>": "a",
        "<redacted> (2)": "b",
        "<redacted> (3)": "c",
        "id": "d",
    }


def test_secret_values_are_the_values_sanitize_drops_at_any_depth():
    """Every text and number a run's history leaves out: a secret field, each bind value,
    each value under a secret's name in a mapping or a nested config. Never another value."""
    params = parse(
        Sign,
        {
            "token": "tok-1111",
            "binds": {"id": "bind-2222", "n": 33333, "flag": True, "none": None},
            "values": ("val-4444", ["val-5555"]),
            "anything": {"host": "db1", "deep": [{"Password": "pw-6666"}]},
            "conn": Conn(password="pw-7777", login=Login(api_key="key-8888")),
        },
    )
    assert secret_values(params) == {
        "tok-1111",
        "bind-2222",
        "33333",
        "val-4444",
        "val-5555",
        "pw-6666",
        "pw-7777",
        "key-8888",
    }
    assert secret_values(parse(Sign, {})) == set()  # nothing secret given, nothing to redact


@dataclass(frozen=True, kw_only=True)
class Passed(Params):
    scope: str = field(metadata={"positional": True})
    args: tuple[str, ...] = field(default=(), metadata={"positional": True, "rest": True})
    words: tuple[str, ...] = field(default=(), metadata={"positional": True})


@dataclass(frozen=True, kw_only=True)
class Typed(Params):
    lines: tuple[str, ...] | None = field(default=None, metadata={"as_typed": True})


@pytest.mark.parametrize("line", ["null", "none", '["a","b"]', "[1]", "true", "", "a"])
def test_an_as_typed_fields_words_are_text_from_the_cli(line):
    """A sample line is what was typed: no list, no None, however it reads."""
    for given in (line, [line]):  # one positional word, or a repeated flag
        assert parse(Typed, {"lines": given}, from_cli=True).lines == (line,)
    assert parse(Typed, {"lines": [line, "b"]}, from_cli=True).lines == (line, "b")
    assert parse(Typed, {"lines": None}).lines is None  # Python's None is no word
    with pytest.raises(HandlerError):
        parse(Typed, {"lines": line})  # Python gives a list


def test_a_rest_field_keeps_the_words_as_given_from_the_cli():
    """What an operation passes on to a tool (`toft storage test SCOPE -k name`) is never
    read as JSON or `none`: each word reaches the tool as typed."""
    given = ['["a", "b"]']
    assert parse(Passed, {"scope": "p", "args": given}, from_cli=True).args == ('["a", "b"]',)
    assert parse(Passed, {"scope": "p", "words": given}, from_cli=True).words == ("a", "b")
    assert parse(Passed, {"scope": "p", "args": ["none"]}, from_cli=True).args == ("none",)
    (rest,) = [f for f in describe(Passed) if f.rest]
    assert rest.name == "args"


def test_each_problem_is_told_by_its_field_in_the_words_parse_uses():
    @dataclass(frozen=True, kw_only=True)
    class P(Params):
        name: str
        size: int = 1
        level: Literal["low", "high"] = "low"

    raw = {"size": "many", "level": "hihg", "sise": "2"}
    found = {p.field: p for p in problems_in(P, raw, from_cli=True)}
    assert {name: p.kind for name, p in found.items()} == {
        "name": Wrong.MISSING, "size": Wrong.TYPE, "level": Wrong.TYPE, "sise": Wrong.UNKNOWN,
    }  # fmt: skip
    assert "--size 1" in found["size"].fix and "high" in found["level"].fix
    assert "size" in found["sise"].fix and "Pass `name`" in found["name"].fix
    assert "many" not in repr(found) and "hihg" not in repr(found)
    with pytest.raises(HandlerError) as e:
        parse(P, raw, from_cli=True)
    for p in found.values():
        assert p.message in e.value.message and p.fix in e.value.hint
    assert problems_in(P, {"name": "x", "size": "2"}, from_cli=True) == []


@dataclass(frozen=True, kw_only=True)
class Counted(Params):
    """A call whose values may be date words, which count from its `on`."""

    values: Mapping[str, Any] = field(default_factory=dict, metadata={"day_words": "on"})
    on: str | None = None


@dataclass(frozen=True, kw_only=True)
class CountedAnyway(Counted):
    on: str | None = field(default=None, metadata={"day_always": True})


THAT_DAY = date(2026, 12, 29)


@pytest.mark.parametrize("given", [None, "@today", " @Today "])
@pytest.mark.parametrize(
    "values", [{"a": "@month"}, {"a": [1, "@today-7"]}, {"no name!": "@yesterday"}]
)
def test_a_call_with_a_date_word_has_the_day_it_is_made_on(values, given):
    params, days = on_day(Counted(values=values, on=given), THAT_DAY)
    assert params.on == "2026-12-29" and days == {"on"} and unused_days(params) == []


@pytest.mark.parametrize("given", [None, "@today"])
@pytest.mark.parametrize("values", [{}, {"a": "x", "b": "@@today", "c": 7}, {"@today": "x"}])
def test_a_call_without_one_has_no_day_and_is_the_same_call_tomorrow(values, given):
    params, days = on_day(Counted(values=values, on=given), THAT_DAY)
    assert params == Counted(values=values) and not days and unused_days(params) == []


@dataclass(frozen=True, kw_only=True)
class Written(Counted):
    """Such a call that writes a file."""

    to_dir: str | None = None
    to_name: str | None = None


@pytest.mark.parametrize("target", [{"to_name": "o_{date}.csv"}, {"to_dir": "in/{date}"}])
def test_a_call_whose_file_is_named_by_the_day_has_one_and_uses_it(target):
    """So the call made again another day makes that day's file and not another one."""
    params, days = on_day(Written(**target), THAT_DAY)
    assert params.on == "2026-12-29" and days == {"on"}
    assert unused_days(Written(on="2026-02-02", **target)) == []
    assert named_by_day(params) == named_by_day(target) == list(target)
    plain = Written(to_dir="in", to_name="o_{time}.csv")
    assert on_day(plain, THAT_DAY)[0].on is None and named_by_day(plain) == []


def test_a_day_that_was_given_stays_and_is_told_when_nothing_counts_from_it():
    params, days = on_day(Counted(values={"a": "x"}, on="2026-02-02"), THAT_DAY)
    assert params.on == "2026-02-02" and not days and unused_days(params) == ["on"]
    assert unused_days(Counted(values={"a": "@today"}, on="2026-02-02")) == []


def test_what_a_call_names_may_have_words_of_its_own():
    """A pipeline's document: only its handler can tell, so the call has its day until then."""
    params, days = on_day(CountedAnyway(values={"a": "x"}), THAT_DAY)
    assert params.on == "2026-12-29" and days == {"on"}
    assert unused_days(CountedAnyway(values={}, on="2026-02-02")) == []
