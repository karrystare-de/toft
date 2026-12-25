"""SQLite gives no place through Python, so toft asks it for one (ticket 121). No line may be said
that is not the wrong one: 2,000 made texts, each with one thing wrong in it, hold it to that."""

from __future__ import annotations

import random
import sqlite3

import pytest

from toft_db.types.sqlite.refused import refused_sql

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
    for n in range(1000):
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
    assert placed == 1000


def test_a_name_that_only_a_view_has_wrong_is_none_of_this_text(conn):
    conn.executescript(
        "CREATE TABLE gone (region); CREATE VIEW broken AS SELECT region FROM gone;"
        "DROP TABLE gone; CREATE TABLE gone (other);"
    )
    said, e = refusal(conn, "SELECT region FROM orders\nUNION ALL SELECT * FROM broken")
    assert said == "no such column: region"
    assert e.at is None and e.message == "region: there is no such column"
