"""`pipeline.new`: the notebook of a new pipeline runs from the top as it is, whatever it reads, and
writes to no table; and what is wrong with the answers is refused before anything is written."""

from __future__ import annotations

import builtins
import json
import re
import shlex
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pytest

from toft.cli import main
from toft.contracts import Status
from toft.core.tenant import toft_home
from toft.dispatch import Dispatcher, NullRunStore
from toft.tenants import MODULE as TENANTS
from toft.testing import act_before, add_profile, inline_session
from toft_pipeline.laid_out import as_code, literal

from .conftest import ok, refused
from .running import lake_files

QUERY = {"query": "all_orders", "profile": "local"}
RATES = {"scope": "raw", "file": "2026/rates.csv"}
CSV = "id,name\n1, a \n2,b\n"


@pytest.fixture
def orders(jobs, local) -> None:
    """Saved queries on `local`: one plain, one that asks for a value, one that finds no rows and
    one for another platform."""
    for name, sql, engine in (
        ("all_orders", "SELECT * FROM orders", "sqlite"),
        ("of_region", "SELECT * FROM orders WHERE region = :region", "sqlite"),
        ("none", "SELECT id, amount FROM orders WHERE id > 100", "sqlite"),
        ("elsewhere", "SELECT 1 FROM dual", "oracle"),
    ):
        ok(jobs.dispatch("query.save", name=name, sql=sql, engine=engine))


@pytest.fixture
def rates(raw) -> None:
    raw(RATES["file"], CSV)


def new(s: Any, name: str = "orders_month", table: str = "sales.orders_month", **more: Any) -> Any:
    return s.dispatch("pipeline.new", name=name, table=table, **more)


def look(s: Any, **given: Any) -> dict[str, Any]:
    return ok(s.read("pipeline.new_look", **given))


def files() -> Path:
    return toft_home() / "tenants/t/files"


def folder() -> Path:
    return files() / "notebooks"


def notebooks() -> list[str]:
    return sorted(p.name for p in folder().rglob("*") if p.is_file())


def code(path: str | Path) -> list[str]:
    cells = json.loads(Path(path).read_text(encoding="utf-8"))["cells"]
    return ["".join(c["source"]) for c in cells if c["cell_type"] == "code"]


def text(path: str | Path) -> str:
    cells = json.loads(Path(path).read_text(encoding="utf-8"))["cells"]
    return "\n\n".join("".join(c["source"]) for c in cells if c["cell_type"] == "markdown")


class Kernel:
    """Runs a notebook's cells in order on the session `s`, which its `toft.init()` opens."""

    def __init__(self, s: Any) -> None:
        self.asked: list[dict[str, Any]] = []
        toft = SimpleNamespace(init=lambda **how: self.asked.append(how), pipeline=s.pipeline)
        real = builtins.__import__

        def imported(name: str, *more: Any) -> Any:
            return toft if name == "toft" else real(name, *more)

        self.names: dict[str, Any] = {"__builtins__": {**vars(builtins), "__import__": imported}}

    def run(self, cell: str) -> Any:
        """The cell's last line is shown, as a notebook does."""
        *before, last = cell.splitlines()
        exec("\n".join(before), self.names)
        try:
            shown = compile(last, "last line", "eval")
        except SyntaxError:
            return exec(last, self.names)
        return eval(shown, self.names)


def put(path: Path, table: pa.Table) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".parquet":
        pq.write_table(table, path)
    elif path.suffix == ".xlsx":
        from openpyxl import Workbook

        book = Workbook()
        book.active.append(table.column_names)
        for row in table.to_pylist():
            book.active.append(list(row.values()))
        book.save(path)
    elif path.suffix == ".csv":
        pacsv.write_csv(table, path)
    elif path.suffix == ".json":
        path.write_text(json.dumps(table.to_pylist()), encoding="utf-8")
    else:
        lines = [json.dumps(row) + "\n" for row in table.to_pylist()]
        path.write_text("".join(lines), encoding="utf-8")


