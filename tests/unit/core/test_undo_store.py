"""toft.core.undo_store: a small made-up catalog, of books, keeps its last changes for an undo, and
says which are half done in another catalog."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.undo_store import (
    CHANGES_KEPT,
    UNDO_TABLES,
    BegunRow,
    ChangeRow,
    UndoStore,
    changed_since,
    is_as_seen,
    marked,
    no_change,
    parts_of,
)

NOON = datetime(2026, 12, 14, 12, tzinfo=UTC)
HOUR = timedelta(hours=1)
LENT = "books.lend"  # another module's, which takes them back itself


@dataclass
class Journal:
    shelves: dict[str, list[str]] = field(default_factory=dict)
    at: dict[str, list[str]] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return bool(self.shelves)


@dataclass(frozen=True)
class Left:
    gone: list[str] = field(default_factory=list)


class Books(UndoStore[Journal, Left]):
    NAME = "books"
    MIGRATIONS = (f"CREATE TABLE books (id TEXT PRIMARY KEY, shelf TEXT) STRICT; {UNDO_TABLES}",)
    JOURNAL, LEFT, OF = Journal, Left, "the books"
    time = NOON

    def now(self) -> datetime:
        return self.time

    def move(self, id_: str, shelf: str) -> None:
        was = self.one("SELECT shelf FROM books WHERE id = ?", (id_,))
        self.execute("INSERT OR REPLACE INTO books VALUES (?, ?)", (id_, shelf))
        if self.journal is not None:
            self.journal.shelves[id_] = [was["shelf"] if was else "", shelf]


class Lending(Books):
    KEPT_APART = LENT


@pytest.fixture(params=[Books, Lending])
def books(request, tmp_path: Path) -> Iterator[Books]:
    """The store alone, and with an operation whose changes are kept apart: the same but for
    those."""
    with request.param(tmp_path / "books.sqlite") as catalog:
        yield catalog


@pytest.fixture
def lending(tmp_path: Path) -> Iterator[Lending]:
    with Lending(tmp_path / "books.sqlite") as catalog:
        yield catalog


def move(catalog: Books, run_id: str, shelf: str, operation: str = "books.move") -> None:
    with catalog.changing(run_id, operation):
        catalog.move("dune", shelf)


def kept(catalog: Books) -> list[str]:
    return [change.run_id for change in catalog.kept_changes()]


def raised(work: Callable[[], Any]) -> HandlerError:
    with pytest.raises(HandlerError) as e:
        work()
    return e.value


# -- a change --------------------------------------------------------------------------------------


def test_what_a_change_replaced_is_kept_under_its_run_the_newest_first(books):
    move(books, "R1", "a")
    move(books, "R2", "b")
    first, second = Journal({"dune": ["", "a"]}), Journal({"dune": ["a", "b"]})
    assert books.kept_changes() == [
        ChangeRow("R2", "books.move", stamp(NOON), second),
        ChangeRow("R1", "books.move", stamp(NOON), first),
    ]
    assert books.change_to_undo("R1") == books.kept_changes()[1]
    assert books.changes("run_id > ?", ("R1",)) == books.kept_changes()[:1]
    assert books.journal is None  # nothing is added to it once the change is made


def test_a_change_of_no_run_or_that_replaced_nothing_is_not_kept(books):
    move(books, "R1", "a")
    with books.changing(None, "books.move"):
        books.move("dune", "b")
    with books.changing("R3", "books.move"):
        pass
    assert kept(books) == ["R1"]
    assert books.one("SELECT shelf FROM books") == {"shelf": "b"}


def test_a_change_that_fails_changes_nothing_and_leaves_no_journal(books):
    def fails() -> None:
        with books.changing("R1", "books.move"):
            books.move("dune", "a")
            raise HandlerError(ErrorCategory.CONFLICT, "NO", "no")

    assert raised(fails).code == "NO"
    assert (books.journal, kept(books), books.query("SELECT * FROM books")) == (None, [], [])


def test_what_a_change_makes_elsewhere_ends_in_its_transaction(books):
    class Making:
        def end(self, catalog: Books, /) -> None:
            assert catalog.journal is None and catalog.one("SELECT shelf FROM books")
            if not catalog.end("R1"):
                raise HandlerError(ErrorCategory.CONFLICT, "BUSY", "busy")

    def makes() -> None:
        with books.changing("R1", "books.move", Making()):
            books.move("dune", "a")

    assert raised(makes).code == "BUSY"  # it never began, or was taken back
    assert (kept(books), books.query("SELECT * FROM books")) == ([], [])
    books.begin("R1", stamp(NOON), Left())
    makes()
    assert (kept(books), books.begun()) == (["R1"], [])


def test_the_line_of_a_change_names_the_first_thing_of_it():
    change = ChangeRow("R1", "books.move", "2026-12-14", Journal())
    line = {"run_id": "R1", "operation": "books.move", "made_at": "2026-12-14"}
    assert change.told(iter(["dune", "emma"])) == line | {"artifact": "dune"}
    assert change.told([]) == line | {"artifact": None}


# -- how long, and how many ------------------------------------------------------------------------


def test_a_change_can_be_undone_for_an_hour(books):
    move(books, "R1", "a")
    books.time = NOON + HOUR - timedelta(milliseconds=1)
    assert kept(books) == ["R1"] == [books.change_to_undo("R1").run_id]
    books.time = NOON + HOUR
    assert kept(books) == []
    assert raised(lambda: books.change_to_undo("R1")).code == "CHANGE_NOT_FOUND"
    assert len(books.changes()) == 1  # a read erases nothing


def test_the_next_change_erases_what_an_old_one_replaced_from_the_file_too(books):
    move(books, "R1", "a-secret-typed-by-mistake")
    move(books, "R2", "b")
    books.time = NOON + HOUR
    with books.changing(None, "books.move"):
        assert [change.run_id for change in books.changes()] == []
    files = [books.path, books.path.with_name("books.sqlite-wal")]
    assert not any(b"a-secret-typed" in path.read_bytes() for path in files if path.exists())


def test_the_last_hundred_are_kept(books):
    for n in range(CHANGES_KEPT + 2):
        move(books, f"R{n:03}", str(n))
    assert (len(kept(books)), kept(books)[-1]) == (CHANGES_KEPT, "R002")


def test_the_newest_is_the_one_made_last_though_the_clock_was_put_back(books):
    """A run's id has its time in front: those from when the clock was ahead are the greatest."""
    for n in range(CHANGES_KEPT):
        move(books, f"R{n:03}", str(n))
    move(books, "A1", "a")
    move(books, "A2", "b")
    assert kept(books)[:3] == ["A2", "A1", f"R{CHANGES_KEPT - 1:03}"]
    assert (len(kept(books)), kept(books)[-1]) == (CHANGES_KEPT, "R002")


