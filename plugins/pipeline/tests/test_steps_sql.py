"""The `sql` step: a person's own SELECT. It reads its inputs and nothing else, wherever it runs,
and a column that has no name of its own is refused, as DuckDB would call it by its text."""

from __future__ import annotations

import json
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from toft.core.tenant import toft_home
from toft_pipeline.document import PipelineDocument

from .conftest import ok, refused
from .running import Look, Numbers, chain, orders, run, run_over
from .stepping import SECRET, all_refuse, both_refuse, refusal, same

ORDERS = pa.table({"id": [1, 2, 3], "region": ["n", "s", "n"], "amount": [1.5, 2.0, 3.0]})


def test_sql_reads_its_input_as_input(lakes):
    query = "select region, sum(amount) as total from input group by region order by region"
    got = same(lakes, ORDERS, "sql", query=query)
    assert got.to_pydict() == {"region": ["n", "s"], "total": [4.5, 2.0]}


@pytest.mark.parametrize(
    "query",
    [
        "select * from input",
        "from input",
        "SELECT * FROM input -- a comment at its end",
        "/* one */ select id, region, amount from input;",
        "with o as (select * from input) select * from o",
        "select * from (select * from input) where id not in (select 9)",
        "select * from input union all select * from input where false",
        "with recursive r as (select 1 as n union all select n + 1 from r where n < 3) "
        "select input.* from r join input on id = n order by n",
        "table input",
    ],
)
def test_one_select_of_any_shape(lakes, query):
    assert same(lakes, ORDERS, "sql", query=query).equals(ORDERS)


def test_sql_reads_several_inputs_by_their_place(lakes):
    names = pa.table({"code": ["n", "s"], "name": ["North", "South"]})
    query = "select id, name from input_1 join input_2 on region = code order by id"
    got = same(lakes, [ORDERS, names], "sql", query=query)
    assert got.to_pydict() == {"id": [1, 2, 3], "name": ["North", "South", "North"]}


def test_sql_reads_each_input_by_its_step_s_id(lakes):
    """And a step that is called `input` is that step, but none may be called what the SQL calls
    another input by its place: it would read other rows in a run than in a direct function."""
    steps = [
        {"id": "orders", "op": "lake", "args": {"table": "sales.orders"}, "inputs": []},
        {"id": "input_1", "op": "limit", "args": {"n": 1}, "inputs": ["orders"]},
        {"id": "input", "op": "limit", "args": {"n": 2}, "inputs": ["orders"]},
    ]

    def rows(query: str, *inputs: str) -> int:
        step = {"id": "q", "op": "sql", "args": {"query": query}, "inputs": list(inputs)}
        ok(run(lakes, *steps, step, ("look", {})))
        return Look.seen[-1].table.num_rows

    everything = rows("select * from orders", "orders")
    assert everything > 2 and rows("select * from input", "orders") == everything
    assert rows("select * from input", "input_1") == 1
    assert rows("select * from input", "input") == 2
    assert rows("select * from input", "orders", "input") == 2
    assert rows("select * from input_1", "input_1", "orders") == 1
    assert rows("select * from input_2", "input_1", "orders") == everything
    query = {"query": "select * from input_1"}
    step = {"id": "q", "op": "sql", "args": query, "inputs": ["orders", "input_1"]}
    error = refusal(PipelineDocument.from_dict(chain(*steps, step)).validate)
    assert "its input 2 is the step `input_1`, and that is what its SQL calls" in error.message
    assert "Give the step `input_1` another id." in error.hint


# -- what is no SELECT over the inputs ---------------------------------------------------------


