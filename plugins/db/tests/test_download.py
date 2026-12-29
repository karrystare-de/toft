"""db.download: the rows of a query (parquet or csv, into `to_name`) or the DDL of objects (one
`{object}.sql` each), staged in the call's temp scope and moved into place by a deferred
storage.write_file under the folder download_targets granted; and fetch_all(to=), which
plans dataset.write with the profile's level. Run inline with fake drivers."""

from __future__ import annotations

import hashlib
import io
import re
import sqlite3
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path, PurePosixPath

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pytest

import toft_db
from toft.contracts import Status
from toft.core.names import WINDOWS_NAME_RULE
from toft.core.tenant import toft_home
from toft.dispatch import files
from toft.session import TenantCommands
from toft.testing import MemorySecrets, add_profile, failed, inline_session, ok, plan_of
from toft.vault.configs import VaultConfig

from .conftest import SECRET
from .fakes import ORACLE_TYPES, PgColumn, Result

NUMBER, VARCHAR = ORACLE_TYPES["DB_TYPE_NUMBER"], ORACLE_TYPES["DB_TYPE_VARCHAR"]
ORDERS = "SELECT id, note FROM orders"


def ora_orders(n: int) -> Result:
    description = [("ID", NUMBER, 11, None, 10, 0, False), ("NOTE", VARCHAR, 40, 40, 0, 0, True)]
    return Result(description, [(Decimal(i), f"note {i}") for i in range(n)])


def exports() -> Path:
    return toft_home() / "tenants" / "t" / "files" / "exports"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def out(s) -> str:
    """Scope `exports`, a folder, internal."""
    ok(s.dispatch("storage.create", scope="exports", classification="internal"))
    return "exports"


@pytest.fixture
def orders_db(app_db) -> Path:
    with sqlite3.connect(app_db) as conn:
        conn.executemany(
            "INSERT INTO orders (id, amount, note) VALUES (?, ?, ?)",
            [(i, i + 0.5, f"note {i}") for i in range(5)],
        )
    conn.close()
    return app_db


def download(s, **params):
    return s.dispatch("db.download", **params)


# -- rows ------------------------------------------------------------------------------------


def test_the_rows_of_a_query_are_written_as_parquet_through_storage(s, erp, oracle, out):
    oracle.queries[ORDERS] = ora_orders(7)
    res = ok(download(s, profile=erp, sql=ORDERS, to_scope=out, to_dir="db",
                      to_name="orders_{date}.parquet", oracle={"arraysize": 3}))  # fmt: skip
    (row,) = res.report["files"]
    written = exports() / "db" / row["to_name"]
    data = written.read_bytes()
    assert row == {
        "source": "query", "to_scope": "exports", "to_dir": "db", "to_name": row["to_name"],
        "size": len(data), "sha256": sha(data), "action": "written",
    }  # fmt: skip
    assert row["to_name"].startswith("orders_2") and row["to_name"].endswith(".parquet")
    table = pq.read_table(written)
    assert table.column("ID").to_pylist() == list(range(7)) and res.report["rows"] == 7
    assert pq.ParquetFile(written).metadata.row_group(0).column(0).compression == "ZSTD"
    assert oracle.ran[0].fetches == [3, 3, 3, 3]  # read as it was written: 3, 3, 1, none
    assert res.classification == "internal"


def test_the_rows_of_an_sqlite_query_are_written_as_csv_with_its_options(s, local, orders_db, out):
    res = ok(
        download(
            s, profile=local, sql="SELECT id, note FROM orders ORDER BY id", format="csv",
            csv={"delimiter": ";", "encoding": "cp1252"}, to_scope=out, to_name="orders.csv",
        )
    )  # fmt: skip
    (row,) = res.report["files"]
    assert (row["to_dir"], row["to_name"], row["action"]) == ("", "orders.csv", "written")
    data = (exports() / "orders.csv").read_bytes()
    read = pacsv.read_csv(io.BytesIO(data), parse_options=pacsv.ParseOptions(delimiter=";"))
    assert read.column("id").to_pylist() == list(range(5))
    assert data.decode("cp1252").splitlines()[0] == '"id";"note"'


def test_rows_with_no_to_name_are_invalid_params_off_a_terminal(s, erp, oracle, out):
    e = failed(download(s, profile=erp, sql=ORDERS, to_scope=out), "INVALID_PARAMS")
    assert "to_name" in e.message and "--to-name" in e.hint
    assert not oracle.connections


