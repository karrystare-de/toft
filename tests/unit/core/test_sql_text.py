"""SQL as each platform's parser splits it (`toft.core.sql_text`): the binds a text declares,
and what makes them unreadable. Which text is a query at all is db's to say
(`plugins/db/tests/test_fetch.py`)."""

from __future__ import annotations

import contextlib
import time

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.sql_text import ORACLE, POSTGRES, SQL_UNREADABLE, SQLITE, bind_names, sql_tokens

MARKER = "hunter2_Marker"


@pytest.mark.parametrize(
    ("platform", "sql", "names"),
    [
        (ORACLE, "SELECT 1 FROM dual", ()),
        (ORACLE, "SELECT id FROM t WHERE region = :region AND day > :since", ("region", "since")),
        (ORACLE, "SELECT :b, :a, :b FROM dual", ("b", "a")),  # each once, as first used
        (ORACLE, "SELECT id FROM t WHERE a=:Region OR b=:REGION", ("Region",)),  # one bind there
        (SQLITE, "SELECT :Region, :region", ("Region", "region")),  # two binds there
        (ORACLE, "SELECT ':no', q'[:no 'x']', nq'<:no>', 'it''s :no', :yes FROM dual", ("yes",)),
        (ORACLE, "SELECT TIMESTAMP '2026-01-01 12:30:00' FROM dual WHERE :yes = 1", ("yes",)),
        (ORACLE, 'SELECT ":no", "a"":no" FROM t WHERE x = :yes', ("yes",)),
        (ORACLE, "SELECT 1 -- :no\n, /* :no */ :yes FROM dual /*+ :no */", ("yes",)),
        (ORACLE, "SELECT JSON_OBJECT('id':id, 'at' : :at, 'n'::n) FROM t", ("at", "n")),
        (ORACLE, "SELECT t.doc.a.b, JSON_VALUE(doc, '$.x:y') FROM t", ()),
        (ORACLE, "BEGIN x := 1; END;", ()),
        (ORACLE, "SELECT : a, :\n b FROM t WHERE x BETWEEN :c AND : A", ("a", "b", "c")),
        (ORACLE, "SELECT JSON_OBJECT('id' : id), a : -- b\n c FROM t", ()),
        (SQLITE, "SELECT :a, @b, $c, x$d FROM t WHERE n = :a", ("a", "b", "c")),
        (SQLITE, "SELECT ':no', [:no], `:no`, \":no\", doc->'$.a:b', :yes", ("yes",)),
        (SQLITE, "SELECT day::date FROM t", ()),  # no SQLite cast, and no bind either
        (POSTGRES, "SELECT id FROM t WHERE r = %(region)s AND d > %(since)s", ("region", "since")),
        (POSTGRES, "SELECT %(a)b, %(a)t, %(A)s", ("a", "A")),
        (POSTGRES, "SELECT :region, day::date, a[1:2] FROM t", ()),  # psycopg's form only
        (POSTGRES, "SELECT %(day)s::date, doc->>'a:b', doc #>> '{a,b}'", ("day",)),
        (POSTGRES, "SELECT * FROM t WHERE name LIKE 'A%' AND n % 2 = 0", ()),  # % is itself
        (POSTGRES, "SELECT '%(no)s', $$%(no)s$$, \"%(no)s\" -- %(no)s", ()),
        (POSTGRES, "SELECT '%%(no)s', 'A%%' /* 5%% */ WHERE x = %(yes)s", ("yes",)),
        (POSTGRES, "SELECT 7 % (3) s, 7 % s, 7 %span, 7 %(3) FROM t", ()),  # modulo, each one
        (POSTGRES, "SELECT '%s', $$%(order-id)s$$ /* %b */ WHERE n LIKE '%s'", ()),  # text
    ],
)
def test_the_binds_a_text_declares(platform, sql, names):
    assert bind_names(sql, platform) == names