@pytest.mark.parametrize(
    "query",
    [
        "drop view input",
        "select 1 as a; select 2 as a",
        "select 1 as a; -- drop\n drop view input",
        "select 1 as a /* ; */ ; copy input to 'x.csv'",
        "copy input to 'x.csv'",
        "copy (select 1) to 'x.csv'",
        "attach 'x.duckdb' as x",
        "pragma database_list",
        "set threads = 1",
        "install httpfs",
        "load httpfs",
        "call duckdb_settings()",
        "create table t as select 1",
        "create macro m() as 1",
        "insert into input values (1)",
        "explain select 1",
        "explain analyze select * from input",
        "with t as (insert into input select * from input returning *) select * from t",
        "with t as (delete from input returning *) select * from t",
        "pivot input on region using sum(amount)",
        "select * from (pivot input on region using sum(amount))",
        "-- nothing",
        ";",
    ],
)
def test_all_but_one_select_is_refused(lakes, query, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for error in both_refuse(lakes, ORDERS, "sql", query=query):
        assert error.code == "READ_ONLY_SQL" and error.hint
    assert list(tmp_path.glob("x.*")) == []


@pytest.mark.parametrize("query", ["", "  \n\t"])
def test_a_blank_query_is_refused_as_the_pipeline_is_written(lakes, query):
    assert all_refuse(lakes, ORDERS, "sql", query=query) == "`query` is empty"


@pytest.mark.parametrize(
    ("query", "codes"),
    [
        ("select * from read_parquet('{out}/own.parquet')", {"SQL_SANDBOX_REFUSED"}),
        ("select * from '{out}/own.parquet'", {"SQL_SANDBOX_REFUSED", "SQL_ERROR"}),
        ("select content from read_text('{out}/own.txt')", {"SQL_SANDBOX_REFUSED"}),
        ("select content from read_blob('{out}/own.txt')", {"SQL_SANDBOX_REFUSED"}),
        ("select file from glob('{out}/*')", {"SQL_SANDBOX_REFUSED"}),
        ("select content from read_text('{home}/tenants.sqlite')", {"SQL_SANDBOX_REFUSED"}),
        ("select * from sqlite_scan('{home}/tenants.sqlite', 'tenants')", {"SQL_ERROR"}),
        ("select * from query('from read_text(''{out}/own.txt'')')", {"SQL_SANDBOX_REFUSED"}),
        ("select getenv('TOFT_PROBE') as a", {"SQL_ERROR"}),
        ("select * from other", {"SQL_ERROR"}),
        ("select * from t2", {"SQL_ERROR"}),
        ("select * from sales.orders", {"SQL_ERROR"}),
        ("select no_such_macro(id) as a from input", {"SQL_ERROR"}),
    ],
)
def test_sql_reaches_nothing_but_its_inputs(lakes, tmp_path, monkeypatch, query, codes):
    monkeypatch.setenv("TOFT_PROBE", SECRET)
    pq.write_table(pa.table({"a": [SECRET]}), tmp_path / "own.parquet")
    (tmp_path / "own.txt").write_text(SECRET, encoding="utf-8")
    for name, place in {"out": tmp_path, "home": toft_home()}.items():
        query = query.replace(f"{{{name}}}", str(place).replace("\\", "/"))
    for error in both_refuse(lakes, ORDERS, "sql", query=query):  # neither says the secret
        assert error.code in codes, error


@pytest.mark.parametrize(
    "query",
    [
        "select getvariable('x') as a, current_setting('home_directory') as b",
        "select database_name as n from duckdb_databases()",
        "select path as p from duckdb_databases()",
        "select name as n, value as v from duckdb_settings()",
        "select function_name as f from duckdb_functions()",
    ],
)
def test_what_duckdb_tells_of_itself_holds_nothing_of_the_owner_s(lakes, monkeypatch, query):
    """A setting names the run's own folder; none names the user's, and there is no secret."""
    monkeypatch.setenv("USERNAME", SECRET)
    monkeypatch.setenv("USERPROFILE", f"C:/Users/{SECRET}")
    monkeypatch.setenv("HOME", f"/home/{SECRET}")
    for got in (
        lakes.pipeline.sql(ORDERS, query),
        run_over(lakes, ORDERS, ("sql", {"query": query})),
    ):
        assert SECRET not in json.dumps(got.to_pylist(), default=str)


def test_there_is_no_secret_to_list(lakes):
    """A run's DuckDB looks in the run's own folder, and a direct function's has none."""
    query = "select name as n from duckdb_secrets()"
    assert run_over(lakes, ORDERS, ("sql", {"query": query})).num_rows == 0
    assert refusal(lambda: lakes.pipeline.sql(ORDERS, query)).code == "SQL_SANDBOX_REFUSED"


def test_a_literal_of_the_query_is_in_no_error_and_no_record(lakes):
    """A query is shown by its sha256, and DuckDB's words are kept without the texts in it."""
    queries = [
        f"select nope from input where region = '{SECRET}'",
        f"select '{SECRET}'::date as a",
        f"select '{SECRET}' + 1 as a",
        f"select error('{SECRET}') as a",
        f"select '{SECRET}' from input",
        f"select '{SECRET}' as a, '{SECRET}' as a from input",
    ]
    for query in queries:
        both_refuse(lakes, ORDERS, "sql", query=query)
        Numbers.held = (ORDERS,)
        res = run(lakes, ("numbers", {"n": 1}), ("sql", {"query": query}))
        assert not res.ok
        shown = lakes.dispatch("runs.show", run_id=res.run_id).raise_for_error().report
        log = lakes.dispatch("runs.log", run_id=res.run_id)
        kept = [res.to_dict(), json.loads(json.dumps(dict(shown))), log.to_dict()]
        assert SECRET not in json.dumps(kept), query


def test_a_column_no_file_keeps_is_told_without_the_texts_of_its_type(lakes):
    query = f"select {{'{SECRET}': region::enum('n', 's', '{SECRET}'), 'i': interval 1 day}} as a"
    for error in both_refuse(lakes, ORDERS, "sql", query=query + " from input"):
        assert error.code == "COLUMN_NOT_WRITTEN" and "`a` (STRUCT)" in error.message


def test_a_type_is_told_without_the_names_in_it(lakes):
    struct = pa.table({"a": [{SECRET: 1}], "b": ["x"]})
    calls = [
        *both_refuse(lakes, struct, "fill_null", columns={"a": "x"}),
        *both_refuse(lakes, struct, "trim", columns=["a"]),
        *both_refuse(lakes, [struct, pa.table({"b": ["x"], "a": ["x"]})], "union"),
    ]
    assert all("STRUCT" in error.message for error in calls)


# -- names -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "place"),
    [
        (f"select '{SECRET}' from input", "column 1 of the 1"),
        (f"select id, region || '{SECRET}' from input", "column 2 of the 2"),
        ("select id, count(*) from input group by id", "column 2 of the 2"),
        (f"select * from (select id, region = '{SECRET}' from input)", "column 2 of the 2"),
        (f"select id, '{SECRET}' from input union all select 1, 'x'", "column 2 of the 2"),
        (f"values (1, '{SECRET}')", "column 1 of the 2"),
        (f"select {{'{SECRET}': 1}}.\"{SECRET}\"", "column 1 of the 1"),
        (
            "select * from (pivot input on region in ('n', 's') using sum(amount))",
            "column 2 of the 3",
        ),
        ("select columns('(id)') as 'x_\\1' from input", "column 1 of the 1"),
    ],
)
def test_a_column_with_no_name_of_its_own_is_refused(lakes, query, place):
    for error in both_refuse(lakes, ORDERS, "sql", query=query):
        assert error.code == "COLUMN_NOT_NAMED"
        assert error.message.endswith(f"{place} it makes has no name of its own")
        assert "count(*) AS orders" in error.hint