SOME = pa.table({"id": [1, 2], "name": [" a ", "Đơn"], "price": [1.5, None]})
NUMBERS = pa.table({"id": pa.array([1, 2], pa.int64())})
FILES = {
    "2026/rates.csv": SOME, "none.csv": SOME.slice(0, 0), "numbers.csv": NUMBERS,
    "rates.xlsx": SOME, "rates.parquet": SOME, "none.parquet": SOME.slice(0, 0),
    "rates.json": SOME, "rates.jsonl": SOME, "it's Đơn, {no} 100%.csv": SOME,
}  # fmt: skip


# -- the notebook runs as it is ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "rows"),
    [
        ({"query": "all_orders"}, 5),
        ({"query": "of_region"}, 0),
        ({"query": "none"}, 0),
        *(({"file": name}, table.num_rows) for name, table in FILES.items()),
    ],
    ids=lambda one: next(iter(one.values())) if isinstance(one, dict) else "",
)
def test_it_runs_from_the_top_as_it_is_and_writes_to_no_table(jobs, orders, raw, source, rows):
    raw("x.txt", "")
    if "file" in source:
        put(files() / "raw" / source["file"], FILES[source["file"]])
    source = {"profile": "local", **source} if "query" in source else {"scope": "raw", **source}
    before = lake_files(jobs)
    report = ok(new(jobs, **source))
    assert ok(jobs.dispatch("pipeline.list"))["pipelines"] == []
    assert lake_files(jobs) == before and notebooks() == ["orders_month.ipynb"]
    kernel, cells = Kernel(jobs), code(report["path"])
    assert [cell.splitlines()[-1] for cell in cells[-2:]] == [
        "p.dry_run()" if source.get("query") != "of_region" else 'p.dry_run(vars={"region": None})',
        "p.save()",
    ]
    *_, dry = [kernel.run(cell) for cell in cells[:-1]]
    assert kernel.asked == [{}]
    assert dry.dry_run and [step["rows"] for step in dry.steps][-1] == rows
    assert ok(jobs.dispatch("pipeline.list"))["pipelines"] == []  # until the last cell
    kernel.run(cells[-1])
    (kept,) = ok(jobs.dispatch("pipeline.list"))["pipelines"]
    assert kept["name"] == "orders_month"
    assert ok(jobs.dispatch("pipeline.runs", name="orders_month"))["runs"] == []
    assert lake_files(jobs) == before


def test_the_real_run_makes_the_table_and_the_next_one_adds_to_it(jobs, orders):
    kernel = Kernel(jobs)
    report = ok(new(jobs, **QUERY))
    for cell in code(report["path"]):
        kernel.run(cell)
    kernel.run("p.run()")
    assert "is new: the first run makes it" in text(report["path"])
    assert look(jobs, table="sales.orders_month")["rows"] == 5
    kernel.run("p.run()")
    known = look(jobs, table="sales.orders_month")
    assert (known["there"], known["rows"], known["written_by"]) == (True, 10, ["orders_month"])
    later = ok(new(jobs, name="more", **QUERY))
    assert later["new_table"] is False
    assert "is there already, and a run adds its rows to it" in text(later["path"])


def test_the_query_s_values_are_asked_for_where_they_are_given(jobs, orders):
    report = ok(new(jobs, query="of_region", profile="local"))
    cells = code(report["path"])
    assert 'binds={"region": None}' in cells[1]
    assert "The query asks for `region`." in text(report["path"])
    assert "`p.run(region=...)`" in text(report["path"])
    kernel = Kernel(jobs)
    for cell in [*cells[:-2], cells[-2].replace("None", '"EU"')]:
        dry = kernel.run(cell)
    assert [step["rows"] for step in dry.steps][-1] == 3


def test_a_profile_s_environment_is_named_and_production_is_said(jobs, orders, app_db):
    for name, environment in (("erp-prod", "prod"), ("erp-uat", "uat")):
        settings = {"path": str(app_db)}
        add_profile(jobs, name, "sqlite", settings=settings, environment=environment)
    live = ok(new(jobs, table="hr.live", query="all_orders", profile="erp-prod"))
    assert 'toft.init(environment="prod")' in code(live["path"])[0]
    assert "**This is production.** The profile `erp-prod`" in text(live["path"])
    kernel = Kernel(jobs)
    kernel.run(code(live["path"])[0])
    assert kernel.asked == [{"environment": "prod"}]
    tested = ok(new(jobs, name="tested", query="all_orders", profile="erp-uat"))
    assert 'toft.init(environment="uat")' in code(tested["path"])[0]
    assert "production" not in text(tested["path"])


