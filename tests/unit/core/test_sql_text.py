"""SQL as each platform's parser splits it (`toft.core.sql_text`): the binds a text declares,
and what makes them unreadable. Which text is a query at all is db's to say
(`plugins/db/tests/test_fetch.py`)."""

from __future__ import annotations

import contextlib
import json
import os
import random
import time
from pathlib import Path

import pytest

from toft.core.errors import ErrorCategory, HandlerError, Place
from toft.core.sql_text import (
    DUCKDB,
    LAKES,
    NO_BRACKET,
    NO_COLUMN,
    NOT_READ,
    ORACLE,
    POSTGRES,
    SQL_UNREADABLE,
    SQLITE,
    UnendedSql,
    bind_names,
    certain_binds,
    condition_names,
    is_name,
    lake_tables,
    letters_in,
    name_at,
    names_of,
    psycopg_at,
    refused_sql,
    sql_tokens,
    tables_in_a_from,
    without_end,
)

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
        (POSTGRES, "SELECT 1 -- it's\r, %(yes)s -- it's\r\n, 2", ("yes",)),  # a \r ends one
        (SQLITE, "SELECT 1 -- :no\r, :no", ()),  # and here none does
        (POSTGRES, "SELECT 7 % (3) s, 7 % s, 7 %span, 7 %(3) FROM t", ()),  # modulo, each one
        (POSTGRES, "SELECT '%s', $$%(order-id)s$$ /* %b */ WHERE n LIKE '%s'", ()),  # text
        (DUCKDB, "SELECT id FROM s.t WHERE a = $region AND d > $since", ("region", "since")),
        (DUCKDB, "SELECT $Region, $REGION, $b", ("Region", "b")),  # one bind there, in any case
        (DUCKDB, "SELECT $a::date, l[$b:$c], x$d, [$e] FROM t", ("a", "b", "c", "e")),
        (DUCKDB, "SELECT '$no', $$ $no $$, $t$ $no $t$, \"$no\", `$no` -- $no", ()),
        (DUCKDB, "SELECT /* /* $no */ $no */ E'\\'$no', $yes", ("yes",)),
        (DUCKDB, "SELECT :region, {'k':region}, day::date, l[1:n], x: 1", ()),  # its own colons
        (LAKES, "SELECT $Region, ':no', $REGION", ("Region",)),  # a saved query's name for it
    ],
)
def test_the_binds_a_text_declares(platform, sql, names):
    assert bind_names(sql, platform) == names


@pytest.mark.parametrize(
    ("sql", "names"),
    [
        ("SELECT id FROM t WHERE region = :region AND day>:Since -- :no", {"region", "Since"}),
        ("SELECT ':no', \":no\", a::no FROM t /* :no */ WHERE x = :yes", {"yes"}),
        ("SELECT a[1:no], a[:no], a[1 :no] FROM t", set()),  # PostgreSQL's slices
        ("SELECT $$ :no $$, $a$ :no $a$, E'it\\'s :no' FROM t", set()),  # its texts
        ("SELECT q'[it's :no]' FROM t WHERE x = :yes", set()),  # SQLite finds no end of it
        ("SELECT JSON_OBJECT('id' :no), a[1:no] FROM t", set()),  # one is Oracle's, one SQLite's
        ("SELECT @no, $no, %(no)s FROM t", set()),  # a bind on one platform
        ("SELECT id FROM t WHERE id = ? AND x = :no", set()),  # a text that one can't read
    ],
)
def test_the_binds_that_a_colon_makes_whatever_the_platform(sql, names):
    assert certain_binds(sql) == names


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
        (DUCKDB, "SELECT $1", "a bind with no plain name (?, $1 ...)"),
        (DUCKDB, f"SELECT '{MARKER}' WHERE id = ?", "a bind with no plain name (?, $1 ...)"),
        (DUCKDB, f"SELECT ${MARKER}é", "a bind with no plain name"),
        (LAKES, f"SELECT '{MARKER}", "a quote that never ends"),
    ],
)
def test_a_text_whose_binds_can_not_be_read_is_refused_without_its_words(platform, sql, said):
    with pytest.raises(HandlerError) as caught:
        bind_names(sql, platform)
    error = caught.value
    assert (error.category, error.code) == (ErrorCategory.INVALID_INPUT, SQL_UNREADABLE)
    assert said in error.message and error.hint
    assert MARKER not in error.message + error.hint
    if "never ends" in said:  # it says where that starts
        assert error.at and error.message.startswith("line 1: the SQL holds")