def test_a_rows_to_name_cannot_name_a_source_it_does_not_have(s, erp, oracle, out):
    res = download(s, profile=erp, sql=ORDERS, to_scope=out, to_name="{stem}.parquet")
    assert not res.ok and "{stem}" in res.errors[0].message + res.errors[0].hint


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize(
    ("to_name", "given", "said", "ways"),
    [
        ("orders.csv", {}, "csv", ("orders.parquet", "--format csv", "format='csv'")),
        ("orders.csv", {"format": "parquet"}, "csv", ("orders.parquet", "--format csv")),
        ("ORDERS.CSV", {}, "csv", ("ORDERS.parquet", "--format csv")),
        ("a.csv.parquet", {"format": "csv"}, "parquet", ("Name it a.csv,", "--format parquet")),
        # the name in the hint keeps its fields, for a call made every day
        ("orders_{date}.csv", {}, "csv", ("orders_{date}.parquet", "--format csv")),
        # formats a query's rows are not written as: only the name can give way
        ("orders.json", {}, "json", ("orders.parquet", "parquet or csv")),
        ("orders.xlsm", {"format": "csv"}, "xlsx", ("orders.csv", "parquet or csv")),
        ("orders.sql", {}, "sql", ("orders.parquet", "parquet or csv")),
        ("ORDERS.SQL", {}, "sql", ("ORDERS.parquet", "parquet or csv")),
    ],
)  # fmt: skip
def test_a_to_name_whose_ending_is_another_formats_is_invalid_params(
    s, erp, oracle, out, to_name, given, said, ways, dry_run
):
    e = failed(download(s, profile=erp, sql=ORDERS, to_scope=out, to_name=to_name,
                        dry_run=dry_run, **given), "INVALID_PARAMS")  # fmt: skip
    assert "`to_name`" in e.message and said in e.message
    assert given.get("format", "parquet") in e.message
    assert all(way in e.hint for way in ways), e.hint
    assert ("--format" in e.hint) == (said in ("parquet", "csv"))  # never a way that is refused
    assert not oracle.connections and list(exports().rglob("*")) == []


def test_a_name_that_can_t_be_is_refused_before_the_password_is_read(postgres):
    class Watched(MemorySecrets):
        reads = 0

        def get(self, service: str, key: str) -> str | None:
            self.reads += 1
            return super().get(service, key)

    store = Watched()
    postgres.queries["SELECT 1"] = Result([PgColumn("a", 23)], [(1,)])
    vault = VaultConfig(secret_store=store)
    with inline_session("t", modules=(toft_db.MODULE,), vault=vault) as s:
        add_profile(s, "shop", "postgres", secret=SECRET,
                    settings={"host": "db2", "database": "shop", "user": "app"})  # fmt: skip
        ok(s.dispatch("storage.create", scope="exports"))
        params = {"profile": "shop", "sql": "SELECT 1", "to_scope": "exports", "to_name": "a.csv"}
        before = store.reads
        for to_name, code in (
            ("a.csv", "INVALID_PARAMS"),
            ("2026/a.csv", "INVALID_PARAMS"),
            ("{stem}.csv", "INVALID_PARAMS"),
            ("CON.csv", "INVALID_NAME"),
        ):
            failed(download(s, **{**params, "to_name": to_name}), code)
        assert store.reads == before and not postgres.connections
        ok(download(s, **params, format="csv"))
        assert store.reads > before  # what the test watches is what a download reads


@pytest.mark.parametrize("to_name", ["orders.dat", "orders", "orders.csv.gz", "orders.2026"])
def test_an_ending_no_format_has_is_kept(s, erp, oracle, out, to_name):
    oracle.queries[ORDERS] = ora_orders(1)
    (row,) = ok(download(s, profile=erp, sql=ORDERS, to_scope=out, to_name=to_name)).report["files"]
    assert row["to_name"] == to_name and (exports() / to_name).read_bytes()[:4] == b"PAR1"


