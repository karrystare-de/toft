"""SQLite gives no place through Python, so toft asks it for one (ticket 121). No line may be said
that is not the wrong one: 4,000 made texts, each with something wrong in it, hold it to that."""

from __future__ import annotations

import random
import re
import sqlite3

import pytest

from toft.core.errors import Place
from toft.core.sql_text import NO_COLUMN
from toft_db.types.sqlite.refused import _read, refused_sql

# one for each kind of mistake: the word, the texts it is right in, and those it is wrong in
KINDS = [
    (
        "region",
        ["(SELECT max(region) FROM orders)", "(SELECT o.region FROM orders o)", "'region'"]
        + ["1 AS region", "/* region */ 1", "(SELECT 1 FROM orders ORDER BY region)"]
        + ["(SELECT region FROM (SELECT 1 AS region))"],
        ["(SELECT region FROM lands)", "(SELECT l.region FROM lands l)", "lands.region"]
        + ["(SELECT region FROM (SELECT 1 AS regio))"],
    ),
    (
        "customer",
        ["(SELECT customer FROM orders)", "(SELECT 1 FROM orders customer)", "2 AS customer"]
        + ["(WITH customer AS (SELECT 1) SELECT * FROM customer)"],
        ["(SELECT 1 FROM customer)", "(SELECT 1 FROM orders JOIN main.customer USING (id))"],
    ),
    (
        "summ",
        ["1 AS summ", "(SELECT summ FROM (SELECT 1 AS summ))"],
        ["summ(1)", "abs(summ(1, 2))"],
    ),
    (
        "id",
        ["id", "(SELECT id FROM orders)", "(SELECT o.id FROM orders o, lands l)"],
        ["(SELECT id FROM orders, lands)", "(SELECT 1 FROM orders o, lands WHERE id = 1)"],
    ),
    (
        "sum",
        [
            "(SELECT sum(id) FROM orders)",
            "(SELECT 1 FROM orders GROUP BY id HAVING sum(id) > 1)",
            "3 AS sum",
        ],
        ["(SELECT 1 FROM orders WHERE sum(id) > 1)", "(SELECT sum(sum(id)) FROM orders)"],
    ),
    ("abs", ["abs(1)", "abs(id)", "4 AS abs"], ["abs()", "abs(1, 2)"]),
]


@pytest.fixture
def conn():
    with sqlite3.connect(":memory:") as con:
        con.executescript(
            "CREATE TABLE orders (id, region, customer, amount, day);CREATE TABLE lands (id, land);"
        )
        yield con
    con.close()


def refusal(conn, sql):
    """SQLite's own words for `sql`, and what toft makes of them."""
    try:
        conn.execute(f"EXPLAIN {sql}").close()
    except sqlite3.OperationalError as exc:
        return str(exc), refused_sql(conn, "local", exc, sql)
    except sqlite3.Error:  # it has binds
        pass
    return None, None


def in_any_case(rnd, text, word):
    """`word` in letters of its own at each place."""
    first, *rest = text.split(word)
    for after in rest:
        first += "".join(rnd.choice((c.lower(), c.upper())) for c in word) + after
    return first


def test_the_line_of_a_wrong_name_is_that_of_a_wrong_one(conn):
    rnd = random.Random(121)
    placed = 0
    for n in range(2000):
        word, right, wrong = KINDS[n % len(KINDS)]
        lines = [(rnd.choice(right), False) for _ in range(rnd.randrange(7))]
        lines += [(rnd.choice(wrong), True) for _ in range(rnd.choice((1, 1, 1, 2)))]
        rnd.shuffle(lines)
        texts = [in_any_case(rnd, text, word) for text, _ in lines]
        sql = "SELECT\n" + ",\n".join(texts) + "\nFROM lands"
        said, e = refusal(conn, sql)
        assert e is not None, (said, sql)
        if e.at is not None:
            placed += 1
            assert lines[e.at.line - 2][1], (said, e.at, sql)
            there = sql.splitlines()[e.at.line - 1][e.at.column - 1 :]
            assert there.casefold().removeprefix("main.").startswith((word, "l.", "lands."))
    assert placed == 2000