@pytest.mark.parametrize("platform", [DUCKDB, LAKES])
@pytest.mark.parametrize(
    "bind", ["$ region", "$\nregion", "$/* of */region", '$"region"', "$\u00a0r"]
)
def test_a_dollar_with_no_name_right_after_it_is_told_where_it_stands(platform, bind):
    """DuckDB takes the first word behind it for the bind's name, blanks and comments or not."""
    with pytest.raises(HandlerError) as caught:
        bind_names(f"SELECT $day,\n '$ no', {bind} FROM t", platform)
    error = caught.value
    assert (error.code, error.at and error.at.line) == (SQL_UNREADABLE, 2)
    assert error.message == "line 2: a bind's name does not stand right after its $"
    assert "$region" in error.hint


@pytest.mark.parametrize(
    ("letter", "said"),
    [
        ("\u00a0", "a no-break space (U+00A0)"),
        ("\u200b", "a zero width space (U+200B)"),
        ("\u3000", "an ideographic space (U+3000)"),
        ("\u2013", "an en dash (U+2013)"),
        ("\ue000", "the letter U+E000"),
    ],
)
def test_a_letter_that_is_glued_to_a_bind_is_told_by_its_name(letter, said):
    """DuckDB reads each that is not ASCII as a part of the name; a text from a page has them."""
    with pytest.raises(HandlerError) as caught:
        bind_names(f"SELECT id\u00a0FROM t\nWHERE region = $region{letter}AND id > $least", LAKES)
    error = caught.value
    assert (error.code, error.at and error.at.line) == (SQL_UNREADABLE, 2)
    assert error.message == (
        f"line 2: $region: {said} stands right after it, and DuckDB reads that as a part of the "
        "bind's name"
    )
    assert error.hint and "plain space" in error.hint


@pytest.mark.parametrize(
    "sql", ["SELECT $a \u00a0, $b", "SELECT\u00a0$a,\u00a0$b", "SELECT $a::\u00a0int, $b"]
)
def test_such_a_letter_elsewhere_is_a_blank(sql):
    assert bind_names(sql, LAKES) == ("a", "b")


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


DUCKDB_TEXTS = [
    "select 'it''s' as a, E'it\\'s' as b, e'\\\\' as c",
    "select $$it's$$, $t$ 'x $$ $t$, a$b$ from x",
    'select "a""\'b", `c\'d` from input -- it\'s\n where a > 1',
    "select /* 'a /* b' */ 'c */ 1",
    "select é, née$1 from input where a::int = 1 and s[1:2] = {'k': 1}",
    "select 'a'\n'b', 1.5e3, n: 2",
    "select 1 -- one\r, 'two' -- three\r\n, 'four'",
]


@pytest.mark.parametrize("sql", DUCKDB_TEXTS)
def test_duckdb_s_text_is_split_as_duckdb_splits_it(sql):
    """Its strings and comments, which hide what stands in them, start where its own tokenizer
    says."""
    duckdb = pytest.importorskip("duckdb")
    hidden = (duckdb.token_type.string_const, duckdb.token_type.comment)
    theirs = [start for start, kind in duckdb.tokenize(sql) if kind in hidden]
    raw = sql.encode("utf-8")
    theirs = [len(raw[:start].decode("utf-8")) for start in theirs]
    ours = [t.start for t in sql_tokens(sql, DUCKDB) if t.kind in ("string", "comment")]
    assert ours == theirs


def test_duckdb_s_names_are_words_or_quoted():
    tokens = [(t.kind, t.text) for t in sql_tokens('from née, "a""b", `c d`, $x', DUCKDB)]
    assert tokens == [
        ("word", "FROM"),
        ("word", "NÉE"),
        ("other", ","),
        ("name", 'a"b'),
        ("other", ","),
        ("name", "c d"),
        ("other", ","),
        ("other", "$"),
        ("word", "X"),
    ]


# -- where in a text an error is --------------------------------------------------------------