@pytest.mark.parametrize(
    ("platform", "sql", "said"),
    [
        (ORACLE, f"SELECT :1, '{MARKER}' FROM dual", "a bind with no plain name"),
        (ORACLE, f'SELECT :"{MARKER}" FROM dual', "a bind with no plain name"),
        (ORACLE, f"SELECT :{MARKER}$ FROM dual", "a bind with no plain name"),
        (ORACLE, f"SELECT :_{MARKER} FROM dual", "a bind with no plain name"),  # no letter first
        (ORACLE, "SELECT : 1 FROM dual", "a bind with no plain name"),
        (SQLITE, f"SELECT :{MARKER}é", "a bind with no plain name"),
        (SQLITE, "SELECT * FROM t WHERE id = ?", "a bind with no plain name"),
        (SQLITE, "SELECT * FROM t WHERE id = ?1", "a bind with no plain name"),
        (SQLITE, f"SELECT :{'x' * 129}", "a bind with no plain name"),
        (POSTGRES, f"SELECT '{MARKER}%' WHERE x = %(yes)s", "a % that is no bind"),
        (POSTGRES, f"SELECT '%({MARKER})s' WHERE x = %(yes)s", "a % that is no bind"),
        (POSTGRES, f"SELECT 1 WHERE x = %(yes)s -- %({MARKER})s", "a % that is no bind"),
        (POSTGRES, "SELECT n % 2 WHERE x = %(yes)s", "a % that is no bind"),
        (POSTGRES, "SELECT %s WHERE x = %(yes)s", "a bind with no plain name"),
        (POSTGRES, "SELECT id FROM t WHERE region = %s", "a bind with no plain name"),
        (POSTGRES, "SELECT id FROM t WHERE region = %b LIMIT %t", "a bind with no plain name"),
        (POSTGRES, f"SELECT id FROM t WHERE x = %({MARKER}-vùng)s", "a bind with no plain name"),
        (POSTGRES, "SELECT id FROM t WHERE x = %(vùng)s", "a bind with no plain name"),
        (POSTGRES, "SELECT id FROM t WHERE x = %(order-id)s", "a bind with no plain name"),
        (POSTGRES, "SELECT 7 %(3)s", "a bind with no plain name"),  # psycopg reads it so
        (ORACLE, f"SELECT '{MARKER}", "a quote that never ends"),
        (POSTGRES, f"SELECT 1 /* {MARKER}", "a comment that never ends"),
        (SQLITE, f"SELECT [{MARKER}", "a quoted name that never ends"),
        (POSTGRES, f"SELECT $a$ {MARKER} $b$", "a $-quoted string that never ends"),
    ],
)
def test_a_text_whose_binds_can_not_be_read_is_refused_without_its_words(platform, sql, said):
    with pytest.raises(HandlerError) as caught:
        bind_names(sql, platform)
    error = caught.value
    assert (error.category, error.code) == (ErrorCategory.INVALID_INPUT, SQL_UNREADABLE)
    assert said in error.message and error.hint
    assert MARKER not in error.message + error.hint


@pytest.mark.parametrize(
    ("platform", "unit"),
    [
        *((ORACLE, unit) for unit in ('"a""', "'a''", "q'[", ":a ")),
        *((POSTGRES, unit) for unit in ("/* ", "$a$ $b$ ", "%(a)s ", "%(", "E'\\")),
        *((SQLITE, unit) for unit in ("[", ":a:", "-- x\n")),
    ],
)
def test_a_long_text_is_read_in_a_time_that_grows_with_its_length(platform, unit):
    """Many parts, or many that never end: a part read again for each one takes minutes."""
    sql = unit * (400_000 // len(unit))
    started = time.process_time()
    with contextlib.suppress(HandlerError):
        bind_names(sql, platform)
    assert time.process_time() - started < 10  # under a second alone


def test_tokens_say_where_each_part_stands():
    sql = 'SELECT "a""b", \'x\' -- why\nFROM t'
    parts = [(t.kind, t.text, sql[t.start : t.end]) for t in sql_tokens(sql, ORACLE)]
    assert parts == [
        ("word", "SELECT", "SELECT"),
        ("name", 'a"b', '"a""b"'),
        ("other", ",", ","),
        ("string", "", "'x'"),
        ("comment", " why", "-- why"),
        ("word", "FROM", "FROM"),
        ("word", "T", "t"),
    ]