@pytest.mark.parametrize("value", ["it's", 'a "b"', "both ' and \"", "back\\slash", "Đơn\nb", "`x"])
def test_what_a_person_named_is_a_literal_in_code_and_code_in_text(value):
    assert eval(literal(value)) == value
    assert "\n" not in literal(value)
    fence = as_code(value)
    assert value in fence and fence[0] == fence[-1] == "`"
    assert literal({"a": None}) == '{"a": None}'


def test_the_readme_s_commands_make_one_each(jobs, app_db, rates, monkeypatch, capsys):
    readme = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    (block,) = [b for b in re.findall(r"(?s)```sh\n(.*?)```", readme) if "pipeline new" in b]
    add_profile(jobs, "erp", "sqlite", settings={"path": str(app_db)})
    ok(jobs.dispatch("query.save", name="orders_by_day", sql="SELECT 1", engine="sqlite"))
    monkeypatch.setenv("TOFT_TENANT", "t")
    for line in block.splitlines():
        assert main(shlex.split(line)[1:]) == 0, capsys.readouterr().err
    assert notebooks() == ["orders_month.ipynb", "rates.ipynb"]


def test_an_archived_tenant_gets_none(jobs, orders):
    with Dispatcher(None, {}, NullRunStore()) as tenants:
        tenants.register(TENANTS)
        tenants.dispatch("tenant.archive", name="t").raise_for_error()
    with inline_session() as s:
        refused(new(s, **QUERY), "TENANT_ARCHIVED")
    assert not folder().exists()


# -- refused before anything is written -------------------------------------------------------


@pytest.mark.parametrize(
    ("wrong", "param", "code"),
    [
        ({"name": "Orders Month"}, "name", "INVALID_NAME"),
        ({"name": ""}, "name", "INVALID_NAME"),
        ({"name": "con"}, "name", "INVALID_NAME"),
        ({"name": "aux.codes"}, "name", "INVALID_NAME"),
        ({"name": "../orders"}, "name", "INVALID_NAME"),
        ({"name": "a" * 101}, "name", "INVALID_NAME"),
        ({"query": "nope"}, "query", "QUERY_NOT_FOUND"),
        ({"query": None}, "query", "VALUE_REQUIRED"),
        ({"query": "elsewhere"}, "profile", "ENGINE_MISMATCH"),
        ({"profile": "nope"}, "profile", "PROFILE_NOT_FOUND"),
        ({"profile": None}, "profile", "VALUE_REQUIRED"),
        ({"query": None, "profile": None}, "query", "VALUE_REQUIRED"),
        ({"scope": "raw"}, "scope", "INVALID_PARAMS"),
        ({"file": "a.csv"}, "file", "INVALID_PARAMS"),
        ({"table": "orders"}, "table", "INVALID_NAME"),
        ({"table": ""}, "table", "INVALID_NAME"),
        ({"table": "sales.a b"}, "table", "INVALID_NAME"),
        ({"table": "nope.orders"}, "table", "LAKE_NOT_FOUND"),
        ({"table": "sales.orders@0"}, "table", "TABLE_VERSION_INVALID"),
    ],
)
def test_a_wrong_answer_is_refused_at_its_param(jobs, orders, wrong, param, code):
    given = {"name": "orders_month", "table": "sales.orders_month", **QUERY, **wrong}
    error = refused(jobs.dispatch("pipeline.new", **given), code)
    assert error.param == param and error.hint and "child run" not in error.hint
    assert not folder().exists()