@pytest.mark.parametrize("platform", [ORACLE, POSTGRES, SQLITE])
@pytest.mark.parametrize("name", ["tên_khách", "Ngày", "số1", "страна"])
def test_a_name_in_any_letters_is_one_word(platform, name):
    (token,) = sql_tokens(name, platform)
    assert (token.kind, token.text) == ("word", name.upper())


def test_a_blank_of_another_kind_parts_two_words():
    """No name of ours: a page or a mail gives such a blank in a text that is pasted."""
    for platform in (ORACLE, POSTGRES, SQLITE, DUCKDB):
        kinds = [t.text for t in sql_tokens("SELECT\u00a0id", platform) if t.kind == "word"]
        assert kinds == ["SELECT", "ID"], platform


def at(sql: str) -> tuple[str, int]:
    """`sql` without its one `^`, which stands before the word an error is about."""
    before, after = sql.split("^")
    return before + after, len(before)


@pytest.mark.parametrize(
    ("sql", "place", "said"),
    [
        ("SELECT ^regin FROM t", Place(1, 8, 5), "line 1: regin: "),
        ("SELECT id\nFROM t\nWHERE ^regin = 1", Place(3, 7, 5), "line 3: regin: "),
        ("SELECT id\r\nFROM t\r\nWHERE ^regin = 1", Place(3, 7, 5), "line 3: regin: "),
        ("SELECT id\rFROM ^t", Place(2, 6, 1), "line 2: t: "),
        ("SELECT id,\n\t\t^regin\tFROM t", Place(2, 3, 5), "line 2: regin: "),  # a tab is a letter
        (
            "SELECT 'Hà Nội', '\U0001f600',\n 'Đà Nẵng', ^regin FROM t",
            Place(2, 13, 5),
            "line 2: regin: ",
        ),
        ("SELECT ^o.regin FROM t o", Place(1, 8, 7), "line 1: o.regin: "),
        ("SELECT ^o . regin FROM t o", Place(1, 8, 9), "line 1: o . regin: "),
        ("SELECT ^tên_khách FROM t", Place(1, 8, 9), "line 1: tên_khách: "),
        ("SELECT id^  FORM t", Place(1, 12, 4), "line 1: FORM: "),  # the blank before it
        ("SELECT id, ^, x FROM t", Place(1, 12, 1), "line 1: `,`: "),
        ("SELECT id FROM t ^)", Place(1, 18, 1), "line 1: `)`: "),
        # what may be a value is marked, and not said
        ("SELECT id FROM t WHERE x = ^'Marker'", Place(1, 28, 8), "line 1: "),
        ("SELECT id FROM t WHERE x = ^70123 + 1", Place(1, 28, 5), "line 1: "),
        ("SELECT id FROM t WHERE x = ^7.5e-3+1", Place(1, 28, 6), "line 1: "),
        ("SELECT id FROM t WHERE x = ^.5x, 1", Place(1, 28, 3), "line 1: "),
        ("SELECT id FROM t WHERE x = ^0xE+1", Place(1, 28, 3), "line 1: "),
        ('SELECT id FROM t WHERE x = ^"Marker"', Place(1, 28, 8), "line 1: "),
        ('SELECT ^o."Marker" FROM t o', Place(1, 8, 10), "line 1: "),
        ("SELECT ^'Marker FROM t", Place(1, 8, 14), "line 1: "),  # it never ends
        # nothing stands there, as the text is over: the last word is marked
        ("SELECT id\nFROM t WHERE^", Place(2, 8, 5), "line 2, at the end: "),
        ("SELECT id\nFROM t WHERE ^ \n\n", Place(2, 8, 5), "line 2, at the end: "),
        ("SELECT id\nFROM t WHERE ^ -- why\n", Place(2, 8, 5), "line 2, at the end: "),
        ("SELECT id FROM t,\n o.id ^", Place(2, 2, 4), "line 2, at the end: "),
        ("SELECT id FROM t WHERE x = 'a\nb'^", Place(1, 28, 5), "line 2, at the end: "),
        ("^", Place(1, 1, 0), "line 1, at the end: "),
    ],
)
def test_a_refusal_says_the_line_and_the_word(sql, place, said):
    text, place_of = at(sql)
    e = refused_sql(text, SQLITE, NO_COLUMN, place_of)
    assert (e.code, e.category) == ("NO_SUCH_COLUMN", ErrorCategory.INVALID_INPUT)
    assert e.at == place and e.message == f"{said}there is no such column"
    assert e.hint == NO_COLUMN.hint