def test_an_undone_change_is_dropped(books):
    move(books, "R1", "a")
    move(books, "R2", "b")
    books.drop_change("R1")
    assert kept(books) == ["R2"]


def test_a_run_without_a_change_is_refused_with_what_can_be_undone(books):
    error = raised(lambda: books.change_to_undo("R9"))
    assert (error.category, error.code) == (ErrorCategory.NOT_FOUND, "CHANGE_NOT_FOUND")
    assert (error.message, error.hint) == (
        "no change to undo by that run here",
        "The last 100 changes made to the books can be undone, each once and for an hour. A "
        "link's or a tag's is undone with toft artifacts undo RUN_ID.",
    )
    assert (no_change("the books").message, no_change("the books").hint) == (
        error.message, error.hint,
    )  # fmt: skip


def test_what_was_changed_again_is_refused_with_why():
    error = changed_since("its shelf was changed again")
    assert (error.category, error.code, error.message, error.hint) == (
        ErrorCategory.CONFLICT, "CHANGED_SINCE",
        "it can't be undone any more: its shelf was changed again",
        "Undo takes back one change and no later one, so nothing was changed. Change it as you "
        "want it now.",
    )  # fmt: skip
    assert changed_since("it is gone", "Buy it again.").hint == "Buy it again."


# -- those of an operation that its module takes back itself ---------------------------------------


def test_what_is_kept_apart_is_no_change_to_undo_and_outlives_the_others(lending):
    move(lending, "R1", "a", LENT)
    move(lending, "R2", "b")
    assert kept(lending) == ["R2"]
    assert raised(lambda: lending.change_to_undo("R1")).code == "CHANGE_NOT_FOUND"
    lending.time = NOON + 2 * HOUR
    move(lending, "R3", "c")
    assert [change.run_id for change in lending.changes()] == ["R3", "R1"]
    lending.carry_over(None)
    assert [change.run_id for change in lending.changes()] == ["R1"]


def test_the_last_hundred_of_each_kind_are_kept(lending):
    for n in range(CHANGES_KEPT + 1):
        for operation, run_id in ((LENT, f"A{n:03}"), ("books.move", f"B{n:03}")):
            move(lending, run_id, run_id, operation)
    assert (len(kept(lending)), kept(lending)[-1]) == (CHANGES_KEPT, "B001")
    apart = lending.changes("operation = ?", (LENT,))
    assert (len(apart), apart[-1].run_id) == (CHANGES_KEPT, "A001")