@pytest.mark.parametrize("to_name", ["2026/orders.csv", "sub\\a.csv"])
def test_a_folder_in_the_name_of_another_format_is_said_first(s, erp, oracle, out, to_name):
    oracle.queries[ORDERS] = ora_orders(1)
    params = {"profile": erp, "sql": ORDERS, "to_scope": out}
    e = failed(download(s, **params, to_name=to_name), "INVALID_PARAMS")
    assert "folder" in e.message and "--format" not in e.hint and "Name it" not in e.hint
    said = dict(re.findall(r"(to_dir|to_name)='([^']+)'", e.hint))  # what it says to pass
    (row,) = ok(download(s, **params, **said)).report["files"]
    assert row["to_dir"] == said["to_dir"] and row["to_name"].endswith(".parquet")
    # the caller's own folder and name, each where the hint says: then the ending is judged
    folder, name = re.split(r"[\\/]", to_name)
    e = failed(download(s, **params, to_dir=folder, to_name=name), "INVALID_PARAMS")
    right = re.match(r"Name it (\S+),", e.hint)[1]
    (row,) = ok(download(s, **params, to_dir=folder, to_name=right)).report["files"]
    assert (row["to_dir"], row["to_name"]) == (folder, f"{PurePosixPath(name).stem}.parquet")


def test_a_field_a_query_has_not_is_said_before_the_name_s_format(s, erp, oracle, out):
    oracle.queries[ORDERS] = ora_orders(1)
    params = {"profile": erp, "sql": ORDERS, "to_scope": out}
    e = failed(download(s, **params, to_name="{stem}.csv"), "INVALID_PARAMS")
    assert "{stem}" in e.message and "--format" not in e.hint and "Name it" not in e.hint
    fields = "_".join(re.findall(r"\{\w+\}", e.hint))  # every field it says works
    assert fields == "{date}_{time}_{run_id}"
    ok(download(s, **params, to_name=f"{fields}.parquet"))


@pytest.mark.parametrize("to_name", ["CON.csv", "a:b.csv", "orders.csv.", "orders.csv "])
def test_a_name_no_file_can_have_is_said_before_its_format(s, erp, oracle, out, to_name):
    e = failed(download(s, profile=erp, sql=ORDERS, to_scope=out, to_name=to_name), "INVALID_NAME")
    assert e.hint == f"Give another name: {WINDOWS_NAME_RULE}."  # and no name that is refused
    assert not oracle.connections


@pytest.mark.parametrize(
    ("params", "word"),
    [
        ({"format": "sql"}, "format"),
        ({"objects": ("orders",)}, "one source"),
        ({"format": "csv", "parquet": {"compression": "gzip"}}, "parquet"),
    ],
)
def test_params_that_cannot_hold_are_invalid_params_while_planning(
    s, erp, oracle, out, params, word
):
    e = failed(download(s, profile=erp, sql=ORDERS, to_scope=out, to_name="o.x", **params),
               "INVALID_PARAMS")  # fmt: skip
    assert word in e.message + e.hint
    assert not oracle.connections


@pytest.mark.parametrize(
    ("params", "word"),
    [
        ({"format": "csv", "csv": {"skip_rows": 2}}, "skip_rows"),
        ({"format": "csv", "csv": {"quote": "'"}}, "quote"),
        ({"format": "csv", "csv": {"types": {"id": "int64"}}}, "types"),
        # a character a number or a date holds, which a CSV writes bare
        ({"format": "csv", "csv": {"delimiter": "-"}}, "'|'"),
        ({"format": "csv", "csv": {"null_values": ["a,b"]}}, "null_values"),
        ({"parquet": {"compression": "lzma"}}, "compression"),
    ],
)
def test_file_options_a_written_file_cannot_have_are_invalid_config_while_planning(
    s, erp, oracle, out, params, word
):
    """The option blocks' own checks (`CsvOptions.validate_for_writing`, `ParquetOptions`)."""
    e = failed(download(s, profile=erp, sql=ORDERS, to_scope=out, to_name="o.x", **params),
               "INVALID_CONFIG")  # fmt: skip
    assert word in e.message + e.hint
    assert not oracle.connections