@pytest.mark.parametrize(
    ("platform", "sql", "word", "length"),
    [
        (ORACLE, "SELECT ^:region FROM t", ":region", 7),
        (SQLITE, "SELECT ^@region FROM t", "@region", 7),
        (POSTGRES, "SELECT ^%(region)s FROM t", "%(region)s", 10),
        (POSTGRES, "SELECT 7 ^% 2 FROM t", "`%`", 1),
        (DUCKDB, "SELECT ^$region FROM t", "$region", 7),
    ],
)
def test_a_refusal_says_the_bind_and_its_place_is_all_of_it(platform, sql, word, length):
    text, place = at(sql)
    e = refused_sql(text, platform, NOT_READ, place)
    assert e.message.startswith(f"line 1: {word}: " if word else "line 1: ")
    assert e.at == Place(1, place + 1, length)


def test_a_refusal_that_no_place_is_known_of_says_none():
    e = refused_sql("SELECT regin FROM t", ORACLE, NO_COLUMN, None, "ORA-00904")
    assert e.at is None
    assert e.message == "the SQL was refused: there is no such column (ORA-00904)"


@pytest.mark.parametrize(
    ("name", "said"),
    [
        ("regin", "Regin: there is no such column"),  # as the text writes it
        ("Marker7", "the SQL was refused: there is no such column"),  # in quotes there
        ("nope", "the SQL was refused: there is no such column"),  # in a string, a comment
        ("t.id", "T.id: there is no such column"),
        ("id", "T.id: there is no such column"),
        ("T.regin", "the SQL was refused: there is no such column"),
        ("", "the SQL was refused: there is no such column"),
    ],
)
def test_a_name_of_no_known_place_is_said_without_a_line(name, said):
    sql = "SELECT Regin, 'nope', T.id, \"Marker7\" /* nope */ FROM t"
    e = refused_sql(sql, SQLITE, NO_COLUMN, None, name=name)
    assert e.at is None and e.message == said


def test_the_name_that_starts_at_a_letter():
    sql = "SELECT O.\"Regin\", 'x' - 1 - (a // b) FROM t -- a - b"
    there = name_at(sql, DUCKDB, 7)
    assert there and there.parts == ("o", "regin") and sql[there.start : there.end] == 'O."Regin"'
    for nowhere in (None, 6, 8, 9, 18, len(sql) - 5, len(sql) + 3):
        assert name_at(sql, DUCKDB, nowhere) is None


def test_a_word_that_history_would_hide_is_not_said():
    text, place = at("SELECT ^eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NSJ9.c2lnbmF0dXJlMTIzNDU FROM t")
    assert refused_sql(text, SQLITE, NO_COLUMN, place).message.startswith("line 1: there is")
    text, place = at(f"SELECT ^{'x' * 128} FROM t")
    assert refused_sql(text, SQLITE, NO_COLUMN, place).message.startswith(f"line 1: {'x' * 128}: ")
    text, place = at(f"SELECT ^{'x' * 129} FROM t")
    assert refused_sql(text, SQLITE, NO_COLUMN, place).message.startswith("line 1: there is")


@pytest.mark.parametrize(
    ("sql", "code", "why"),
    [
        (
            "SELECT count(id ^FROM t",
            "BRACKET_MISSING",
            "a closing bracket is missing: it has 1 `(` and 0 `)`",
        ),
        (
            "SELECT id FROM t^)",
            "BRACKET_MISSING",
            "an opening bracket is missing: it has 0 `(` and 1 `)`",
        ),
        ("SELECT id FROM t WHERE x = '(' AND ^AND", "SQL_NOT_READ", None),  # in a text: none
        ("SELECT id FROM t /* ( */ WHERE ^= (1)", "SQL_NOT_READ", None),
    ],
)
def test_a_text_that_can_not_be_read_says_which_bracket_is_missing(sql, code, why):
    text, place = at(sql)
    e = refused_sql(text, POSTGRES, NOT_READ, place, "42601")
    assert e.code == code and (why or NOT_READ.why) in e.message
    assert e.message.endswith(" (42601)") and e.hint == (NO_BRACKET if why else NOT_READ).hint