@pytest.mark.parametrize(
    ("wrong", "param", "code"),
    [
        ({"scope": "nope"}, "scope", "SCOPE_NOT_FOUND"),
        ({"scope": None}, "scope", "VALUE_REQUIRED"),
        ({"file": None}, "file", "VALUE_REQUIRED"),
        ({"file": "2026/rate.csv"}, "file", "FILE_NOT_FOUND"),
        ({"file": "2026"}, "file", "FORMAT_REQUIRED"),
        ({"file": "days.csv"}, "file", "INVALID_PARAMS"),
        ({"file": "2026/*.csv"}, "file", "INVALID_PARAMS"),
        ({"file": "rates.xml"}, "file", "INVALID_PARAMS"),
        ({"file": "../rates.csv"}, "file", "PATH_OUTSIDE_SCOPE"),
        ({"file": "C:/rates.csv"}, "file", "INVALID_PARAMS"),
        ({"file": ""}, "file", "INVALID_PARAMS"),
    ],
)
def test_a_wrong_file_is_refused_at_its_param(jobs, rates, raw, wrong, param, code):
    raw("rates.xml", "<a><b/></a>")
    raw("days.csv/one.csv", CSV)
    error = refused(new(jobs, **{**RATES, **wrong}), code)
    assert error.param == param and error.hint
    assert not folder().exists()


def test_everything_that_is_wrong_is_told_at_once(jobs, orders):
    result = new(jobs, name="A b", query="nope", profile="nah", table="no.x")
    assert result.status is Status.FAILED
    assert [e.param for e in result.errors] == ["name", "query", "profile", "table"]
    assert not folder().exists()


def test_a_name_that_a_pipeline_has_or_a_notebook_is_taken(jobs, orders):
    kernel = Kernel(jobs)
    for cell in code(ok(new(jobs, **QUERY))["path"]):
        kernel.run(cell)
    error = refused(new(jobs, **QUERY), "PIPELINE_EXISTS")
    assert error.param == "name"
    (folder() / "Orders_Month_2.ipynb").write_text("mine", encoding="utf-8")
    said = refused(new(jobs, name="orders_month_2", **QUERY), "FILE_EXISTS")
    # the one that is there, by its own name: a file system may tell the two apart
    assert said.param == "name" and "notebook open Orders_Month_2.ipynb" in said.hint
    assert "notebooks/Orders_Month_2.ipynb is there" in said.message
    assert notebooks() == ["Orders_Month_2.ipynb", "orders_month.ipynb"]
    (problem,) = look(jobs, name="orders_month")["problems"]
    assert (problem["code"], problem["use"]) == ("PIPELINE_EXISTS", ["orders_month_3"])


def test_of_two_at_one_moment_the_second_is_refused(jobs, orders, monkeypatch):
    from toft.notebook.handlers import Write

    path = folder() / "orders_month.ipynb"

    def another() -> None:
        path.parent.mkdir(exist_ok=True)
        path.write_text("mine", encoding="utf-8")

    act_before(monkeypatch, Write, "on_handle", another)
    assert refused(new(jobs, **QUERY), "FILE_EXISTS").param == "name"
    assert path.read_text(encoding="utf-8") == "mine" and notebooks() == [path.name]


def test_a_lake_that_may_not_hold_it_is_refused_as_the_dry_run_would(jobs, orders, app_db):
    settings = {"path": str(app_db)}
    add_profile(jobs, "pay", "sqlite", settings=settings, classification="confidential")
    error = refused(new(jobs, query="all_orders", profile="pay"), "CLASSIFICATION_BLOCKED")
    assert error.param == "table" and "A lake that holds it: hr." in error.hint
    known = look(jobs, name="pay_month", query="all_orders", profile="pay", table="sales.x")
    assert known["follows"] == "hr.pay_month" and known["problems"][0]["use"] == ["hr.x"]
    kernel = Kernel(jobs)
    report = ok(new(jobs, table="hr.pay", query="all_orders", profile="pay"))
    dry = [kernel.run(cell) for cell in code(report["path"])][-2]
    assert dry.dry_run


def test_nothing_of_personal_s_goes_into_a_tenant_s(jobs, orders, raw):
    with inline_session("personal") as personal:
        ok(personal.dispatch("query.save", name="mine", sql="SELECT 1", engine="sqlite"))
        add_profile(personal, "own", "sqlite", settings={"path": "D:/none.db"})
        ok(personal.dispatch("storage.create", scope="files"))
        ok(personal.dispatch("storage.create", scope="lake", kind="lake"))

    def at(**given: Any) -> list[tuple[str | None, str]]:
        return [(e.param, e.code) for e in new(jobs, **given).errors]

    mine = {"query": "personal:mine", "profile": "personal:own", "table": "personal:lake.x"}
    no = "PERSONAL_NOT_COPIED"
    assert at(**mine) == [("query", no), ("profile", no), ("table", no)]
    assert at(scope="personal:files", file="a.csv") == [("scope", no)]
    assert not folder().exists()