@pytest.mark.parametrize("platform", ["oracle", "postgres", "sqlite"])
def test_bytes_in_a_csv_are_refused_by_their_type(
    s, erp, shop, local, oracle, postgres, orders_db, out, platform
):
    """Before a row is fetched where the server describes the columns, whatever the bytes are:
    a day whose bytes happen to be text wrote a file, and the next one failed."""
    sql, column = "SELECT data FROM blobs", "data"
    raw = ("data", ORACLE_TYPES["DB_TYPE_RAW"], 16, 16, None, None, True)
    oracle.queries[sql] = Result([raw], [(b"text",)])
    postgres.queries[sql] = Result([PgColumn("data", 17)], [(b"text",)])
    profile, cast = {
        "oracle": (erp, "RAWTOHEX(x)"),
        "postgres": (shop, "encode(x, 'hex')"),
        "sqlite": (local, "hex(x)"),
    }[platform]
    if platform == "sqlite":
        sql, column = "SELECT CAST(note AS BLOB) AS data FROM orders", "data"
    params = {"profile": profile, "sql": sql, "to_scope": out}
    e = failed(download(s, **params, format="csv", to_name="b.csv"), "TYPE_NOT_WRITABLE")
    assert f"`{column}`" in e.message and "csv" in e.message
    assert e.hint == (
        f"Cast it to text in the SQL, e.g. {cast}, or write the rows as Parquet (format='parquet')."
    )
    if platform != "sqlite":  # SQLite says a column's type by reading what it holds
        ran = {"oracle": oracle, "postgres": postgres}[platform].ran[-1]
        assert ran.fetches == [] and ran.closed
    assert list(exports().rglob("*")) == []
    ok(download(s, **params, to_name="b.parquet"))  # Parquet holds bytes


def test_a_csv_s_null_text_is_the_first_of_null_values(s, shop, postgres, out):
    postgres.queries["SELECT 1"] = Result([PgColumn("a", 25), PgColumn("b", 23)], [("x", None)])
    ok(download(s, profile=shop, sql="SELECT 1", format="csv", csv={"null_values": ["NA"]},
                to_scope=out, to_name="n.csv"))  # fmt: skip
    assert (exports() / "n.csv").read_text(encoding="utf-8") == '"a","b"\n"x",NA\n'


def test_an_array_is_written_as_the_text_it_is_read_as(s, shop, postgres, out):
    """No column of a database is a list: PostgreSQL's arrays are read as their text."""
    postgres.queries["SELECT 1"] = Result([PgColumn("tags", 1009)], [("{a,b}",)])
    ok(download(s, profile=shop, sql="SELECT 1", format="csv", to_scope=out, to_name="a.csv"))
    assert (exports() / "a.csv").read_text(encoding="utf-8") == '"tags"\n"{a,b}"\n'


def test_rows_are_read_only_as_a_fetch_is(s, erp, oracle, out):
    e = failed(download(s, profile=erp, sql="DELETE FROM orders", to_scope=out, to_name="o.csv",
                        format="csv"), "READ_ONLY_SQL")  # fmt: skip
    assert not oracle.connections and e.hint


def test_rows_from_a_postgres_superuser_login_are_refused_and_nothing_is_staged(
    s, shop, postgres, out
):
    postgres.superuser = True
    postgres.queries["SELECT 1 AS x"] = Result([PgColumn("x", 23)], [(1,)])
    failed(download(s, profile=shop, sql="SELECT 1 AS x", to_scope=out, to_name="x.csv",
                    format="csv"), "SUPERUSER_LOGIN")  # fmt: skip
    assert not postgres.ran and not list(exports().rglob("*"))


# -- DDL -------------------------------------------------------------------------------------


def test_format_sql_writes_one_file_per_object_named_as_the_caller_named_it(s, shop, postgres, out):
    res = ok(download(s, profile=shop, objects=("orders", 'sales."Leads"'), format="sql",
                      to_scope=out, to_dir="ddl"))  # fmt: skip
    rows = res.report["files"]
    assert [(r["source"], r["to_name"]) for r in rows] == [
        ("orders", "orders.sql"),
        ("sales.Leads", "sales.Leads.sql"),
    ]
    text = (exports() / "ddl" / "orders.sql").read_text(encoding="utf-8")
    assert "CREATE TABLE" in text and "orders" in text
    assert len(postgres.connections) == 1  # one connection for every object


def test_format_sql_of_an_sqlite_file_reads_each_object_through_its_child(s, local, app_db, out):
    res = ok(download(s, profile=local, objects=("orders", "big"), format="sql", to_scope=out,
                      to_name="{stem}_ddl{ext}"))  # fmt: skip
    assert [r["to_name"] for r in res.report["files"]] == ["orders_ddl.sql", "big_ddl.sql"]
    assert "CREATE VIEW big" in (exports() / "big_ddl.sql").read_text(encoding="utf-8")


