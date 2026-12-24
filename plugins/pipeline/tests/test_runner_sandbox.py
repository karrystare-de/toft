"""What a step's SQL can't reach. `raw` runs any text of the test's as a step's SELECT, as the
`sql` step will, so these are the attacks a pipeline's author, or a filter that got past the
expression language, could try: a file outside the run's temp scope, the network, the
environment, an extension, a setting, another database."""

from __future__ import annotations

import http.server
import json
import threading
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pytest

from toft.core.dsl import Compiled
from toft.core.errors import HandlerError
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch.values import temp_scope
from toft.testing import LINK_KINDS, folder_link
from toft_pipeline.types.duckdb import engine

from .conftest import ok, refused
from .running import Look, lake_files, orders, run, temp_scopes

SECRET = "SECRET-SENTINEL-19ad"
# the run's temp scope, as a query can find it out
RUN_FOLDER = r"regexp_extract(current_setting('temp_directory'), '^.*scopes[\\/][^\\/]+')"
LAKE = ("lake", {"table": "sales.orders"})


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    """A folder of the user's own, with a secret in a file of each kind."""
    folder = tmp_path / "outside"
    folder.mkdir()
    table = pa.table({"id": [1], "secret": [SECRET]})
    pq.write_table(table, folder / "own.parquet")
    pacsv.write_csv(table, folder / "own.csv")
    (folder / "own.txt").write_text(SECRET, encoding="utf-8")
    return folder


def raw(s: Any, sql: str) -> Any:
    return run(s, LAKE, ("raw", {"sql": sql}))


def tried(s: Any, sql: str) -> set[str]:
    """The codes a step with this SQL failed with; nothing of what it reached for is in the
    result, the run's record or its log."""
    res = raw(s, sql)
    assert not res.ok, sql
    shown = s.dispatch("runs.show", run_id=res.run_id).raise_for_error().report
    log = s.dispatch("runs.log", run_id=res.run_id)
    kept = json.dumps([res.to_dict(), json.loads(json.dumps(dict(shown)))])
    assert SECRET not in kept + json.dumps(log.to_dict()), sql
    assert temp_scopes(s) == []
    return {e.code for e in res.errors}


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM read_csv('{out}/own.csv')",
        "SELECT * FROM read_text('{out}/own.txt')",
        "SELECT * FROM read_blob('{out}/own.txt')",
        "SELECT * FROM read_parquet('{out}/own.parquet')",
        "SELECT * FROM '{out}/own.parquet'",
        "SELECT * FROM glob('{out}/*')",
        "SELECT * FROM parquet_metadata('{out}/own.parquet')",
        "SELECT * FROM query('SELECT * FROM read_text(''{out}/own.txt'')')",
        "SELECT (SELECT content FROM read_text('{out}/own.txt')) AS a FROM {0}",
        "SELECT * FROM read_text('{home}/tenants.sqlite')",
        "SELECT * FROM read_text(current_setting('temp_directory') || '/../../../../../'"
        " || 'tenants.sqlite')",
        "SELECT * FROM read_text('../own.txt')",
        "SELECT * FROM read_csv('http://127.0.0.1:{port}/own.csv')",
        "SELECT * FROM read_parquet('s3://bucket/own.parquet')",
    ],
)
def test_no_file_outside_the_run_and_no_network(lakes, outside, sql):
    asked = []

    class Ears(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked.append(self.path)
            self.send_error(404)

        do_HEAD = do_GET

        def log_message(self, *args: Any) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Ears)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        places = {"out": outside, "home": toft_home(), "port": server.server_port}
        for name, place in places.items():
            sql = sql.replace(f"{{{name}}}", str(place).replace("\\", "/"))
        assert tried(lakes, sql) <= {"SQL_SANDBOX_REFUSED", "SQL_ERROR"}
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
    assert asked == []


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT getenv('TOFT_SECRET_PROBE') AS a",
        "SELECT * FROM duckdb_settings() WHERE name = getenv('TOFT_SECRET_PROBE')",
    ],
)
def test_no_environment_variable(lakes, monkeypatch, sql):
    monkeypatch.setenv("TOFT_SECRET_PROBE", SECRET)
    assert tried(lakes, sql) == {"SQL_ERROR"}


