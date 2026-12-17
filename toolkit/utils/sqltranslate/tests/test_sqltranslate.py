from __future__ import annotations

import pytest

from tool_harness import load_util, run_util

st = load_util("sqltranslate")
pytest.importorskip("sqlglot")


@pytest.fixture(autouse=True)
def _no_env(monkeypatch, tmp_path):
    monkeypatch.setattr(st, "DEFAULT_ENV", tmp_path / "none")


def write(tmp_path, text):
    path = tmp_path / "q.sql"
    path.write_text(text, encoding="utf-8")
    return path


def test_oracle_to_postgres_clean(tmp_path, capsys):
    path = write(tmp_path, "select nvl(a, 0), decode(b, 1, 'x', 'y') from t where d > sysdate")
    code, data, _ = run_util(st, [str(path), "--from", "oracle", "--to", "postgres"], {}, capsys)
    assert code == 0, data
    sql = data["result"]["sql"]
    assert "COALESCE(a, 0)" in sql and "CASE" in sql and "CURRENT_TIMESTAMP" in sql


def test_untranslatable_listed_and_still_written(tmp_path, capsys):
    path = write(tmp_path, "select a.id, rownum, my_fn(a.x), seq_o.nextval from a, b "
                           "where a.id = b.id(+);\nselect id from emp start with mgr is null "
                           "connect by prior id = mgr")  # fmt: skip
    out = tmp_path / "out.sql"
    argv = [str(path), "--from", "oracle", "--to", "mysql", "--out", str(out)]
    code, data, _ = run_util(st, argv, {}, capsys)
    assert code == 1 and data["error"]["code"] == "UNTRANSLATED"
    issues = [(i["statement"], i["issue"].split(":")[0].split(" (")[0]) for i in
              data["result"]["issues"]]  # fmt: skip
    assert (1, "ROWNUM") in issues and (1, "seq_o.NEXTVAL") in issues
    assert any(s == 1 and "my_fn" in i for s, i in issues)
    assert any(s == 1 and "(+)" in i["issue"] for i in data["result"]["issues"]
               for s in [i["statement"]])  # fmt: skip
    assert (2, "CONNECT BY hierarchy") in issues
    assert out.read_text(encoding="utf-8").count(";") == 2


def test_to_spark(tmp_path, capsys):
    path = write(tmp_path, "SELECT TOP 5 ISNULL(a, 0) FROM dbo.t")
    code, data, _ = run_util(st, [str(path), "--from", "tsql", "--to", "spark"], {}, capsys)
    assert code == 0, data
    assert "COALESCE" in data["result"]["sql"] and "LIMIT 5" in data["result"]["sql"]


def test_errors(tmp_path, capsys):
    path = write(tmp_path, "select 1")
    assert run_util(st, [str(path)], {}, capsys)[1]["error"]["code"] == "MISSING_INPUT"
    code, data, _ = run_util(st, [str(path), "--from", "oracle", "--to", "cobol"], {}, capsys)
    assert code == 2 and data["error"]["code"] == "BAD_DIALECT"
    out = tmp_path / "o.sql"
    out.write_text("keep", encoding="utf-8")
    argv = [str(path), "--from", "oracle", "--to", "postgres", "--out", str(out)]
    assert run_util(st, argv, {}, capsys)[1]["error"]["code"] == "OUTPUT_EXISTS"
    assert out.read_text(encoding="utf-8") == "keep"
    argv = [str(path), "--from", "oracle", "--to", "postgres", "--out", str(path), "--force"]
    assert run_util(st, argv, {}, capsys)[1]["error"]["code"] == "OUTPUT_EXISTS"


def test_stops_name_the_settings(tmp_path, capsys):
    argv = [str(tmp_path / "nope.sql"), "--from", "oracle", "--to", "postgres"]
    code, data, _ = run_util(st, argv, {}, capsys)
    assert (code, data["error"]["code"]) == (2, "FILE_NOT_FOUND")
    assert "the command line" in data["error"]["hint"]
    env = {"SQLTRANSLATE_FILE": str(tmp_path / "nope.sql")}
    code, data, _ = run_util(st, ["--from", "oracle", "--to", "postgres"], env, capsys)
    assert (code, data["error"]["code"]) == (2, "FILE_NOT_FOUND")
    assert "SQLTRANSLATE_FILE" in data["error"]["hint"]
    path = write(tmp_path, "select from where (")
    env = {"SQLTRANSLATE_FROM": "oracle", "SQLTRANSLATE_TO": "cobol"}
    data = run_util(st, [str(path)], env, capsys)[1]
    assert data["error"]["code"] == "BAD_DIALECT" and "SQLTRANSLATE_TO" in data["error"]["hint"]
    data = run_util(st, [str(path), "--to", "postgres"], env, capsys)[1]
    assert data["error"]["code"] == "BAD_SQL" and "SQLTRANSLATE_FROM" in data["error"]["hint"]


def test_stops_name_the_flag_when_the_flag_was_given(tmp_path, capsys):
    """--from and --to win over the settings, so a stop names the one that was used."""
    path = write(tmp_path, "select from where (")
    env = {"SQLTRANSLATE_FROM": "oracle", "SQLTRANSLATE_TO": "postgres"}
    data = run_util(st, [str(path), "--from", "cobol"], env, capsys)[1]
    assert data["error"]["code"] == "BAD_DIALECT" and "--from" in data["error"]["hint"]
    assert "SQLTRANSLATE_FROM" not in data["error"]["message"] + data["error"]["hint"]
    data = run_util(st, [str(path), "--to", "cobol"], env, capsys)[1]
    assert "--to" in data["error"]["hint"] and "SQLTRANSLATE_TO" not in data["error"]["hint"]
    data = run_util(st, [str(path), "--from", "oracle"], env, capsys)[1]
    assert data["error"]["code"] == "BAD_SQL" and "--from" in data["error"]["hint"]
    assert "SQLTRANSLATE_FROM" not in data["error"]["hint"]
    assert "SQLTRANSLATE_FROM" in run_util(st, [str(path)], {}, capsys)[1]["error"]["hint"]


def test_a_file_that_is_not_utf8_is_refused_with_a_hint(tmp_path, capsys):
    path = tmp_path / "q.sql"
    path.write_bytes("select 'café' from dual;\n".encode("cp1252"))
    code, data, _ = run_util(st, [str(path), "--from", "oracle", "--to", "postgres"], {}, capsys)
    assert (code, data["error"]["code"]) == (2, "NOT_UTF8")
    assert "q.sql is not UTF-8" in data["error"]["message"] and data["error"]["hint"]
