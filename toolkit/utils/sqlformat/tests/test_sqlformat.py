from __future__ import annotations

import pytest

from tool_harness import load_util, run_util

sf = load_util("sqlformat")
pytest.importorskip("sqlglot")

MESSY = """-- daily totals
select o.id,sum(l.amount) total from orders o join lines l on l.order_id=o.id group by o.id;
update orders set status='x'
"""


@pytest.fixture(autouse=True)
def _no_env(monkeypatch, tmp_path):
    monkeypatch.setattr(sf, "DEFAULT_ENV", tmp_path / "none")


def write(tmp_path, text, name="q.sql"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_prints_formatted_and_keeps_comments(tmp_path, capsys):
    path = write(tmp_path, MESSY)
    code, data, _ = run_util(sf, [str(path), "--dialect", "postgres"], {}, capsys)
    assert code == 0, data
    files = data["result"]["files"]
    assert files[0]["changed"] and files[0]["findings"] == [
        "statement 2: UPDATE without WHERE changes every row"]  # fmt: skip
    assert path.read_text(encoding="utf-8") == MESSY


def test_write_then_check_is_clean_apart_from_findings(tmp_path, capsys):
    path = write(tmp_path, "select a,b from t where x=1")
    code, data, _ = run_util(sf, [str(path), "--write"], {}, capsys)
    assert code == 0 and data["result"]["files"][0]["changed"]
    text = path.read_text(encoding="utf-8")
    assert text == "SELECT\n  a,\n  b\nFROM t\nWHERE\n  x = 1;\n"
    code, data, _ = run_util(sf, [str(path), "--check"], {}, capsys)
    assert code == 0 and not data["result"]["files"][0]["changed"]


def test_comments_and_statements_survive(tmp_path, capsys):
    path = write(tmp_path, MESSY)
    run_util(sf, [str(path), "--write"], {}, capsys)
    text = path.read_text(encoding="utf-8")
    assert "daily totals" in text and text.count(";") == 2


def test_check_fails_on_unformatted_or_findings(tmp_path, capsys):
    messy = write(tmp_path, "select a from t", "a.sql")
    star = write(tmp_path, "SELECT\n  *\nFROM t;\n", "b.sql")
    code, data, _ = run_util(sf, [str(messy), str(star), "--check"], {}, capsys)
    assert code == 1 and data["error"]["code"] == "NOT_CLEAN"
    by = {f["file"].rsplit("/", 1)[-1].rsplit("\\", 1)[-1]: f for f in data["result"]["files"]}
    assert by["a.sql"]["changed"] and not by["b.sql"]["changed"]
    assert by["b.sql"]["findings"][0].startswith("statement 1: SELECT *")


@pytest.mark.parametrize(
    ("sql", "finding"),
    [("select a from x, y where x.id = y.id", "comma join"),
     ("delete from t", "DELETE without WHERE"),
     ("select a from x join y on x.id = y.id", None),
     ("select a from x cross join y", None)],
)  # fmt: skip
def test_lint_rules(sql, finding):
    _, findings = sf.format_sql(sql, "", "t")
    assert (finding in findings[0]) if finding else findings == []


def test_errors(tmp_path, capsys):
    assert run_util(sf, [], {}, capsys)[1]["error"]["code"] == "MISSING_INPUT"
    path = write(tmp_path, "select from where (")
    code, data, _ = run_util(sf, [str(path)], {}, capsys)
    assert code == 2 and data["error"]["code"] == "BAD_SQL" and "line 1" in data["error"]["message"]
    code, data, _ = run_util(sf, [str(path), "--dialect", "cobol"], {}, capsys)
    assert data["error"]["code"] == "BAD_DIALECT" and "oracle" in data["error"]["hint"]
    assert run_util(sf, [str(path), "--check", "--write"], {}, capsys)[1]["error"]["code"] == \
        "BAD_SETTING"  # fmt: skip


def test_stops_name_the_settings(tmp_path, capsys):
    code, data, _ = run_util(sf, [str(tmp_path / "nope.sql")], {}, capsys)
    assert (code, data["error"]["code"]) == (2, "FILE_NOT_FOUND")
    assert "the command line" in data["error"]["hint"]
    code, data, _ = run_util(sf, [], {"SQLFORMAT_FILES": str(tmp_path / "nope.sql")}, capsys)
    assert (code, data["error"]["code"]) == (2, "FILE_NOT_FOUND")
    assert "SQLFORMAT_FILES" in data["error"]["hint"]
    path = write(tmp_path, "select from where (")
    data = run_util(sf, [str(path)], {"SQLFORMAT_DIALECT": "cobol"}, capsys)[1]
    assert data["error"]["code"] == "BAD_DIALECT" and "SQLFORMAT_DIALECT" in data["error"]["hint"]
    data = run_util(sf, [str(path)], {}, capsys)[1]
    assert data["error"]["code"] == "BAD_SQL" and "SQLFORMAT_DIALECT" in data["error"]["hint"]
    assert "SQLFORMAT_FILES" in run_util(sf, [], {}, capsys)[1]["error"]["hint"]


def test_write_leaves_no_staging_file(tmp_path, capsys):
    path = write(tmp_path, "select a,b from t")
    assert run_util(sf, [str(path), "--write"], {}, capsys)[0] == 0
    assert path.read_text(encoding="utf-8").startswith("SELECT\n")
    assert [p.name for p in tmp_path.iterdir()] == [path.name]


def test_a_file_that_is_not_utf8_is_refused_with_a_hint(tmp_path, capsys):
    path = tmp_path / "q.sql"
    path.write_bytes("select 'café' from dual;\n".encode("cp1252"))
    code, data, _ = run_util(sf, [str(path)], {}, capsys)
    assert (code, data["error"]["code"]) == (2, "NOT_UTF8")
    assert "q.sql is not UTF-8" in data["error"]["message"]
    assert "UTF-8" in data["error"]["hint"]


def test_stops_name_the_flag_when_the_flag_was_given(tmp_path, capsys):
    """--dialect wins over SQLFORMAT_DIALECT, so a stop names the one that was used."""
    path = write(tmp_path, "select from where (")
    env = {"SQLFORMAT_DIALECT": "oracle"}
    data = run_util(sf, [str(path), "--dialect", "cobol"], env, capsys)[1]
    assert data["error"]["code"] == "BAD_DIALECT"
    assert "--dialect" in data["error"]["message"] + data["error"]["hint"]
    assert "SQLFORMAT_DIALECT" not in data["error"]["message"] + data["error"]["hint"]
    data = run_util(sf, [str(path), "--dialect", "postgres"], env, capsys)[1]
    assert data["error"]["code"] == "BAD_SQL" and "--dialect" in data["error"]["hint"]
    assert "SQLFORMAT_DIALECT" not in data["error"]["hint"]