def test_a_name_that_only_a_view_has_wrong_is_none_of_this_text(conn):
    conn.executescript(
        "CREATE TABLE gone (region); CREATE VIEW broken AS SELECT region FROM gone;"
        "DROP TABLE gone; CREATE TABLE gone (other);"
    )
    said, e = refusal(conn, "SELECT region FROM orders\nUNION ALL SELECT * FROM broken")
    assert said == "no such column: region"
    assert e.at is None and e.message == "region: there is no such column"


GOOD = [
    "SELECT id, amount * 1e-5 AS x\nFROM orders o\nWHERE amount > 1e-3\n  AND region = 1\n"
    "  AND customer <> 'a, (b'\nORDER BY id\nLIMIT 10",
    "SELECT id, sum(amount) OVER w,\n max(day) OVER (PARTITION BY id)\nFROM orders o\n"
    "WINDOW w AS (PARTITION BY region)\nORDER BY id\nLIMIT 10",
    "WITH x AS (\n SELECT id FROM orders WHERE region != 'EU'\n)\n"
    "SELECT x.id,\n count(*) FILTER (WHERE land <> 1)\nFROM x\nLEFT JOIN lands ON lands.id = x.id\n"
    "GROUP BY x.id\nHAVING count(*) > 1",
    "SELECT CASE WHEN region = 'EU' THEN 1 ELSE 2 END AS k,\n CAST(amount AS INTEGER),\n"
    " x'3b', 0x1F, .5, 5., 1.5e+10\nFROM orders -- 1e, WINDOW\nWHERE region IN ('a', 'b')\n"
    "  AND day BETWEEN @a AND $b",
    "SELECT region || ';' || customer, amount << 2,\n amount >= 3, amount == 3, NOT id\n"
    "FROM orders NATURAL JOIN lands\nUNION ALL\nSELECT id, land, 1, 2, 3 FROM lands\n"
    "ORDER BY 1 COLLATE NOCASE DESC NULLS LAST",
    "SELECT *\nFROM (VALUES (1, 2), (3, 4)) v\nCROSS JOIN lands\n"
    "WHERE EXISTS (SELECT 1 FROM orders WHERE id IS NOT NULL)\nLIMIT 5\nOFFSET 2",
    "SELECT json_extract(region, '$.a') -> 'x' ->> 'y', id ISNULL,\n region LIKE 'a%' ESCAPE '!'\n"
    "FROM orders\nWHERE (id, region) IN (SELECT id, land FROM lands)\n  AND ~id = -1",
]
BROKEN = [
    "FORM",
    "ADN",
    "ODRER",
    "BBY",
    "x",
    "y z",
    ",",
    ")",
    "(",
    "AND",
    "=",
    "1",
    "'s'",
    "SELECT",
]
BROKEN += [
    ".",
    "AS",
    "END",
    "+",
    "e",
    "1e",
    "1e-",
    "#",
    ":",
    "NOT",
    "ON",
    "WINDOW",
    "OVER",
    "",
    "!",
]
# a word or a sign as SQLite reads one; a comment and a blank are none
WORD = re.compile(
    r"""--[^\n]* | \s+ | (?P<word>
    [xX]?'[^']*'? | 0[xX]\w* | (?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?[A-Za-z_]*
    | [:@$]?[A-Za-z_]\w* | \#\d+ | ->>|->|\|\||<<|>>|<=|>=|<>|!=|== | .)""",
    re.VERBOSE | re.DOTALL,
)


def words_of(sql):
    return [found.span() for found in WORD.finditer(sql) if found["word"]]


def stops_at(conn, sql, said, at):
    """Whether SQLite stops at letter `at`: it reads from left to right, so what stands before is
    not refused in the words that all of it is, and what goes on from there is. It looks at two
    words more before it takes WINDOW for more than a name."""
    ends = [end for start, end in words_of(sql) if start >= at]
    named = said.partition('"')[2].rpartition('"')[0]
    return (
        sql.startswith(named, at)
        and refusal(conn, sql[:at])[0] != said
        and refusal(conn, sql[: ends[:3][-1]])[0] == said
    )