def test_the_name_given_to_a_file_of_ddl_is_kept_whatever_its_ending(s, shop, postgres, out):
    res = ok(download(s, profile=shop, objects=("orders",), format="sql", to_scope=out,
                      to_name="leads.csv"))  # fmt: skip
    assert [r["to_name"] for r in res.report["files"]] == ["leads.csv"]
    assert "CREATE TABLE" in (exports() / "leads.csv").read_text(encoding="utf-8")


def test_one_fixed_to_name_for_several_objects_is_invalid_params(s, shop, postgres, out):
    e = failed(download(s, profile=shop, objects=("orders", "order_totals"), format="sql",
                        to_scope=out, to_name="all.sql"), "INVALID_PARAMS")  # fmt: skip
    assert "{stem}" in e.hint


# -- if_exists and dry_run -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("objects", "to_name", "folds"),
    [
        (('"a.b"', "a.b"), None, False),  # one quoted name, and a schema's object: a.b.sql
        (("orders", "orders"), None, False),
        (("orders", '"orders"'), "{stem}_{date}{ext}", False),
        (("orders", "ORDERS"), None, True),  # one file where names fold case
    ],
)
def test_objects_written_to_one_file_are_invalid_params_while_planning(
    s, shop, postgres, out, monkeypatch, objects, to_name, folds
):
    monkeypatch.setattr(files, "NAMES_FOLD_CASE", folds)
    res = download(s, profile=shop, objects=objects, format="sql", to_scope=out, to_name=to_name)
    e = failed(res, "INVALID_PARAMS")
    assert "files 1 and 2" in e.message and "to_name" in e.hint
    assert not postgres.connections


def test_objects_that_differ_in_case_are_two_files_where_names_keep_case(
    s, shop, postgres, out, monkeypatch
):
    monkeypatch.setattr(files, "NAMES_FOLD_CASE", False)
    res = ok(download(s, profile=shop, objects=("orders", '"ORDERS"'), format="sql",
                      to_scope=out, dry_run=True))  # fmt: skip
    assert [f["to_name"] for f in res.report["would_write"]] == ["orders.sql", "ORDERS.sql"]


@pytest.mark.parametrize("obj", ['"a/b"', '"a\\b"', '"sales:2026"', 'sales."q?"', '"con"'])
def test_an_object_no_file_can_be_named_after_is_invalid_params(s, shop, postgres, out, obj):
    """The file would be named after the object: a name no file may have is refused, never
    rewritten into another object's file."""
    e = failed(download(s, profile=shop, objects=(obj,), format="sql", to_scope=out),
               "INVALID_PARAMS")  # fmt: skip
    assert "object 1" in e.message and "to_name=" in e.hint
    assert not postgres.connections
    res = download(s, profile=shop, objects=(obj,), format="sql", to_scope=out, to_name="x.sql")
    assert res.errors[0].code != "INVALID_PARAMS"  # a name of its own: it is planned


def test_if_exists_fail_lists_every_file_there_while_planning(s, shop, postgres, out):
    objects = ("orders", "order_totals", "order_seq")
    ok(download(s, profile=shop, objects=objects[:2], format="sql", to_scope=out))
    connected = len(postgres.connections)
    e = failed(download(s, profile=shop, objects=objects, format="sql", to_scope=out),
               "FILE_EXISTS")  # fmt: skip
    assert "orders.sql" in e.message and "order_totals.sql" in e.message
    assert "order_seq" not in e.message and "overwrite" in e.hint and "skip" in e.hint
    assert len(postgres.connections) == connected  # refused before a runtime started
    assert not (exports() / "order_seq.sql").exists()


def test_if_exists_overwrite_replaces_and_skip_keeps_and_reports_skipped(s, erp, oracle, out):
    oracle.queries[ORDERS] = ora_orders(2)
    first = {"profile": erp, "sql": ORDERS, "to_scope": out, "to_name": "o.parquet"}
    ok(download(s, **first))
    oracle.queries[ORDERS] = ora_orders(5)
    over = ok(download(s, **first, if_exists="overwrite"))
    assert over.report["files"][0]["action"] == "overwritten"
    assert pq.read_table(exports() / "o.parquet").num_rows == 5
    oracle.queries[ORDERS] = ora_orders(9)
    skipped = ok(download(s, **first, if_exists="skip"))
    assert skipped.report["files"][0]["action"] == "skipped"
    assert pq.read_table(exports() / "o.parquet").num_rows == 5


