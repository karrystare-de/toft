"""A run's binds against its SQL's: what each platform calls a bind, and a refusal that names
binds and never a value."""

from __future__ import annotations

import pytest

from toft.core.errors import HandlerError
from toft.core.sql_text import bind_names, match_binds

MARKER = "hunter2-Marker"


def match(sql: str, given: dict, engine: str = "sqlite") -> dict:
    return match_binds(bind_names(sql, engine), given, platform=engine, of="the query `orders`")


def refusal(sql: str, given: dict, engine: str = "sqlite") -> HandlerError:
    with pytest.raises(HandlerError) as e:
        match(sql, given, engine)
    assert e.value.code == "BIND_MISMATCH"
    assert MARKER not in e.value.message + (e.value.hint or "")
    return e.value


@pytest.mark.parametrize(
    "engine, sql, declared",
    [
        ("sqlite", "SELECT :a, ':b', \":c\", -- :d\n /* :e */ @f, $g, :a",
         {"a": 1, "f": 2, "g": 3}),
        ("oracle", "SELECT :a, ':b', q'[:c]' -- :d\n FROM t WHERE x = :A", {"a": 1}),
        ("oracle", "SELECT JSON_OBJECT('id':id), TO_CHAR(d, 'HH24:MI:SS') FROM t", {}),
        ("postgres", "SELECT d::date, a[1:2], '12:30:00', j -> 'x:y' FROM t WHERE r = %(r)s",
         {"r": 1}),
        ("postgres", "SELECT :region", {}),
    ],
)  # fmt: skip
def test_only_what_the_platform_binds_needs_a_value(engine, sql, declared):
    assert match(sql, declared, engine) == declared
    if declared:
        refusal(sql, {}, engine)
    refusal(sql, {**declared, "b": MARKER}, engine)


def test_oracle_takes_a_name_in_any_case_and_the_others_as_written():
    assert match("SELECT :Region FROM dual", {"REGION": 1}, "oracle") == {"Region": 1}
    e = refusal("SELECT :Region FROM dual", {"region": MARKER, "REGION": MARKER}, "oracle")
    assert "bind `REGION` is given twice" in e.message
    e = refusal("SELECT :Region", {"region": MARKER})
    assert "bind `region` is not in its SQL" in e.message and "no value is given for `Region`" in (
        e.message
    )


def test_a_refusal_says_every_name_that_is_wrong_and_those_there_are():
    e = refusal("SELECT :a, :b, :c", {"a": MARKER, "d": MARKER})
    assert e.message == (
        "the binds of the query `orders` do not match its SQL: bind `d` is not in its SQL; "
        "no value is given for `b`, `c`"
    )
    assert "its SQL declares `a`, `b`, `c`" in e.hint
    assert "declares none" in refusal("SELECT 1", {"a": MARKER}).hint
    assert "%(name)s" in refusal("SELECT :a", {"a": MARKER}, "postgres").hint


def test_a_name_that_may_be_a_value_is_told_by_its_place():
    e = refusal("SELECT :a", {"a": 1, f"region = '{MARKER}'": 2, 3: MARKER})
    assert "bind 2 is not in its SQL" in e.message and "bind 3" in e.message


def test_a_long_list_of_names_is_cut_short():
    e = refusal("SELECT 1", {f"b{n}": MARKER for n in range(5000)})
    assert len(e.message) < 1000 and "and 4990 more" in e.message
    many = "SELECT " + ", ".join(f":b{n}" for n in range(5000))
    e = refusal(many, {})
    assert len(e.message) < 1000 and len(e.hint) < 1000


def test_duckdb_takes_a_name_in_any_case_and_says_how_a_bind_is_written_there():
    assert match("SELECT $Region, $REGION", {"region": 1}, "duckdb") == {"Region": 1}
    e = refusal("SELECT $Region", {"region": MARKER, "REGION": MARKER}, "lakes")
    assert "bind `REGION` is given twice" in e.message and "in any case" in (e.hint or "")
    e = refusal("SELECT 1 WHERE r = :region", {"region": MARKER}, "lakes")
    assert e.hint == (
        "Leave binds out: its SQL declares none. Over the lakes a bind is written $name: "
        "`:name` is none."
    )