@pytest.mark.parametrize(
    ("query", "names"),
    [
        ("select count(*) as n from input", ["n"]),
        ("select n: 1, 2 as 'm', 3 as \"a b\"", ["n", "m", "a b"]),
        ("select ID, input.Region from input", ["id", "region"]),
        ("select * exclude (id) rename (region as r) from input", ["r", "amount"]),
        ("select * replace (id + 1 as id) from input", ["id", "region", "amount"]),
        ("select columns('i|r') from input", ["id", "region"]),
        ("select * from (values (1, 2)) as t(x, y)", ["x", "y"]),
        ("with t(k) as (select 1) select * from t", ["k"]),
        ("select * from range(2)", ["range"]),
        ("select s.* from (select {'f': 1, 'g': 'x'} as s)", ["f", "g"]),
        (
            "select * from (unpivot input on id into name kind value held)",
            ["region", "amount", "kind", "held"],
        ),
        ("select max(id) as m, region from input group by all order by all", ["m", "region"]),
    ],
)
def test_a_column_with_a_name_somebody_wrote_passes(lakes, query, names):
    got = same(lakes, ORDERS, "sql", query=query)
    assert [name.lower() for name in got.column_names] == names


def test_a_field_of_a_struct_in_the_input_is_a_name(lakes):
    table = pa.table({"s": [{"f": 1, "g": {"h": "x"}}]})
    for query in ("select s.* from input", "select unnest(s, recursive := true) from input"):
        assert same(lakes, table, "sql", query=query).column_names[0] == "f"