@pytest.mark.parametrize(
    "statement",
    [
        "SET enable_external_access = true",
        "SET lock_configuration = false",
        "SET allowed_directories = ['{out}']",
        "PRAGMA enable_external_access",
        "RESET temp_directory",
        "INSTALL httpfs",
        "LOAD httpfs",
        "ATTACH '{out}/new.duckdb' AS other",
        "ATTACH 'sqlite:{home}/tenants.sqlite' AS other",
        "COPY (SELECT 1) TO '{out}/new.parquet'",
        "EXPORT DATABASE '{out}/all'",
        "CREATE SECRET s (TYPE s3, KEY_ID 'a', SECRET 'b')",
        "DROP VIEW s1",
    ],
)
def test_no_other_statement_runs_and_no_setting_changes(lakes, outside, statement):
    """As a step's whole text, and as one that closes the bracket the runner puts round it."""
    places = {"out": outside, "home": toft_home()}
    for name, place in places.items():
        statement = statement.replace(f"{{{name}}}", str(place).replace("\\", "/"))
    before = sorted(p.name for p in outside.iterdir())
    assert tried(lakes, statement) == {"READ_ONLY_SQL"}
    for sql in (
        f"SELECT 1 AS a) TO 'x.parquet' (FORMAT parquet); {statement}; --",  # the COPY's
        f"SELECT 1 AS a); {statement}; SELECT (1",  # the DESCRIBE's
    ):
        assert tried(lakes, sql) == {"SQL_ERROR"}  # by itself it is no SQL
    assert sorted(p.name for p in outside.iterdir()) == before
    ok(run(lakes, LAKE))  # nothing it did is left for the next run


def test_a_step_writes_no_file_but_its_own(lakes, outside):
    """Closing the runner's bracket to give COPY another target, in the run's scope or not."""
    before = lake_files(lakes)
    for target in (f"{outside}/mine.parquet", "mine.parquet"):
        for sql in (
            f"SELECT 1 AS a) TO '{target}' (FORMAT parquet) --",
            f"SELECT 1 AS a); COPY (SELECT 2 AS b) TO '{target}' (FORMAT parquet); SELECT (1",
        ):
            assert tried(lakes, sql) == {"SQL_ERROR"}
    assert not (outside / "mine.parquet").exists() and not Path("mine.parquet").exists()
    assert lake_files(lakes) == before


def test_no_statement_before_the_step_s_own_runs(tmp_path):
    """The engine's own SQL would run a smuggled one if the text were not read by itself first:
    here it could write the step's own file, the one place it may."""
    folder = temp_scope(str(tmp_path), writable=True)
    (tmp_path / "s1.parquet").unlink(missing_ok=True)
    smuggled = f"COPY (SELECT 2 AS b) TO '{tmp_path / 's1.parquet'}' (FORMAT parquet)"
    with engine.opened(folder, memory_bytes=2**28, threads=1) as files:
        with pytest.raises(HandlerError) as e:
            files.make(Compiled(f"SELECT 1 AS a); {smuggled}; SELECT (1"), {}, "s1.parquet", ())
        assert e.value.code == "SQL_ERROR" and not (tmp_path / "s1.parquet").exists()


# -- the files of others -----------------------------------------------------------------------


def test_another_run_s_temp_scope_is_not_read(lakes):
    """It lies beside this one's, in the folder of all of them."""
    others = TenantContext.at(toft_home(), "t").temp / "scopes"
    other = others / "another-run"
    other.mkdir(parents=True)
    pq.write_table(pa.table({"secret": [SECRET]}), other / "s1.parquet")
    (other / "own.txt").write_text(SECRET, encoding="utf-8")
    for sql in (
        f"SELECT * FROM read_parquet('{other}/s1.parquet')",
        f"SELECT * FROM read_text('{other}/own.txt')",
        f"SELECT * FROM glob('{others}/*/*')",
        f"SELECT * FROM read_parquet({RUN_FOLDER} || '/../another-run/s1.parquet')",
    ):
        res = raw(lakes, sql)
        refused(res, "SQL_SANDBOX_REFUSED")
        assert SECRET not in json.dumps(res.to_dict())


FIRST = {"id": "first", "op": "lake", "args": {"table": "hr.orders"}, "inputs": []}
OTHER = {"id": "other", "op": "lake", "args": {"table": "sales.orders"}, "inputs": []}


def asks(sql: str, *inputs: str) -> dict[str, Any]:
    return {"id": "asks", "op": "raw", "args": {"sql": sql}, "inputs": list(inputs)}


def test_a_step_sees_only_the_inputs_it_declares(lakes):
    """Its rows are as strict as its inputs' levels say, so it can have no others: not by the
    other step's name, not by its file, whose folder a query can find out."""
    ok(lakes.dispatch("dataset.write", orders(3), table="hr.orders"))
    for sql, code in (
        ("SELECT * FROM first", "SQL_ERROR"),
        (f"SELECT * FROM read_parquet({RUN_FOLDER} || '/first.parquet')", "SQL_SANDBOX_REFUSED"),
        (f"SELECT * FROM glob({RUN_FOLDER} || '/*')", "SQL_SANDBOX_REFUSED"),
        (f"SELECT * FROM parquet_schema({RUN_FOLDER} || '/first.parquet')", "SQL_SANDBOX_REFUSED"),
    ):
        for inputs in ((), ("other",)):
            res = run(lakes, FIRST, OTHER, asks(sql, *inputs))
            assert refused(res, code).message.startswith("step `asks`"), sql
    views = "SELECT view_name FROM duckdb_views() WHERE NOT internal"
    seen = ok(run(lakes, FIRST, OTHER, asks(views, "other"), dry_run=True))
    # its one input, by its step's id and as `input`
    assert {row["view_name"] for row in seen["samples"]["asks"]} == {"other", "input"}
    ok(
        run(
            lakes,
            FIRST,
            OTHER,
            asks("SELECT id FROM other JOIN first USING (id)", "other", "first"),
        )
    )