def test_of_two_statements_the_place_is_the_driver_s_and_else_the_second_s():
    text, place = at("SELECT a ^b c FROM t; SELECT 2")
    e = refused_sql(text, SQLITE, NOT_READ, place)
    assert e.at == Place(1, 10, 1) and "only one statement runs at a time" in e.message
    e = refused_sql(text, SQLITE, NOT_READ, None)
    assert e.at == Place(1, 22, 6) and "only one statement runs at a time" in e.message


def test_the_letters_that_so_many_bytes_hold():
    sql = "SELECT 'Hà Nội', '\U0001f600', regin"
    assert letters_in(sql, len(sql[:20].encode())) == 20
    assert letters_in(sql, len(sql.encode())) == len(sql)
    assert letters_in(sql, 9) == 9 and letters_in(sql, 11) == 10 and sql[9] == "à"
    assert letters_in("'\ud800' x", 6) == 4  # half a pair, as a file's name may have it: 3 bytes
    for no_place in (-1, len(sql.encode()) + 1, 10):  # inside the à
        assert letters_in(sql, no_place) is None


def test_the_letter_that_psycopg_sent_as_another():
    sql = "SELECT %(a)s, 1 %% 2, %(bc)s, %(a)s, regin"
    sent = "SELECT $1, 1 % 2, $2, $1, regin"
    for word in ("1 %", "2, $", "regin"):
        there = {"1 %": "1 %%", "2, $": "2, %("}.get(word, word)
        assert psycopg_at(sql, sent.index(word)) == sql.index(there)
    assert psycopg_at(sql, sent.index("$2")) == sql.index("%(bc)s")
    assert psycopg_at(sql, sent.rindex("$1")) == sql.rindex("%(a)s")
    assert psycopg_at(sql, len(sent) + 9) == len(sql)
    many, sent = "SELECT " + "%(a)s, " * 10 + "%(b)s, regin", "SELECT " + "$1, " * 10 + "$2, regin"
    assert psycopg_at(many, sent.index("regin")) == many.index("regin")
    names = [f"%(b{i})s" for i in range(1, 13)]  # `$10` is a letter longer than `$9`
    many = f"SELECT {', '.join(names)}, regin"
    sent = f"SELECT {', '.join(f'${i}' for i in range(1, 13))}, regin"
    assert psycopg_at(many, sent.index("regin")) == many.index("regin")
    assert psycopg_at(many, sent.index("$12")) == many.index("%(b12)s")


@pytest.mark.parametrize("platform", [POSTGRES, DUCKDB])
@pytest.mark.parametrize("tag", ["$$", "$a1$", "$Đ$", "$đơn_1$", "$\U0001f600$", "$\u00a0$"])
def test_a_text_between_dollars_may_have_a_tag_of_any_letters(platform, tag):
    kinds = [token.kind for token in sql_tokens(f"SELECT {tag};'{tag}, 1", platform)]
    assert kinds == ["word", "string", "other", "other"]


@pytest.mark.parametrize(
    ("platform", "sql", "statement"),
    [
        (SQLITE, "select 1 ;\n; ", "select 1"),
        (SQLITE, "select id from orders;\n-- select 2;", "select id from orders"),
        (SQLITE, "-- why\nselect 1 /* a; */ ; -- all\n /* b */ ;", "-- why\nselect 1"),
        (SQLITE, "select 1 -- all of them\n", "select 1 -- all of them"),  # nothing ended it
        (SQLITE, "select ';' as a; select 2;", "select ';' as a; select 2"),  # two of them
        (SQLITE, " ; -- none", ""),
        (SQLITE, "-- none", "-- none"),
        (SQLITE, "select 'a ; -- b", "select 'a ; -- b"),  # it never ends: another refuses it
        (ORACLE, "select 1 from dual\n/\n", "select 1 from dual"),
        (ORACLE, "select 1 from dual;\n / \n-- c", "select 1 from dual"),
        (ORACLE, "select 1 from dual\n/ 2", "select 1 from dual\n/ 2"),  # a division
        (ORACLE, "select 1\n/\n2 from dual", "select 1\n/\n2 from dual"),
        (ORACLE, "select 1 from dual\n/ -- why", "select 1 from dual\n/ -- why"),  # not alone
        (POSTGRES, "select 1\n/\n", "select 1\n/"),  # it ends nothing there
        (DUCKDB, "select 1;-- c", "select 1"),
    ],
)
def test_a_statement_without_what_ends_it(platform, sql, statement):
    assert without_end(sql, platform) == statement