def test_a_dry_run_lists_what_would_be_written_and_writes_nothing(s, shop, postgres, out):
    res = ok(download(s, profile=shop, objects=("orders",), format="sql", to_scope=out,
                      to_dir="ddl/{date}", dry_run=True))  # fmt: skip
    (would,) = res.report["would_write"]
    assert would["source"] == "orders" and would["to_name"] == "orders.sql"
    assert would["to_dir"].startswith("ddl/2") and would["to_scope"] == "exports"
    assert "files" not in res.report and not (exports() / "ddl").exists()
    assert not postgres.connections  # nothing is read


@pytest.mark.parametrize("platform", ["postgres", "sqlite"])
def test_a_dry_run_plans_no_driver_feature_and_fetches_no_secret(s, shop, local, out, platform):
    profile = shop if platform == "postgres" else local
    params = {"profile": profile, "objects": ("orders",), "format": "sql", "to_scope": out}
    plan = plan_of(s, "db.download", **params, dry_run=True)
    assert plan.features == ("db",)  # no driver: a dry run reads nothing
    assert not any(a.call.operation == "vault.secret" or a.secret for a in plan.answers)
    assert not plan.children  # no SQLite file is read either
    full = plan_of(s, "db.download", **params)
    assert full.features == ("db", f"db[{platform}]")


def test_a_download_into_a_scope_below_the_profiles_level_is_classification_blocked(s, oracle):
    add_profile(s, "hr", "oracle", secret=SECRET, classification="confidential",
                settings={"dsn": "db1:1521/ORCL", "user": "scott"})  # fmt: skip
    ok(s.dispatch("storage.create", scope="open", classification="internal"))
    oracle.queries[ORDERS] = ora_orders(1)
    params = {"profile": "hr", "sql": ORDERS, "to_scope": "open", "to_name": "o.parquet"}
    for more in ({}, {"dry_run": True}):  # refused while planning: nothing read or staged
        e = failed(download(s, **params, **more), "CLASSIFICATION_BLOCKED")
        assert "--allow-classification" in e.hint and "profile hr" in e.hint
        assert not oracle.connections and not list(toft_home().rglob("download-*"))
    assert not (toft_home() / "tenants" / "t" / "files" / "open" / "o.parquet").exists()
    res = ok(download(s, **params, allow_classification="confidential"))
    assert res.report["files"][0]["action"] == "written"


def test_the_staged_file_is_gone_once_the_call_ends(s, erp, oracle, out):
    oracle.queries[ORDERS] = ora_orders(3)
    ok(download(s, profile=erp, sql=ORDERS, to_scope=out, to_name="o.parquet"))
    assert list(toft_home().rglob("download-*")) == []  # staged, then moved or dropped


# -- a value of the call in the file's name --------------------------------------------------------


def the_file(res) -> tuple[str, list[str]]:
    """The one file `res` wrote, by its path in the scope, and the lines in it."""
    (row,) = ok(res).report["files"]
    path = "/".join(filter(None, (row["to_dir"], row["to_name"])))
    assert [p.relative_to(exports()).as_posix() for p in exports().rglob("*.*")] == [path]
    return path, (exports() / path).read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize(
    ("value", "to_dir", "to_name"),
    [
        (1, "", "plain.csv"),  # `1` and `part` stand in the name the file is staged under
        ("part", "", "plain.csv"),
        ("scopes", "", "plain.csv"),  # and this in the path of the call's temp folder
        (7, "", "orders-7.csv"),
        ("orders", "", "orders-7.csv"),
        ("orders-7.csv", "", "orders-7.csv"),
        ("2026", "in/2026", "plain.csv"),
        ("in/2026", "in/2026", "orders.csv"),
    ],
)
def test_a_bound_value_in_the_file_s_name_or_folder_stops_nothing(
    s, local, out, value, to_dir, to_name
):
    res = download(s, profile=local, sql="SELECT :a AS a", binds={"a": value}, format="csv",
                   to_scope=out, to_dir=to_dir, to_name=to_name)  # fmt: skip
    path = f"{to_dir}/{to_name}" if to_dir else to_name
    said = str(value) if isinstance(value, int) else f'"{value}"'
    assert the_file(res) == (path, ['"a"', said])


@pytest.mark.parametrize("target", [{"to_name": "o_{date}.csv"},
                                    {"to_dir": "{date}", "to_name": "o.csv"}])  # fmt: skip