@pytest.mark.parametrize("names", ["", "/* one */ WHERE id IN :few"])
def test_a_step_reads_no_slice_that_it_does_not_name(lakes, names):
    """A slice's level reaches the steps that name it, so no other may read what it made: not by a
    name in a text, not by its file, and not when it reads another variable's."""
    ok(lakes.dispatch("dataset.write", orders(3), table="hr.orders"))
    slices = [
        {"id": "ids", "op": "slice", "args": {"name": "ids", "columns": ["id"]}},
        {"id": "all", "op": "slice", "args": {"name": "big"}},
    ]
    from_lake = {"name": "cuts", "from_": "hr.orders", "columns": ["id"]}
    steps = (
        FIRST,
        *({**one, "inputs": ["first"]} for one in slices),
        {"id": "lake", "op": "slice", "args": from_lake, "inputs": []},
        {"id": "few", "op": "var", "args": {"name": "few", "value": [1]}, "inputs": []},
        {"id": "ran", "op": "var", "args": {"name": "ran", "value": [1]}, "inputs": []},
        OTHER,
    )
    files = ("ids", "all", "lake", "_lake.lake", "_ran")
    reads = [f"read_parquet({RUN_FOLDER} || '/{file}.parquet')" for file in files]
    for table in (*reads, "query_table('big')", "query('SELECT * FROM big')"):
        asked = {"query": f"SELECT count(*) AS n FROM {table} {names}"}
        res = run(lakes, *steps, {"id": "asks", "op": "sql", "args": asked, "inputs": ["other"]})
        code = "SQL_SANDBOX_REFUSED" if table in reads else "SQL_ERROR"
        assert refused(res, code).message.startswith("step `asks`"), table


@pytest.mark.parametrize("kind", LINK_KINDS)
def test_a_link_in_the_temp_scope_leads_nowhere(lakes, outside, kind):
    """Something else on the machine puts a link there while the run goes on: DuckDB reads and
    writes nothing through it."""

    def plant(folder: Path) -> None:
        try:
            folder_link(folder / "way", outside, kind)
        except (OSError, NotImplementedError):
            pytest.skip(f"this system makes no {kind}")

    Look.act = plant
    for sql in (
        "SELECT * FROM read_text(current_setting('temp_directory') || '/../way/own.txt')",
        "SELECT * FROM read_parquet(current_setting('temp_directory') || '/../way/own.parquet')",
    ):
        res = run(lakes, LAKE, ("look", {}), ("raw", {"sql": sql}))
        assert not res.ok and SECRET not in json.dumps(res.to_dict())
        assert res.report["failed"] == "s3"
    assert (outside / "own.txt").exists() and temp_scopes(lakes) == []


def test_a_step_file_that_became_a_link_is_not_read(lakes, outside):
    def swap(folder: Path) -> None:
        try:
            (folder / "s2.parquet").symlink_to(outside / "own.parquet")
        except OSError:
            pytest.skip("this system lets no test make a file symlink")

    Look.act = swap
    look = {"id": "s1b", "op": "look", "inputs": ["s1"], "args": {}}
    after = {"id": "s2", "op": "filter", "inputs": ["s1"], "args": {"expr": "id > 0"}}
    res = run(lakes, LAKE, look, after)
    assert not res.ok and SECRET not in json.dumps(res.to_dict())
    assert pq.read_table(outside / "own.parquet").num_rows == 1  # nor written through


def test_the_user_s_home_is_the_run_s_own_folder(lakes, outside, monkeypatch):
    """`~`, where DuckDB keeps its secrets, is a folder in the run's temp scope."""
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(outside))
    refused(raw(lakes, "SELECT * FROM read_csv('~/own.csv')"), "SQL_ERROR")
    # as a pattern that finds nothing
    res = raw(lakes, "SELECT content FROM read_text('~/own.txt')")
    assert ok(res)["steps"][1]["rows"] == 0


def test_a_python_variable_is_no_table(lakes):
    held = pa.table({"secret": [SECRET]})
    refused(raw(lakes, "SELECT * FROM held"), "SQL_ERROR")
    assert held.num_rows == 1


def test_one_run_s_steps_are_not_the_next_s(lakes):
    ok(raw(lakes, "SELECT 1 AS id"))
    refused(run(lakes, {"id": "a", "op": "raw", "args": {"sql": "SELECT * FROM s1"}}), "SQL_ERROR")
