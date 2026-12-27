"""The words that a SQL box offers (`console/src/editor/sqlwords.ts`, ticket 125) are the engine's.
The tests of the dataset plugin ask DuckDB itself. SQLite reads a statement with each of its words
here, and what is offered on Oracle and PostgreSQL has no word that is another engine's alone."""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

PAGE = Path(__file__).parents[3] / "console" / "src" / "editor" / "sqlwords.ts"
ENGINES = ("oracle", "postgres", "sqlite", "duckdb")


def offered(engine: str) -> tuple[set[str], set[str]]:
    """The words and the functions that are offered on `engine`; those of every engine are in it."""
    text = PAGE.read_text("utf-8")
    parts = [text.split("const EVERY = {")[1], text.split(f"\n  {engine}: {{")[1]]
    return tuple(  # type: ignore[return-value]
        {
            " ".join(one.split())
            for part in parts
            for one in part.split(f"{what}: `")[1].split("`")[0].split(",")
        }
        for what in ("words", "functions")
    )


# what SQLite reads: each word that is offered on it is in one of them
SQLITE = """
select distinct a as b, null, true, false, cast(a as text) from t where a = 1 and b is not null
  or a not in (1) and a is null and a between 1 and 2 and b like 'x' and b glob 'x'
  group by a having count(*) > 1 order by a asc nulls first, b desc nulls last limit 1 offset 1;
select case when t.a = 1 then 2 else 3 end from t left join u on t.a = u.a cross join t t2;
select 1 from t join u using (a); select 1 from t inner join u using (a);
select 1 from t right join u using (a); select 1 from t full join u using (a);
with recursive w as (select 1 as a union all select a + 1 from w where a < 3) select a from w;
with w as (select 1) select 1 from w where exists (select 1) union select 1 except select 2;
select 1 intersect select 1; select current_date, current_timestamp;
select sum(a) filter (where a > 1) over (partition by b order by a rows between unbounded
  preceding and current row), sum(a) over (order by a rows between 1 preceding and
  unbounded following) from t
"""


def test_sqlite_reads_every_word_that_is_offered_on_it():
    words, functions = offered("sqlite")
    read = " ".join(SQLITE.split())
    assert [word for word in sorted(words) if not re.search(rf"\b{word}\b", read)] == []
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("create table t (a, b)")
        db.execute("create table u (a)")
        for statement in read.split(";"):
            db.execute(f"explain {statement}")
        known = {name for (name, *_) in db.execute("pragma function_list")}
    # those of mathematics are in a library that was built with them, as Python's is
    assert functions - known <= {"mod", "ceil", "floor"}


# words that one engine has and the others don't: from the documentation of each
OF_ONE = {
    "oracle": {"sysdate", "systimestamp", "dual", "rownum", "minus", "connect by", "nvl", "decode"},
    "postgres": {"distinct on", "now", "jsonb_array_elements"},
    "sqlite": {"julianday", "ifnull", "iif", "glob"},
    "duckdb": {"qualify", "exclude", "arg_max", "strptime"},
}
NOT_IN = {
    "oracle": {"limit", "ilike", "true", "false", "now", "date_trunc", "string_agg"},
    "postgres": {"nvl", "to_number", "qualify", "ifnull", "strftime", "median"},
    "sqlite": {"nvl", "to_char", "date_trunc", "ilike", "greatest", "interval", "extract"},
    "duckdb": {"nvl2", "to_date", "group_concat", "julianday"},
}


@pytest.mark.parametrize("engine", ENGINES)
def test_an_engine_is_offered_no_word_of_another(engine):
    words, functions = offered(engine)
    mine = words | functions
    assert OF_ONE[engine] <= mine
    others = {word for one in ENGINES if one != engine for word in OF_ONE[one]}
    shared = {"now"} if engine == "duckdb" else set()
    assert mine & (others - shared) == set()
    assert mine & NOT_IN[engine] == set()
