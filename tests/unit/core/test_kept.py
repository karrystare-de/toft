"""toft.core.kept: what run history kept of a call's params, read back. Each record here is what
`sanitize` really writes, through JSON as history stores it, so a new mark it makes is read here
too; a value it did not keep whole is never given back as if it had."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from toft.core.config import Config
from toft.core.kept import (
    Kept,
    Why,
    dates_in,
    holds_back,
    id_of,
    no_part,
    of_no_day,
    read_back,
    with_words,
)
from toft.core.params import Params, parse, sanitize, secret_values
from toft.core.redact import Scrubber
from toft.core.scoped_paths import Outside, OutsidePath


@dataclass(frozen=True, kw_only=True)
class Login(Config):
    user: str = "app"
    password: str | None = None


@dataclass(frozen=True, kw_only=True)
class Call(Params):
    name: str
    count: int | None = 5
    token: str | None = field(default=None, metadata={"secret": True})
    binds: Mapping[str, Any] = field(default_factory=dict)
    tags: tuple[str, ...] = field(default=(), metadata={"unrecorded": True})
    text: str | None = field(default=None, metadata={"unrecorded": True})
    settings: Mapping[str, Any] = field(default_factory=dict, metadata={"names_only": True})
    rules: tuple[Mapping[str, Any], ...] = field(default=(), metadata={"bound_keys": ("values",)})
    login: Login | dict[str, Any] | None = None
    sql: str | None = None
    file: OutsidePath | None = field(default=None, metadata={"outside": Outside()})
    files: tuple[OutsidePath, ...] = ()
    near: OutsidePath | None = field(default=None, metadata={"outside": Outside(scope_paths=True)})
    confirm: bool = False
    inner: str | None = field(default=None, metadata={"internal": True})


def record(cls: type[Params] = Call, **given: Any) -> dict[str, Any]:
    """What history holds of a call with these params."""
    params = parse(cls, {"name": "orders", **given}, caller="x")
    scrub = Scrubber(secret_values(params)).scrub
    return json.loads(json.dumps(sanitize(params, scrub=scrub), default=str))


def test_params_that_were_kept_whole_come_back_as_they_were():
    given = {"count": None, "sql": "select 1", "login": {"user": "me"}, "rules": [{"type": "x"}]}
    kept = read_back(Call, record(**given))
    assert not (kept.dropped or kept.gone or kept.inner or kept.added)
    assert parse(Call, kept.params) == parse(Call, {"name": "orders", **given})


ABSOLUTE = str(Path.cwd() / "orders.csv")


@pytest.mark.parametrize(
    ("given", "why"),
    [
        ({"token": "s3cret-token"}, Why.SECRET),
        ({"token": ""}, Why.SECRET),  # that it was empty is not said
        ({"binds": {"id": 7}}, Why.BOUND),
        ({"tags": ["a", "b"]}, Why.COUNTED),
        ({"text": "long"}, Why.COUNTED),
        ({"settings": {"host": "db1"}}, Why.NAMES),
        ({"rules": [{"type": "in", "values": [1, 2]}]}, Why.BOUND),
        ({"rules": [{"type": "in", "values": 1}]}, Why.BOUND),
        ({"login": {"user": "me", "password": "pw-1234"}}, Why.SECRET),
        ({"login": Login(password="pw-1234")}, Why.SECRET),
        ({"sql": "select * from t where password = 'x1y2z3'"}, Why.CHANGED),
        ({"sql": "copy from postgres://me:pw@db/erp"}, Why.CHANGED),
        ({"login": {"DB_PASSWORD=abcd": "x"}}, Why.CHANGED),  # a key too
        ({"file": "orders.csv"}, Why.FOLDER),
        ({"files": [ABSOLUTE, "in/orders.csv"]}, Why.FOLDER),
        ({"near": "in/orders.csv"}, Why.FOLDER),
    ],
)
def test_a_param_that_was_not_kept_whole_is_dropped_and_says_why(given, why):
    kept = read_back(Call, record(**given))
    (name,) = given
    assert {n: d.why for n, d in kept.dropped.items()} == {name: why}
    assert name not in kept.params and kept.params["name"] == "orders"


def test_a_bound_value_quoted_in_the_sql_changes_the_sql_too():
    kept = read_back(Call, record(sql="select * from t where id = 7", binds={"id": 7}))
    assert set(kept.dropped) == {"sql", "binds"}
    assert kept.dropped["sql"].kept == "select * from t where id = <redacted>"


@pytest.mark.parametrize(
    "given",
    [
        {"token": None, "binds": {}, "tags": (), "text": None, "settings": {}},
        {"text": ""},
        {"file": ABSOLUTE},
        {"file": "~/orders.csv"},
        {"near": "raw:in/orders.csv"},  # a path in a scope is taken from no folder
    ],
)
def test_nothing_and_what_says_nothing_are_no_dropped_values(given):
    kept = read_back(Call, record(**given))
    assert kept.dropped == {}
    # history hides the home a path is in as `~`, which every path param takes back
    again, first = parse(Call, kept.params), parse(Call, {"name": "orders", **given})
    if first.file is not None:
        again, first = (
            dataclasses.replace(c, file=OutsidePath(Path(c.file.given).expanduser()))
            for c in (again, first)
        )
    assert again == first


def test_a_record_of_an_older_toft_which_hid_that_nothing_was_given_drops_it():
    kept = read_back(Call, record() | {"token": "<redacted>", "binds": "<redacted>"})
    assert {n: d.why for n, d in kept.dropped.items()} == {
        "token": Why.SECRET,
        "binds": Why.BOUND,
    }


def test_a_confirmation_is_never_kept():
    assert "confirm" not in read_back(Call, record(confirm=True)).params


def test_only_an_operation_gave_an_internal_param():
    assert read_back(Call, record(inner="x")).inner == ("inner",)
    assert read_back(Call, record()).inner == ()


@dataclass(frozen=True, kw_only=True)
class Later(Params):
    """`Call` some versions later: `count` and `sql` are gone, `region` is needed, `mode` new."""

    name: str
    region: str
    mode: str = "fast"


def test_params_that_changed_since_are_told_apart():
    kept = read_back(Later, record(count=None, sql="select 1"))
    assert kept.gone == ("sql",)  # `count` was none: it said nothing that is lost now
    assert kept.dropped["region"].why is Why.NEW
    assert kept.added == ("mode",)
    assert kept.params == {"name": "orders"}


@dataclass(frozen=True, kw_only=True)
class Shown(Params):
    """A call that says what its caller saw of the thing it names."""

    name: str
    rev: int | None = None
    seen: int | None = field(default=None, metadata={"as_seen": True})
    size: int | None = field(default=None, metadata={"only_how": True})
    id: str | None = field(default=None, metadata={"revision_of": "name", "is_id": True})


def test_what_a_caller_saw_is_no_part_of_what_it_asked_for():
    """So the call is another day's too, once what it saw then is there no more. The id says which
    thing was meant, and does not get old: made again, the call is of that one or refused."""
    kept = read_back(Shown, {"name": "orders", "rev": 1, "seen": 3, "id": "01ABC"})
    assert kept == Kept(params={"name": "orders", "rev": 1, "id": "01ABC"}, added=("size",))
    assert read_back(Shown, {"name": "orders", "rev": 1, "id": "01ABC"}) == kept
    # how many rows come at a time was not asked for either, but it is kept: it never gets old
    assert read_back(Shown, {"name": "orders", "size": 50}) == Kept(
        params={"name": "orders", "size": 50}, added=("rev", "id")
    )
    assert no_part(Shown) == ("seen", "size") and no_part(Call) == ()
    assert id_of(Shown) == ("id", "name") and id_of(Call) is None


# -- date words ------------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class Dated(Params):
    """A call whose `values` may be date words, which count from its `on`."""

    name: str = "x"
    values: Mapping[str, Any] = field(
        default_factory=dict, metadata={"unrecorded": True, "bound": True, "day_words": "on"}
    )
    on: str | None = None


def dated(**values: Any) -> dict[str, Any]:
    return json.loads(json.dumps(sanitize(Dated(values=values))))


def test_a_date_word_is_kept_as_it_was_typed_and_is_no_secret():
    """Letter for letter: in a variable that is a text, it is that text again."""
    words = {"day": " @Today - 007 ", "days": ["@month", "@TODAY"]}
    record = dated(**words)
    assert record["values"] == words
    assert secret_values(Dated(values=words)) == set()
    assert read_back(Dated, record | {"on": "2026-12-24"}).params["values"] == words


@pytest.mark.parametrize("other", ["S3CRET", 7, "@todai", ["@today", "S3CRET"], None, {"a": "b"}])
def test_the_values_beside_a_date_word_are_counted(other):
    record = dated(day="@today", other=other, more="S3CRET")
    assert record["values"] == {"day": "@today", "...": "<2 values>"}
    dropped = read_back(Dated, record).dropped["values"]
    assert dropped.why is Why.BOUND and dropped.kept == record["values"]
    assert "S3CRET" in secret_values(Dated(values={"day": "@today", "other": "S3CRET"}))


def test_what_may_be_a_value_typed_for_a_name_is_not_kept_with_its_word():
    assert dated(**{"S3CRET-pw!": "@today"})["values"] == "<1 not recorded>"
    assert dated(**{"S3CRET-pw!": "@today", "a": "@today"})["values"] == {
        "a": "@today",
        "...": "<1 value>",
    }


def test_without_a_date_word_the_values_are_counted_as_ever():
    assert dated(day="2026-12-24")["values"] == "<1 not recorded>"
    assert dated()["values"] == "<0 not recorded>"


def test_who_gives_the_other_values_has_the_words_still():
    kept = read_back(Dated, dated(day="@today", month="@month", other=1))
    given = {"values": {"other": 2, "month": "2026-01-01"}, "name": "y"}
    assert with_words(Dated, kept.held, given) == {
        "values": {"day": "@today", "month": "2026-01-01", "other": 2},
        "name": "y",
    }
    assert with_words(Dated, kept.held, {"name": "y"}) == {"name": "y"}


def test_a_word_goes_back_only_into_the_values_that_may_be_one():
    """In any other mapping `@today` is a text, and what is left out of it stays out."""
    held = {"notes": {"who": "@today"}, "values": {"day": "@today"}}
    given = {"notes": {"why": "x"}, "values": {"other": 1}}
    assert with_words(Dated, held, given) == {
        "notes": {"why": "x"},
        "values": {"day": "@today", "other": 1},
    }


def test_a_call_that_is_kept_for_another_day_has_none_of_its_own():
    assert of_no_day(Dated, dated(day="@today") | {"on": "2026-12-24"})["on"] == "@today"
    assert of_no_day(Dated, dated(day="2026-12-20") | {"on": "2026-12-24"})["on"] is None


def test_a_record_says_which_day_each_of_its_date_words_was():
    record = dated(day=" @Yesterday", days=["@month", "@today-7"], other="S3CRET")
    assert [one.to_dict() for one in dates_in(Dated, record | {"on": "2026-12-24"})] == [
        {"name": "day", "word": "@yesterday", "day": "2026-12-23"},
        {"name": "days", "word": "@month", "day": "2026-12-01"},
        {"name": "days", "word": "@today-7", "day": "2026-12-17"},
    ]


def test_a_record_says_the_day_that_its_file_is_named_by():
    @dataclass(frozen=True, kw_only=True)
    class Written(Dated):
        to_dir: str | None = None
        to_name: str | None = None

    record = dated() | {"to_dir": "in", "to_name": "o_{date}.csv", "on": "2026-12-24"}
    assert [one.to_dict() for one in dates_in(Written, record)] == [
        {"name": "to_name", "word": "{date}", "day": "2026-12-24"}
    ]
    assert dates_in(Written, record | {"on": None}) == []
    assert of_no_day(Written, record)["on"] is None  # a preset's is named by the day of each run
    assert "on" not in read_back(Written, record | {"on": None}).dropped


@pytest.mark.parametrize(
    "more",
    [
        {"on": None},
        {"on": "@today"},
        {"on": "<str>"},
        {"on": "1900-01-01"},
        {"values": "<1 value>"},
    ],
)
def test_a_record_that_does_not_have_the_day_says_none(more):
    assert dates_in(Dated, dated(day="@yesterday") | {"on": "2026-12-24"} | more) == []
    assert dates_in(Dated, {"truncated": True, "bytes": 70000}) == []


@pytest.mark.parametrize("on", [{}, {"on": None}])
def test_a_word_whose_day_was_not_kept_has_to_be_given_one(on):
    """Never today's by a guess: it was another day's rows."""
    record = {name: value for name, value in dated(day="@today").items() if name != "on"} | on
    kept = read_back(Dated, record)
    assert kept.dropped["on"].why is Why.DAY and kept.dropped["on"].kept is None
    assert "on" not in kept.params and "on" not in kept.added
    assert kept.params["values"] == {"day": "@today"}
    of_presets = of_no_day(Dated, dated(day="@today"))
    for whole in (dated(day="@today") | {"on": "2026-12-24"}, of_presets, dated()):
        assert read_back(Dated, whole).dropped == {}


@pytest.mark.parametrize(
    ("given", "is_held_back"),
    [
        ({}, False),
        ({"token": "S3CRET"}, True),
        ({"binds": {"day": "2026-12-24"}}, True),
        ({"tags": ("a",)}, True),
        ({"settings": {"host": "db"}}, True),
        ({"rules": [{"type": "x", "values": [1]}]}, True),
        ({"file": "orders.csv"}, True),  # of the folder it was typed in, which is not kept
        ({"files": ("/data/a.csv", "b.csv")}, True),
        ({"files": tuple(str(Path(one).absolute()) for one in ("/data/a", "/data/b"))}, False),
        ({"file": str(Path("/data/orders.csv").absolute())}, False),
        ({"near": "raw:orders.csv"}, False),
    ],
)
def test_a_record_says_whether_it_lacks_a_value_that_the_call_had(given, is_held_back):
    """Nothing given to a field that is counted is `<0 not recorded>`, and lacks nothing."""
    assert "<0 not recorded>" in record().values()
    assert holds_back(Call, record(**given)) is is_held_back


def test_a_record_that_was_too_long_is_no_record_of_the_params():
    assert read_back(Call, {"truncated": True, "bytes": 70000}) is None