@pytest.mark.parametrize(
    ("sql", "ones", "others"),
    [
        ('SELECT o.id FROM Sales."Orders@3" o', {("sales", "orders"), ("o", "id")}, False),
        ("FROM memory.sales.orders", {("memory", "sales"), ("sales", "orders")}, False),
        ("SELECT 'sales.orders', orders -- sales.orders", set(), False),
        ("SELECT query, query_table FROM t", set(), False),
        ("FROM query_table($t)", set(), True),
        ("FROM main.query('FROM sales.orders')", {("main", "query")}, True),
        ("FROM histogram(sales.orders, id)", {("sales", "orders")}, False),  # by its name
        (
            "FROM range(10), generate_series(CAST($day AS date), $end), unnest(['a.b'])",
            set(),
            False,
        ),
        ("SELECT upper('a'), coalesce($b, lower('c')) WHERE left('a', 1) = $d", set(), False),
    ],
)
def test_the_lake_tables_that_a_query_names(sql, ones, others):
    assert lake_tables(sql) == (ones, others)


@pytest.mark.parametrize(
    ("sql", "tables"),
    [
        ('SELECT o.id FROM Sales."Orders@3" o JOIN raw.regions r ON r.id = o.id',
         ["Sales.Orders@3", "raw.regions"]),
        ("FROM sales.orders, sales.items i WHERE i.n > (SELECT max(n) FROM sales.ORDERS)",
         ["sales.orders", "sales.items"]),
        ("WITH a AS (FROM sales.orders) FROM a", ["sales.orders"]),
        ("FROM o: sales.orders SELECT o.id", ["sales.orders"]),
        ("SELECT extract(year FROM o.day) FROM orders o", []),
        ("SELECT a IS DISTINCT FROM sales.orders", []),
        ("FROM memory.sales.orders", []),  # no lake's: DuckDB's own
        ("FROM sales.told_of(1)", []),
        ("SELECT 'FROM sales.orders' -- FROM sales.orders", []),
    ],
)  # fmt: skip
def test_the_lake_tables_that_stand_in_a_from(sql, tables):
    """No column among them, as a copy's note says of each that it is needed."""
    assert tables_in_a_from(sql) == tables


ANY = "told_of('sales.orders')"  # a function that nobody has heard of


