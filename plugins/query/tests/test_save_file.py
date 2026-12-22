"""A query saved from a file: toft reads it itself, so no shell stands between the file and what
is kept (Windows PowerShell 5.1 drops the double quotes of an argument, and reads UTF-8 as the
locale's code page)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from toft.core.tenant import toft_home

from .conftest import files, ok, refused, save

SQL = "SELECT \"Status\", 'Đà Nẵng' AS city\r\nFROM orders\r\nWHERE region = :region\r\n"


@pytest.fixture
def sql_file(tmp_path) -> Path:
    path = tmp_path / "work" / "orders.sql"
    path.parent.mkdir()
    path.write_bytes(SQL.encode())
    return path


def test_a_file_s_text_is_kept_byte_for_byte(s, sql_file):
    made = ok(s.dispatch("query.save", name="orders", file=str(sql_file), engine="sqlite"))
    assert files() == {f"{made['id']}/1.sql": SQL.encode()}
    assert (made["bytes"], made["binds"]) == (len(SQL.encode()), ["region"])
    assert save(s, sql=SQL)["new"] is False  # the same text, however it was given
    assert s.query.save(name="orders", file=sql_file, engine="sqlite")["rev"] == 1  # a Path too


def test_a_byte_order_mark_is_no_part_of_the_sql(s, sql_file):
    sql_file.write_bytes(b"\xef\xbb\xbf" + SQL.encode())  # Notepad and PowerShell 5.1 write one
    made = ok(s.dispatch("query.save", name="orders", file=str(sql_file), engine="sqlite"))
    assert files() == {f"{made['id']}/1.sql": SQL.encode()}


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "cp1258"])
def test_a_file_that_is_no_utf_8_is_refused_with_how_to_save_it(s, sql_file, encoding):
    text = "SELECT 'planted-72', 'à'"
    sql_file.write_bytes(text.encode(encoding))
    res = s.dispatch("query.save", name="orders", file=str(sql_file), engine="sqlite")
    e = refused(res, "SQL_NOT_UTF8")
    assert "UTF-8" in e.hint and "planted-72" not in str(res) and str(sql_file) not in e.message
    assert files() == {}


def test_the_sql_comes_from_one_of_the_two(s, sql_file):
    for params in ({}, {"sql": SQL, "file": str(sql_file)}):
        e = refused(s.dispatch("query.save", name="o", engine="sqlite", **params), "INVALID_PARAMS")
        assert "`sql`" in e.message + e.hint and "`file`" in e.message + e.hint


def test_a_file_that_is_not_there_or_too_large_or_toft_s_own_is_refused(s, sql_file):
    def saved(path: Path):
        return s.dispatch("query.save", name="orders", file=str(path), engine="sqlite")

    refused(saved(sql_file.parent / "other.sql"), "FILE_NOT_FOUND")
    refused(saved(sql_file.parent), "FILE_NOT_FOUND")
    sql_file.write_bytes(b"SELECT 1 " + b" " * 1_000_000)
    e = refused(saved(sql_file), "QUERY_TOO_LARGE")
    assert "1000009 bytes" in e.message
    refused(saved(toft_home() / "tenants.sqlite"), "INSIDE_TOFT_HOME")
    sql_file.write_bytes(b"  \n")
    refused(saved(sql_file), "INVALID_PARAMS")
    assert files() == {}


def test_the_command_takes_a_file(cli, sql_file):
    code, out, err = cli("--json", "query", "save", "orders", "--file", str(sql_file),
                         "--engine", "sqlite")  # fmt: skip
    assert code == 0, out + err
    code, out, err = cli("--json", "query", "show", "orders")
    assert json.loads(out)["report"]["sql"] == SQL
    code, out, err = cli("query", "save", "orders", "--engine", "sqlite")
    assert code != 0 and "--file" in err