# -- what a form is told ----------------------------------------------------------------------


def test_a_form_that_is_being_filled_in_is_told_what_is_known_so_far(jobs, orders, rates):
    nothing = look(jobs)
    assert nothing["problems"] == [] and nothing["follows"] is None
    assert look(jobs, name="orders_month")["follows"] == "sales.orders_month"
    assert look(jobs, name="2026-q1.orders")["follows"] == "sales.2026-q1_orders"
    assert look(jobs, query="all_orders")["problems"] == []  # its profile may come yet
    known = look(jobs, name="orders")  # the table that follows is looked at as one that is given
    assert (known["follows"], known["there"], known["rows"]) == ("sales.orders", True, 6)
    known = look(jobs, **RATES, table="sales.orders")
    assert (known["bytes"], known["there"], known["rows"]) == (len(CSV), True, 6)
    assert known["written_by"] == [] and known["production"] is False
    assert look(jobs, table="sales.none")["there"] is False
    assert look(jobs, query="of_region", profile="local")["binds"] == ["region"]
    add_profile(jobs, "live", "sqlite", settings={"path": "D:/x.db"}, environment="prod")
    known = look(jobs, profile="live")  # it is said before the query is picked
    assert (known["platform"], known["environment"]) == ("sqlite", "prod")
    assert known["production"] is True


def test_what_is_missing_is_told_once_a_form_is_sent(jobs):
    problems = look(jobs, whole=True)["problems"]
    assert [(p["param"], p["code"]) for p in problems] == [
        (param, "VALUE_REQUIRED") for param in ("name", "query", "table")
    ]


@pytest.mark.parametrize(
    ("given", "use"),
    [
        ({"name": "Đơn hàng T1"}, ["don_hang_t1"]),
        ({"name": "!!"}, []),
        ({"scope": "raw", "file": "2026/rate.csv"}, ["2026/rates.csv"]),
        ({"table": "orders_month"}, ["sales.orders_month"]),
        ({"table": "nope.Orders"}, ["sales.orders"]),
        ({"table": "sales."}, ["sales.sales"]),
    ],
)
def test_it_offers_names_that_would_do(jobs, rates, given, use):
    (problem,) = look(jobs, **given)["problems"]
    assert problem["use"] == use


def test_the_file_meant_is_named_by_its_whole_path(jobs, rates):
    error = refused(new(jobs, scope="raw", file="2026/rate.csv"), "FILE_NOT_FOUND")
    assert "Did you mean `2026/rates.csv`?" in error.hint


def test_a_look_leaves_no_run_and_a_new_one_keeps_no_cell(jobs, orders):
    def runs() -> list[str]:
        return [r["operation"] for r in jobs.dispatch("runs.list", limit=200).report["runs"]]

    before = runs()
    look(jobs, name="orders_month", **QUERY, table="sales.orders")
    after = [r for r in runs() if r != "runs.list"]
    assert after == [r for r in before if r != "runs.list"]
    done = new(jobs, **QUERY)
    shown = jobs.dispatch("runs.show", run_id=done.run_id).raise_for_error().report
    assert "p.dry_run" not in json.dumps(shown, default=str)
    assert len(done.artifacts) == 1


def test_a_database_is_never_asked(jobs, orders, monkeypatch):
    """Making it reads no row: neither of the source nor of the table."""

    def opened(*args: Any, **more: Any) -> Any:
        raise AssertionError("it was asked")

    real = sqlite3.connect
    monkeypatch.setattr(
        sqlite3, "connect", lambda path, *a, **k: opened() if "app.db" in str(path) else real(
            path, *a, **k
        )
    )  # fmt: skip
    ok(new(jobs, **QUERY))


def test_a_level_without_a_lake_is_told_what_makes_one(personal):
    assert look(personal)["problems"] == []  # nobody asked for anything yet
    (said,) = look(personal, name="rates")["problems"]
    assert (said["param"], said["code"]) == ("table", "LAKE_NOT_FOUND")
    assert "toft --tenant personal storage create sales --kind lake" in said["hint"]