@pytest.mark.parametrize(
    "sql",
    [
        f"SELECT * FROM {ANY}",
        "FROM told_of($t, id)",
        "FROM told_of(?)",
        "FROM told_of(1, source := $$sales.orders$$)",
        "FROM told_of(chr(115) || chr(97))",  # a text that is made up as it runs
        'FROM told_of("sales.orders")',  # a name of one part: DuckDB takes it as the text
        "FROM told_of(`sales.orders`)",
        f"FROM system.main.{ANY}",
        "FROM Told_Of /* a */ ('sales.orders')",
        f"FROM o: {ANY}",
        f"FROM t a, {ANY} b",
        f"FROM t AS a(b, c), {ANY}",
        f"FROM t JOIN u ON upper('x') = 'X', {ANY}",
        f"FROM t POSITIONAL JOIN {ANY}",
        f"FROM t, LATERAL {ANY}",
        f"FROM (({ANY} JOIN t ON true))",
        f"PIVOT {ANY} ON region",
        f"FROM (UNPIVOT {ANY} ON region)",
        f"SELECT (FROM {ANY} SELECT id)",
        f"SELECT max(a), (SELECT b FROM {ANY}) FROM t WHERE c",
        f"SELECT extract(year FROM (FROM {ANY}))",
        f"WITH a AS (FROM {ANY}) FROM a",
        f"FROM t WHERE b UNION ALL FROM {ANY}",
        f"FROM VALUES (1) v, {ANY}",
        f"FROM range(3), {ANY}",
        f"FROM sales.limit, {ANY}",
        f"FROM t, {ANY} ORDER BY a",
        f"FROM (FROM t ORDER BY a), {ANY}",
    ],
)
def test_a_function_that_is_given_a_table_s_name_as_a_value_may_read_any(sql):
    """Whatever it is called: a list of those that do would miss the next one."""
    assert lake_tables(sql).others


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT told_of('a') FROM t",
        "FROM t SELECT a, told_of('a')",
        "FROM t WHERE a = told_of('a') AND b IN (told_of('a'), told_of($b))",
        "FROM t GROUP BY a, told_of('a') HAVING told_of('a') ORDER BY a, told_of('a')",
        "FROM t JOIN u ON told_of('a') AND told_of(b, told_of('a'))",
        "SELECT a IS NOT DISTINCT FROM told_of('a')",
        "SELECT extract(year FROM told_of('a')), trim(BOTH ' ' FROM told_of('a')), told_of('b')",
        "SELECT substring(a FROM told_of('a') FOR 2), overlay(a PLACING 'b' FROM told_of('a'))",
        "FROM (FROM t WHERE a) b, u WHERE a IN (1, told_of('a'))",
        "FROM t AS told_of (a, b) WHERE c = 'a'",
        "FROM told_of(1, id)",
        "FROM told_of(sales.orders)",
    ],
)
def test_a_function_over_values_or_over_a_table_s_name_reads_no_other(sql):
    assert not lake_tables(sql).others


def test_the_names_of_a_text():
    sql = "SELECT O.\"Regin\", foo (a), 'b' AS `Tên hàng` FROM t -- c"
    got = [(".".join(n.parts), sql[n.start : n.end], n.called) for n in names_of(sql, SQLITE)]
    assert got == [
        ("select", "SELECT", False),
        ("o.regin", 'O."Regin"', False),
        ("foo", "foo", True),
        ("a", "a", False),
        ("as", "AS", False),
        ("tên hàng", "`Tên hàng`", False),
        ("from", "FROM", False),
        ("t", "t", False),
    ]


@pytest.mark.parametrize(
    ("said", "means"),
    [("Regin", True), ("o.regin", True), ("s.o.regin", False), ("o", False), ("egin", False)],
)
def test_a_name_that_a_database_says_may_leave_out_what_stands_before_it(said, means):
    (name,) = names_of('O."regin"', SQLITE)
    assert is_name(name, said) is means


# What a text of the comparison is made of: what opens and closes something, in every engine.
PIECES = [
    "'",
    "''",
    '"',
    '""',
    "`",
    "[",
    "]",
    "--",
    "/*",
    "*/",
    "/",
    "*",
    "-",
    "\\",
    "$$",
    "$a$",
    "$",
]
PIECES += [
    "q'[",
    "]'",
    "q'!",
    "!'",
    "nq'(",
    ")'",
    "Q'",
    "N'",
    "E'",
    "e'",
    "\\'",
    "{",
    "}",
    "<",
    ">",
]
PIECES += [
    ";",
    ";",
    ";",
    "\n",
    "\n",
    "\r\n",
    "\r",
    "\t",
    " ",
    " ",
    "\u00a0",
    "\u3000",
    "\ufeff",
    "\u0085",
]
PIECES += [
    "SELECT ",
    "end",
    "a",
    "x1",
    "1",
    "2.5e3",
    "_b",
    "c#",
    ":a",
    "::",
    "@",
    "%(a)s",
    "(",
    ")",
    ",",
    ".",
]
PIECES += [
    "\u00e0",
    "ti\u1ebfng",
    "e\u0300",
    "\u0110\u1ed3ng ",
    "$\u0110$",
    "$a1\u0111$",
    "\U0001f600",
    "\U00020000",
    "\u00b2",
    "\u0664",
    "\u20ac",
]
TEXTS = Path(__file__).parents[3] / "console" / "tests" / "sqltokens.json"
KINDS = {"word": "w", "name": "n", "string": "s", "comment": "c", "other": "o"}