# -- its variables -----------------------------------------------------------------------------


def asked(s: Any, query: str, table: pa.Table = ORDERS, **vars: Any) -> dict[str, list[Any]]:
    """What a `sql` step gives over `table` in a run that is given `vars`."""
    Numbers.held = (table,)
    steps = (("numbers", {"n": 1}), ("sql", {"query": query}), ("look", {}))
    try:
        run(s, *steps, vars=vars).raise_for_error()
    finally:
        Numbers.held = ()
    return Look.seen[-1].table.to_pydict()


@pytest.mark.parametrize(
    ("query", "found"),
    [
        ("select id from input where amount >= :least", [2, 3]),
        ("select id from input where amount>=:least and region=:r", [3]),
        ("select id from input where region in :rs", [1, 2, 3]),
        ("select id from input where region not in(:rs)", []),
        ("select id from input limit :one", [1]),
        ("select unnest([:one, 5]) as id", [1, 5]),
        ("select id from input where (:one = id or :one+1 = id) -- :nope", [1, 2]),
        ("select id from input where region = ':r' or id in (select v from (select 9 as v))", []),
        ("select /* :nope 'x */ id from input where 'it''s :r' <> E'\\':r'", [1, 2, 3]),
        ("select id from input where $$:nope$$ <> $a$ :nope $a$ and id = :one", [1]),
        ("select {'k':id}.k as id from input where id = :one::BIGINT", [1]),
        ("select id: id + :one from input", [2, 3, 4]),
        ("select ([10, 20, 30])[1:id] as id from input where id = :one", [[10]]),
        ("select id from input where '10:30'::time > time '09:30' and id=:one", [1]),
    ],
)
def test_a_query_reads_a_variable_outside_its_texts_and_comments(lakes, query, found):
    vars = {"least": 2, "r": "n", "rs": ["n", "s"], "one": 1}
    assert asked(lakes, query, **vars) == {"id": found}


def test_a_value_given_to_a_query_is_never_sql(lakes):
    odd = ["n' or 'a'='a", "$rs", ":r", "') or true --"]
    table = pa.table({"id": [1, 2, 3, 4], "region": odd, "r": odd})
    query = "select id from input where region = :r or r in :rs"
    assert asked(lakes, query, table, r=odd[0], rs=odd[2:]) == {"id": [1, 3, 4]}


def test_a_list_where_one_value_goes_is_one_value_or_an_error(lakes):
    query = "select id from input where id = :few"
    assert asked(lakes, query, few=[2]) == {"id": [2]}
    steps = (("numbers", {"n": 3}), ("sql", {"query": query}))
    refused(run(lakes, *steps, vars={"few": [1, 2]}), "SQL_ERROR")