def test_the_rows_of_a_day_go_into_that_day_s_file(s, local, out, target):
    today = datetime.now().date()
    days = {"day": today.isoformat(), "next": (today + timedelta(1)).isoformat()}  # at midnight
    res = download(s, profile=local, sql="SELECT :day AS day, :next AS next", binds=days,
                   format="csv", to_scope=out, **target)  # fmt: skip
    path, _ = the_file(res)
    assert path in [str(PurePosixPath(target.get("to_dir", ""), target["to_name"])).format(date=day)
                    for day in days.values()]  # fmt: skip


@pytest.fixture
def on(monkeypatch):
    """`on(day)`: calls are made on that day, at noon by this computer's clock."""

    def move(day: date) -> None:
        moment = datetime.combine(day, time(12, 3, 4)).astimezone(UTC).astimezone()
        monkeypatch.setattr("toft.dispatch.planner._local_now", lambda: moment)

    move(date(2026, 12, 31))
    return move


DAILY = {"format": "csv", "if_exists": "overwrite"}
OF_DAY = {"sql": "SELECT :day AS day", "binds": {"day": "@yesterday"}}
OF_NOW = {"sql": "SELECT 'x' AS day"}  # no date word: its rows are those of now


@pytest.mark.parametrize(
    ("rows", "today", "names", "says"),
    [
        # as its rows, of the day that its date words count from: also made again the next day
        (OF_DAY, None, ["2026-12-31", "2026-12-31"], "2026-12-30"),
        (OF_DAY, "2026-12-20", ["2026-12-20", "2026-12-20"], "2026-12-19"),
        (OF_NOW, "2026-12-20", ["2026-12-20", "2026-12-20"], "x"),  # the name alone uses the day
        (OF_NOW, None, ["2026-12-31", "2026-12-31"], "x"),  # so the day that was missed has its own
    ],
)
@pytest.mark.parametrize("target", [{"to_name": "o_{date}.csv"},
                                    {"to_dir": "{date}", "to_name": "o_{time}.csv"}])  # fmt: skip
def test_a_file_is_named_by_the_day_of_the_call(
    s, local, out, on, target, rows, today, names, says
):
    given = {"profile": local, "to_scope": out, **rows, **DAILY, **target}
    done = download(s, **given, today=today)
    on(date(2027, 1, 1))
    again = s.dispatch("runs.rerun", run_id=done.run_id, confirm=True)
    into = str(PurePosixPath(target.get("to_dir", ""), target["to_name"]))
    for res, day in zip((done, again), names, strict=True):
        assert [w.code for w in ok(res).warnings] == []
        (said,) = [one for one in res.report["dates"] if one["word"] == "{date}"]
        assert said == {"name": next(iter(target)), "word": "{date}", "day": day}
        path = into.format(date=day, time="120304")
        (row,) = res.report["files"]
        assert str(PurePosixPath(row["to_dir"], row["to_name"])) == path
        assert (exports() / path).read_text("utf-8").split() == ['"day"', f'"{says}"']


def test_a_failure_of_a_day_s_file_is_mended_by_that_day_s_and_no_other(s, local, out, on, app_db):
    given = {"profile": local, "to_scope": out, "sql": "SELECT id FROM later", **DAILY}
    given["to_name"] = "o_{date}.csv"

    def mended() -> list[str | None]:
        said = s.read("runs.failures", since="2020-01-01T00:00:00+00:00").report["failures"]
        return [one["ran_well"] and one["ran_well"]["run_id"] for one in said]

    first = download(s, **given)
    assert not first.ok
    with sqlite3.connect(app_db) as conn:
        conn.execute("CREATE TABLE later (id INTEGER)")
    conn.close()
    on(date(2027, 1, 1))
    ok(download(s, **given))  # the file of now
    assert mended() == [None]
    by_day = ok(download(s, **given, today="2026-12-31"))
    assert mended() == [by_day.run_id]
    again = ok(s.dispatch("runs.rerun", run_id=first.run_id, confirm=True))
    assert [f["to_name"] for f in again.report["files"]] == ["o_2026-12-31.csv"]


def test_a_day_that_neither_a_word_nor_the_file_s_name_uses_is_said(s, local, out, on):
    given = {"profile": local, "to_scope": out, **OF_NOW, **DAILY}
    done = download(s, **given, to_name="o_{time}.csv", today="2026-12-20")
    assert done.ok and [w.code for w in done.warnings] == ["DAY_NOT_USED"]