def test_the_line_of_a_text_that_can_not_be_read_is_the_one_where_sqlite_stops(conn):
    rnd = random.Random(1212)
    placed = refused = 0
    while refused < 2000:
        sql = rnd.choice(GOOD)
        start, end = rnd.choice(words_of(sql))
        broken, after = rnd.choice(BROKEN), sql[start:end] if rnd.random() < 0.4 else ""
        sql = (
            f"{sql[:start]}{broken} {after}{sql[end:]}"
            if after
            else sql[:start] + broken + sql[end:]
        )
        said, e = refusal(conn, sql)
        if said is None or not said.startswith(("near ", "unrecognized ")):
            continue
        refused += 1
        if "never ends" in e.message:  # what the splitter says of itself
            continue
        assert e.at is not None, (said, sql)
        placed += 1
        *before, _ = sql.splitlines(keepends=True)[: e.at.line]
        assert stops_at(conn, sql, said, len("".join(before)) + e.at.column - 1), (said, e.at, sql)
    assert placed > 1900, placed


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        (
            "SELECT id\nFROM orders\nWHERE amount > 1e-3\n  ADN region = 1\n  AND id = 1",
            "line 4: ADN: the SQL",
        ),
        (
            "SELECT id, sum(amount) OVER w\nFROM orders\nWINDOW w AS (PARTITION BY region)\n"
            "ODRER BY id\nLIMIT 10",
            "line 4: ODRER: the SQL",
        ),
        ("SELECT id\nFROM orders\nWHERE amount > 1e", "line 3: the SQL cannot"),
        ("SELECT id\nFROM orders\nWHERE amount > 1e-3 AND", "line 3, at the end: the SQL ends"),
        ("SELECT id, id\nFROM orders,\n, lands", "line 3: `,`: the SQL"),
        ("SELECT id, 10\nFROM orders\nLIMIT 10\n10", "line 4: the SQL"),
        ("SELECT id != 1,\n id ! 1", "line 2: `!`: the SQL"),
        ("SELECT id == 1,\n id = = 1", "line 2: `=`: the SQL"),
    ],
)
def test_the_word_that_can_not_be_read_on_from(conn, sql, message):
    e = refusal(conn, sql)[1]
    assert e.message.startswith(message), e.message


@pytest.mark.parametrize(
    ("sql", "code", "place"),
    [
        ("SELECT id,\n [khách hàng] FROM orders", "NO_SUCH_COLUMN", (2, 2)),
        ("SELECT id,\n `khách hàng` FROM orders", "NO_SUCH_COLUMN", (2, 2)),
        ('SELECT id,\n o."khách hàng" FROM orders o', "NO_SUCH_COLUMN", (2, 2)),
        ('SELECT id,\n [khách ""hàng"] FROM orders', "NO_SUCH_COLUMN", (2, 2)),
        ("SELECT id,\n orders.[a.b] FROM orders", "NO_SUCH_COLUMN", (2, 2)),
        ("SELECT id\nFROM [đơn hàng]", "NO_SUCH_TABLE", (2, 6)),
        ("SELECT id\nFROM orders, [đơn hàng]", "NO_SUCH_TABLE", (2, 14)),
    ],
)
def test_a_name_with_a_blank_in_it_has_its_place(conn, sql, code, place):
    e = refusal(conn, sql)[1]
    assert e.code == code and e.at == Place(*place)
    assert e.message.startswith(f"line {place[0]}: there is no such ")  # quoted: never said


def test_the_quotes_that_sqlite_puts_round_a_name_are_none_of_it():
    """A build of SQLite that takes no text in double quotes says it so."""
    said = 'no such column: "khách hàng" - should this be a string literal in single-quotes?'
    assert _read(said) == (NO_COLUMN, "khách hàng")
    assert _read('no such column: a"b') == (NO_COLUMN, 'a"b')
