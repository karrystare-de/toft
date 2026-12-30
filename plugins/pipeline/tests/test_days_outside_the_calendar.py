"""Moments at the ends of the calendar, out of a file into a lake: by the file's own load, and by a
pipeline that reads it. (The dataset plugin's `test_far_days.py` has the tables themselves.)"""

from __future__ import annotations

import json
import shlex
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from toft.testing import ok

from .conftest import refused
from .running import run

EMPTY = "0001-01-01T00:00:00+01:00"  # a DateTime of .NET that was never set
OPEN = "9999-12-31T23:00:00-05:00"  # the open end of a source in New York: 10000-01-01 in UTC
SUMMER = "2026-06-01T12:00:00+02:00"
IN_UTC = {EMPTY: "0001-12-31 (BC) 23:00:00+00", SUMMER: "2026-06-01 10:00:00+00"}


def write(table: str) -> tuple[str, dict[str, Any]]:
    return "write", {"table": table, "mode": "overwrite"}


@pytest.fixture
def raw(jobs: Any) -> Path:
    """The folder of scope `raw`."""
    ok(jobs.dispatch("storage.create", scope="raw"))
    return Path(ok(jobs.dispatch("storage.path", scope="raw")).report["path"])


def as_csv(folder: Path, *closed: str) -> dict[str, Any]:
    text = "".join(f"{n};{moment}\n" for n, moment in enumerate(closed, 1))
    (folder / "o.csv").write_text(f"id;closed\n{text}", encoding="utf-8")
    return {"path": "o.csv", "csv": {"delimiter": ";"}}


def as_json(folder: Path, *closed: str) -> dict[str, Any]:
    rows = [{"id": n, "closed": moment} for n, moment in enumerate(closed, 1)]
    (folder / "o.json").write_text(json.dumps(rows), encoding="utf-8")
    return {"path": "o.json", "json": {"types": {"closed": "timestamp[us, tz=UTC]"}}}


def load(s: Any, file: dict[str, Any], table: str = "sales.o", **how: Any) -> Any:
    options = {name: value for name, value in file.items() if name != "path"}
    return s.dispatch("files.fetch_all", scope="raw", name=file["path"], to=table, **options | how)


def closed(s: Any, table: str = "sales.o") -> list[str]:
    sql = f"select closed::varchar as c from {table} order by id"
    return ok(s.dispatch("dataset.fetch_all", sql=sql)).value["c"].to_pylist()


@pytest.mark.parametrize("made", [as_csv, as_json], ids=["csv", "json"])
def test_a_file_with_an_empty_moment_of_net_is_loaded_as_ever(
    jobs, raw, made: Callable[..., dict[str, Any]]
):
    file = made(raw, EMPTY, SUMMER)
    res = ok(load(jobs, file))
    assert res.warnings == () and closed(jobs) == [IN_UTC[EMPTY], IN_UTC[SUMMER]]
    ok(load(jobs, file, mode="merge", keys=["id"]))
    source = {"op": "file", "args": {"scope": "raw", **file}, "inputs": []}
    add = ("add", {"columns": {"late": "closed > '2026-01-01'"}})
    ok(run(jobs, source, add, write("sales.piped")))
    assert closed(jobs, "sales.piped") == closed(jobs) == [IN_UTC[EMPTY], IN_UTC[SUMMER]]
    late = ok(jobs.dispatch("dataset.fetch_all", table="sales.piped")).value["late"]
    assert late.to_pylist() == [False, True]


@pytest.mark.parametrize("made", [as_csv, as_json], ids=["csv", "json"])
def test_a_file_that_is_refused_is_told_of_the_option_that_loads_it(jobs, raw, made):
    """A file's load has no SQL to put another moment in its place."""
    file = made(raw, SUMMER, OPEN)
    error = refused(load(jobs, file), "VALUE_DOES_NOT_FIT")
    assert "closed (timestamp[us, tz=UTC]) has a moment after 9999-12-31" in error.message
    assert "SQL" not in error.hint and "make_timestamp" not in error.hint
    kind = file["path"].split(".")[1]
    assert f"{kind}=" in error.hint and f"--{'json-opts' if kind == 'json' else kind}" in error.hint
    given, _ = json.JSONDecoder().raw_decode(error.hint.partition("csv=")[2])
    typed = json.loads(
        shlex.split(error.hint[error.hint.index("--csv ") :].partition(" in ")[0])[1]
    )
    assert given == typed == {"types": {"closed": "string"}}
    ok(load(jobs, {**file, kind: {**file[kind], **given}}))
    assert ok(jobs.dispatch("dataset.fetch_all", table="sales.o")).value.schema.types == [
        pa.int64(),
        pa.string(),
    ]


def test_a_pipeline_that_is_refused_is_told_of_the_step_that_mends_it(jobs, raw):
    source = {"op": "file", "args": {"scope": "raw", **as_csv(raw, SUMMER, OPEN)}, "inputs": []}
    error = refused(run(jobs, source, write("sales.o")), "VALUE_DOES_NOT_FIT")
    assert "a `sql` step before the write" in error.hint
    query = error.hint.split("`")[3]
    ok(run(jobs, source, ("sql", {"query": query}), write("sales.o")))
    assert closed(jobs) == [IN_UTC[SUMMER], "9999-12-31 23:59:59.999999+00"]