def test_the_console_splits_the_same_texts_in_the_same_way():
    """`console/tests/tokens.test.ts` reads these with the page's own reader: a text, the engine,
    and the parts it has, each as its kind's first letter and where it starts and ends, counted as
    JavaScript does. Write them again, once a text is split in another way, with
    TOFT_WRITE_ANSWERS=1."""
    chance = random.Random(121)
    said = []
    for n in range(1600):
        text = "".join(chance.choice(PIECES) for _ in range(chance.randint(1, 14)))
        engine = (ORACLE, POSTGRES, SQLITE, DUCKDB)[n % 4]
        units = [0]  # letters of JavaScript's before each of the text
        for letter in text:
            units.append(units[-1] + (2 if ord(letter) > 0xFFFF else 1))
        parts = []
        try:
            for token in sql_tokens(text, engine):
                parts.append(f"{KINDS[token.kind]}{units[token.start]}-{units[token.end]}")
        except UnendedSql as exc:  # the page goes on: that part ends with the text
            of = {"a comment": "c", "a quoted name": "n"}.get(exc.what, "s")
            parts.append(f"{of}{units[exc.start]}-{units[-1]}")
        said.append([engine, text, " ".join(parts)])
    whole = "[\n" + ",\n".join(json.dumps(row) for row in said) + "\n]\n"
    if os.environ.get("TOFT_WRITE_ANSWERS"):
        TEXTS.write_text(whole, encoding="utf-8", newline="\n")
    assert json.loads(TEXTS.read_text(encoding="utf-8")) == said


# -- the names in a condition ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("customer_id = 1", ["customer_id"]),
        ("customer_id=1", ["customer_id"]),
        ("customer_id =", ["customer_id"]),  # still typed
        ("WHERE o.Customer_ID >= 1e5 AND o.status <> 'open'", ["o.customer_id", "o.status"]),
        ('"o"."customer_id" = c.id', ["o.customer_id", "c.id"]),
        ("[order lines].`day` < DATE '2026-12-01'", ["order lines.day"]),
        ("region IN ('north', N'south')", ["region"]),
        ("region is not null and paid is null", ["region", "paid"]),
        ("name like 'A%' escape '!'", ["name"]),
        ("day between :a and @b", ["day"]),
        ("day between date '2026-12-01' and date '2026-12-31'", ["day"]),
        ("lower(o.name) = $1 or x.id = %(id)s", ["o.name", "x.id"]),
        ("y = {y} and z = &z", ["y", "z"]),
        ("created::date = 1_000 and code = 0xFF and n = 1.x", ["created", "code", "n"]),
        ("date = 1 and type = 2", ["date", "type"]),  # what may be a column's name is one
        ('"order" = 1 and [Group] = 2 or null = 3', ["order", "group"]),  # so is any in quotes
        ("1 = 1", []),
        ("=", []),
    ],
)  # fmt: skip
def test_a_condition_asks_about_its_names_and_not_about_its_values(text, names):
    assert [".".join(name.parts) for name in condition_names(text) or []] == names
    assert condition_names(text) is not None


@pytest.mark.parametrize(
    "text",
    ["customer_id", "o.customer_id", "orders in the north", "looks like rain", "what is new", "",
     "lines between stores", "it's between us", "day 2026-12-01", "100%", 'like "a', "like",
     '"customer_id",'],
)  # fmt: skip
def test_plain_words_are_no_condition(text):
    assert condition_names(text) is None


@pytest.mark.parametrize("quote", ["'", '"', "`", "[", "/*", "--", "(", "$$", "%(", "{"])
def test_a_condition_that_is_not_closed_is_read_too_and_a_long_one_in_no_time(quote):
    assert condition_names(f"key = {quote}{MARKER}") is not None
    began = time.perf_counter()
    condition_names(f"key = {quote * 100_000}")
    assert time.perf_counter() - began < 5


def test_long_words_that_compare_nothing_are_read_in_no_time():
    began = time.perf_counter()
    assert condition_names("like is " * 50_000) is None
    assert time.perf_counter() - began < 5


def test_a_value_that_was_typed_is_among_no_names():
    for value in (f"'{MARKER}'", f"'{MARKER}", f"N'{MARKER}'", f":{MARKER}", f"'it''s {MARKER}'"):
        assert MARKER.casefold() not in repr(condition_names(f"password = {value}")).casefold()