# -- the marks of the artifacts --------------------------------------------------------------------


def test_a_mark_tells_two_changes_of_one_time_apart_and_is_taken_apart_again():
    first, second = marked("9:00", "01A"), marked("9:00", "01B")
    assert first != second and parts_of(first) == ("9:00", "01A")
    assert marked("9:00", "") == "9:00" and parts_of("9:00") == ("9:00", "")  # an older toft's


@pytest.mark.parametrize(
    ("seen", "mark", "same"),
    [
        ("9:00 01A", "9:00 01A", True),
        ("9:00 01A", "9:00 01B", False),
        ("9:00 01A", "9:00", False),
        ("9:00", "9:00 01A", True),  # who says a time has seen no mark
        ("9:00", "9:01 01A", False),
        ("9:00", "9:00", True),
        ("9:00", "", False),
    ],
)
def test_who_saw_it_as_it_is_says_its_mark_or_its_time_alone(seen, mark, same):
    assert is_as_seen(seen, mark) is same


def test_the_marks_before_and_after_a_change_are_kept_with_it(books):
    move(books, "R1", "a")
    books.keep_marks("R1", {"dune": ["1", "2"]})
    assert books.change_to_undo("R1").journal.at == {"dune": ["1", "2"]}
    books.keep_marks("R1", {"dune": ["2", "3"]})  # by the same change again
    assert books.change_to_undo("R1").journal.at == {"dune": ["1", "3"]}
    books.keep_marks("R1", {"dune": ["8", "9"]})  # something else came between
    assert books.change_to_undo("R1").journal.at == {"dune": ["8", "9"]}
    assert books.change_to_undo("R1").journal.shelves == {"dune": ["", "a"]}


def test_no_marks_are_kept_for_a_change_that_is_not(books):
    move(books, "R1", "a")
    books.keep_marks("R2", {"dune": ["1", "2"]})
    books.time = NOON + HOUR
    books.keep_marks("R1", {"dune": ["1", "2"]})
    assert [change.journal.at for change in books.changes()] == [{}]


# -- what is half done in the other catalog --------------------------------------------------------


def test_what_began_is_there_until_its_rows_are_written(books):
    books.begin("R2", "2", Left(["emma"]))
    books.begin("R1", "1", Left(["dune"]), back=True)
    first = BegunRow("R1", "1", 1, Left(["dune"]))
    assert books.begun() == [first, BegunRow("R2", "2", 0, Left(["emma"]))]
    assert (books.end("R2"), books.end("R2")) == (True, False)
    assert books.begun() == [first]


def test_what_is_taken_back_can_t_be_written_any_more(books):
    books.begin("R1", "1", Left(["dune"]))
    assert books.take_back("R1") == BegunRow("R1", "1", 1, Left(["dune"]))
    assert not books.end("R1")
    assert books.take_back("R1") is not None  # again, after it stopped once more
    books.forget_begun("R1")
    assert (books.begun(), books.take_back("R1")) == ([], None)


def test_what_a_run_begins_again_takes_the_place_of_what_it_began(books):
    books.begin("R1", "1", Left(["dune"]))
    books.begin("R1", "2", Left(["emma"]), back=True)
    assert books.begun() == [BegunRow("R1", "2", 1, Left(["emma"]))]


def test_a_restore_ends_every_undo_and_keeps_what_is_half_done(books):
    move(books, "R1", "a")
    books.begin("R2", "2", Left(["emma"]))
    books.carry_over(None)
    assert (books.changes(), [row.run_id for row in books.begun()]) == ([], ["R2"])


def test_the_tables_hold_what_they_always_did(books):
    """Two modules' catalogs were made with this text: a new column is a migration of its own."""
    made = {name: " ".join(sql.split()) for name, sql in books.query(
        "SELECT name, sql FROM sqlite_schema WHERE name IN ('changes', 'begun')",
        row=lambda name, sql: (name, sql),
    )}  # fmt: skip
    assert made == {
        "changes": "CREATE TABLE changes ( run_id TEXT NOT NULL PRIMARY KEY, operation TEXT NOT "
        "NULL, made_at TEXT NOT NULL, what TEXT NOT NULL ) STRICT",
        "begun": "CREATE TABLE begun ( run_id TEXT NOT NULL PRIMARY KEY, begun_at TEXT NOT NULL, "
        "back INTEGER NOT NULL CHECK (back IN (0, 1)), what TEXT NOT NULL ) STRICT",
    }