def test_a_missed_day_s_file_that_is_there_stops_its_download_alone(s, local, out, on):
    given = {"profile": local, "to_scope": out, **OF_DAY, "format": "csv",
             "to_name": "o_{date}.csv"}  # fmt: skip
    ok(download(s, **given))
    ok(download(s, **given, today="2026-12-20"))
    failed(download(s, **given, today="2026-12-20"), "FILE_EXISTS")
    on(date(2027, 1, 1))
    ok(download(s, **given))


# -- fetch_all(to=) --------------------------------------------------------------------------


def test_fetch_all_to_plans_a_dataset_write_with_the_profiles_level(s, oracle):
    add_profile(s, "hr", "oracle", secret=SECRET, classification="confidential",
                settings={"dsn": "db1:1521/ORCL", "user": "scott"})  # fmt: skip
    ok(s.dispatch("storage.create", scope="work/sales", kind="lake", classification="restricted"))
    plan = plan_of(s, "db.fetch_all", profile="hr", sql=ORDERS, to="sales.orders")
    (child,) = [c for c in plan.children if c.operation == "dataset.write"]
    assert child.params["classification"] == "confidential" and child.params["table"] == (
        "sales.orders"
    )
    oracle.queries[ORDERS] = ora_orders(4)
    res = ok(s.dispatch("db.fetch_all", profile="hr", sql=ORDERS, to="sales.orders"))
    assert res.value is None and res.report["written"]["rows"] == 4  # the write's report
    assert ok(s.dispatch("dataset.fetch_all", table="sales.orders")).value.num_rows == 4


def test_fetch_all_to_writes_an_sqlite_query_s_rows_to_a_lake_table(s, local, orders_db):
    ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
    sql = "SELECT id, amount FROM orders ORDER BY id"
    res = ok(s.dispatch("db.fetch_all", profile=local, sql=sql, to="sales.orders"))
    assert res.value is None and res.report["written"]["rows"] == 5
    table = ok(s.dispatch("dataset.fetch_all", table="sales.orders")).value
    assert table.column("id").to_pylist() == list(range(5))


def test_fetch_all_to_a_lake_below_the_profiles_level_is_classification_blocked(s, oracle):
    add_profile(s, "hr", "oracle", secret=SECRET, classification="confidential",
                settings={"dsn": "db1:1521/ORCL", "user": "scott"})  # fmt: skip
    ok(s.dispatch("storage.create", scope="work/sales", kind="lake", classification="internal"))
    oracle.queries[ORDERS] = ora_orders(4)
    e = failed(s.dispatch("db.fetch_all", profile="hr", sql=ORDERS, to="sales.orders"),
               "CLASSIFICATION_BLOCKED")  # fmt: skip
    assert "--allow-classification" in e.hint
    assert not oracle.connections  # dataset.write's plan refused it: nothing was read
    assert not oracle.connections  # refused while planning


def test_fetch_all_to_on_an_archived_tenant_is_refused_while_planning(oracle):
    store = MemorySecrets()  # the two sessions share the profile's secret
    with inline_session(
        "old", modules=(toft_db.MODULE,), vault=VaultConfig(secret_store=store)
    ) as s:
        add_profile(s, "erp", "oracle", secret=SECRET,
                    settings={"dsn": "db1:1521/ORCL", "user": "scott"})  # fmt: skip
        ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
    TenantCommands().dispatch("tenant.archive", name="old").raise_for_error()
    oracle.queries[ORDERS] = ora_orders(4)
    with inline_session(
        "old", modules=(toft_db.MODULE,), vault=VaultConfig(secret_store=store)
    ) as s:
        e = failed(s.dispatch("db.fetch_all", profile="erp", sql=ORDERS, to="sales.orders"),
                   "TENANT_ARCHIVED")  # fmt: skip
        assert not oracle.connections  # before any runtime started
        assert ok(s.dispatch("db.fetch_all", profile="erp", sql=ORDERS)).value.num_rows == 4
    assert e.hint


def test_a_download_is_one_successful_run_counting_its_rows(s, erp, oracle, out):
    oracle.queries[ORDERS] = ora_orders(2)
    res = download(s, profile=erp, sql=ORDERS, to_scope=out, to_name="o.parquet")
    assert res.status is Status.SUCCESS and res.metrics["rows"] == 2
    assert isinstance(pq.read_table(exports() / "o.parquet"), pa.Table)