@pytest.mark.parametrize(
    ("query", "said"),
    [
        ("select * from input where id > :leest", "`leest` is no variable here"),
        ("select * from input where id > :Least", "`Least` is no variable here"),
        ("select * from input where id > :least + :x", "`x` is no variable here"),
    ],
)
def test_a_query_that_names_no_variable_is_not_saved(query, said):
    steps = (("lake", {"table": "sales.orders"}), ("sql", {"query": query}))
    document = PipelineDocument.from_dict(chain(*steps, vars={"least": 1}))
    error = refusal(document.validate)
    assert error.code == "INVALID_PIPELINE" and error.message.endswith(f"`query`: {said}")
    assert "Did you mean `least`?" in error.hint or ":x" in query


def test_a_parameter_of_duckdb_s_own_is_refused(lakes):
    for query in ("select $region as r", "select $ least as r", "select ? as r", "select $1 as r"):
        said = all_refuse(lakes, ORDERS, "sql", query=query)
        assert said == "`query` has a parameter of DuckDB's own, and nothing gives it a value"
    query = "select '$a ?' as r, $$b$$ as s, a$b from (select 1 as a$b)"
    assert same(lakes, ORDERS, "sql", query=query).num_rows == 1


def test_only_a_pipeline_has_variables(lakes):
    error = refusal(lambda: lakes.pipeline.sql(ORDERS, "select * from input where id = :one"))
    assert error.code == "INVALID_PARAMS"
    assert "`query` names the variable `one`, and only a pipeline has variables" in error.message
    same(lakes, ORDERS, "sql", query="select ':one' as a, {'k':id} as b, id::text as c from input")


def test_a_list_reaches_the_query_that_names_it_and_no_other(lakes):
    """The sandbox opens a list's file for the steps that read the list."""
    folder = r"regexp_extract(current_setting('temp_directory'), '^.*scopes[\\/][^\\/]+')"
    peeks = f"select * from read_parquet({folder} || '/_few.parquet')"
    steps = (("numbers", {"n": 3}), ("sql", {"query": peeks}))
    refused(run(lakes, *steps, vars={"few": [1, 2]}), "SQL_SANDBOX_REFUSED")
    reads = f"{peeks} where v in :few"
    assert asked(lakes, reads, few=[1, 2]) == {"v": [1, 2]}


# -- its level ---------------------------------------------------------------------------------


def test_sql_of_a_step_it_does_not_declare_is_refused_so_its_level_is_its_inputs(lakes):
    """A confidential step stands beside it: neither its name nor its file is there."""
    ok(lakes.dispatch("dataset.write", orders(3), table="hr.orders"))
    first = {"id": "first", "op": "lake", "args": {"table": "hr.orders"}, "inputs": []}
    other = {"id": "other", "op": "lake", "args": {"table": "sales.orders"}, "inputs": []}
    folder = r"regexp_extract(current_setting('temp_directory'), '^.*scopes[\\/][^\\/]+')"

    def asks(query: str, *inputs: str) -> dict[str, Any]:
        return {"id": "asks", "op": "sql", "args": {"query": query}, "inputs": list(inputs)}

    for query, code in (
        ("select * from first", "SQL_ERROR"),
        (f"select * from read_parquet({folder} || '/first.parquet')", "SQL_SANDBOX_REFUSED"),
        ("select * from input_2", "SQL_ERROR"),
    ):
        refused(run(lakes, first, other, asks(query, "other")), code)
    both = asks("select first.id as id from first join other using (id)", "first", "other")
    ok(run(lakes, first, other, both, ("look", {})))
    assert Look.seen[-1].params.classification == "confidential"


def test_sql_takes_one_input_at_least(lakes):
    step = {"id": "q", "op": "sql", "args": {"query": "select 1 as a"}, "inputs": []}
    refused(run(lakes, step), "INVALID_PIPELINE")
    assert refusal(lambda: lakes.pipeline.sql(ORDERS)).hint
    assert chain(("sql", {"query": "select 1 as a"}))
