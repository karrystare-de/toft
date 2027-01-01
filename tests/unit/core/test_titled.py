"""toft.core.titled: a book of a small made-up module, as a call names it. What artifacts answer is
a stand-in's: the modules' own tests ask the real ones."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from toft.core.ages import stamp
from toft.core.catalog import Catalog
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.tenant import TenantContext, toft_home
from toft.core.titled import (
    MAKING_S,
    SHOWN,
    Held,
    HeldRow,
    Stopped,
    Titled,
    Words,
    is_over,
    left_halfway,
    stopped,
)
from toft.core.undo_store import BegunRow

DUNE, EMMA, ATLAS = new_id(), new_id(), new_id()


@dataclass(frozen=True)
class Row:
    id: str
    read: int = 0


class Shelf(Catalog):
    NAME = "books"
    MIGRATIONS = ("CREATE TABLE books (id TEXT PRIMARY KEY, read INTEGER NOT NULL) STRICT",)


class Book(HeldRow[Row]):
    words = Words(
        code="BOOK", a="a book", many="books", called="name", show="toft books show",
        every="toft books list", others=" (--read for those too).", find="toft books find PART",
        example="toft books add Dune", repair="toft books doctor --repair",
        upgrade="toft --tenant personal books list",
    )  # fmt: skip

    def refuse_away(self) -> None:
        if self.about["status"] != "active":
            raise self.words.error(ErrorCategory.CONFLICT, "AWAY", "it is away", "Bring it back.")


class Books(Titled[Book, Shelf]):
    TYPE = "book"
    CATALOG = Shelf
    NAMES = ("books.names", "books")
    words = Book.words

    def rows(self, ids: Any, *, personal: bool = False) -> dict[str, Row]:
        if (catalog := self.catalog(personal=personal)) is None:
            return {}
        with catalog:
            return {row.id: row for row in catalog.query("SELECT * FROM books", row=Row)
                    if row.id in ids}  # fmt: skip

    def by_id(self, id_: str, *, personal: bool = False) -> Book | None:
        got = self.got(id_, personal=personal)
        row = self.rows([id_], personal=personal).get(id_)
        about = self.said(got, id_, lambda: row is not None)
        return None if about is None else Book(about, personal, row)

    def apart(self, ids: Any, *, personal: bool) -> Mapping[str, tuple[bool, str]]:
        return {id_: (not row.read, " (read)" if row.read else "")
                for id_, row in self.rows(ids, personal=personal).items()}  # fmt: skip


@dataclass
class Calls:
    """A call's context, whose artifacts are `kept`: per id its type, its title and its status."""

    tenant: TenantContext
    kept: dict[str, tuple[str, str, str]] = field(default_factory=dict)
    secrets: list[str] = field(default_factory=list)
    made: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    refuses: dict[str, HandlerError] = field(default_factory=dict)

    def mark_secret(self, value: str) -> None:
        self.secrets.append(value)

    def dispatch(self, operation: str, /, *, check: bool = True, **params: Any) -> Any:
        self.made.append((operation, params))
        if operation in self.refuses:
            if check:
                raise self.refuses[operation]
            return _failed(self.refuses[operation])
        name = operation.partition(".")[2].replace("names", "titles")
        return getattr(self, name)(**params)

    def get(self, id: str) -> Any:
        if id not in self.kept:
            return _failed(HandlerError(ErrorCategory.NOT_FOUND, "ARTIFACT_NOT_FOUND", "no"))
        return _answer(self.about(id))

    def about(self, id_: str) -> dict[str, Any]:
        type_, name, status = self.kept[id_]
        before = "personal:" if id_.startswith("personal:") else ""
        return {"id": id_, "type": type_, "name": before + name, "status": status}

    def find(self, *, type: str, level: str, limit: int, status: str = "active",
             name: str | None = None, exact: bool = False, ids: Any = None) -> Any:  # fmt: skip
        found = [self.about(id_) for id_ in self.kept]
        return _answer({"artifacts": [
            one for one in found
            if one["type"] == type and status in ("all", one["status"])
            and one["id"].startswith("personal:") == (level == "personal")
            and (name is None or one["name"].casefold() == name.casefold())
            and (ids is None or one["id"].removeprefix("personal:") in ids)
        ]})  # fmt: skip

    def titles(self) -> Any:
        return _answer({"books": [self.about(id_) for id_ in self.kept]})

    def register(self, **params: Any) -> Any:
        return _answer({"id": DUNE})

    def rename(self, **params: Any) -> Any:
        return _answer({"marks": ["1", "2"]})

    def marks(self, ids: list[str]) -> Any:
        return _answer({"artifacts": [{"id": id_, "tags": ["new"]} for id_ in ids]})


def _answer(report: Any) -> Any:
    return SimpleNamespace(ok=True, report=report, errors=())


def _failed(error: HandlerError) -> Any:
    def raise_for_error() -> None:
        raise error

    return SimpleNamespace(ok=False, report={}, errors=(error,), raise_for_error=raise_for_error)


@pytest.fixture
def calls(seed) -> Calls:
    seed("acme", "personal")
    return Calls(TenantContext.at(toft_home(), "acme"))


@pytest.fixture
def books(calls) -> Books:
    return Books(calls)


def put(books: Books, id_: str, name: str, *, read: int | None = 0, status: str = "active",
        type_: str = "book") -> None:  # fmt: skip
    """A book's artifact, and its row unless `read` is None."""
    books.context.kept[id_] = (type_, name, status)
    if read is not None:
        with books.to_write() as catalog:
            catalog.execute("INSERT INTO books VALUES (?, ?)", (id_, read))


def refused(work: Callable[[], Any], code: str) -> HandlerError:
    with pytest.raises(HandlerError) as e:
        work()
    assert e.value.code == code
    return e.value


# -- which one -------------------------------------------------------------------------------------


def test_one_is_named_by_its_id_or_its_title_in_any_case(books):
    put(books, DUNE, "Dune")
    for given in (DUNE, "dune", "DUNE"):
        found = books.named(given)
        assert (found.ref, found.id, found.title, found.whole) == (DUNE, DUNE, "Dune", Row(DUNE))
    assert found.to_change is found


def test_what_is_typed_and_what_it_names_are_kept_out_of_run_history(books, calls):
    put(books, DUNE, "Dune")
    books.named("dune")
    assert {"dune", "Dune"} <= set(calls.secrets)


def test_of_several_with_a_title_it_names_the_one_still_to_read(books):
    put(books, DUNE, "Dune", read=1)
    put(books, EMMA, "Dune")
    assert books.named("Dune").id == EMMA


def test_of_several_with_a_title_it_names_the_one_not_put_away(books):
    put(books, DUNE, "Dune", status="archived")
    put(books, EMMA, "Dune", read=1)
    assert books.named("Dune").id == EMMA
    refused(lambda: books.named(DUNE).to_change, "BOOK_AWAY")


def test_several_that_nothing_tells_apart_are_listed_those_to_read_first(books):
    put(books, DUNE, "Dune", read=1)
    put(books, EMMA, "Dune")
    put(books, ATLAS, "Dune")
    error = refused(lambda: books.named("Dune"), "BOOK_AMBIGUOUS")
    assert (error.category, error.message) == (
        ErrorCategory.INVALID_INPUT, "3 books have that name",
    )  # fmt: skip
    assert error.hint == f"Pass the id of the one you mean: {EMMA}, {ATLAS}, {DUNE} (read)"


def test_where_nothing_tells_them_apart_their_ids_are_the_hint(calls):
    class Films(Books):
        apart = Titled.apart

    films = Films(calls)
    put(films, DUNE, "Dune", read=1)
    put(films, EMMA, "Dune")
    error = refused(lambda: films.named("Dune"), "BOOK_AMBIGUOUS")
    assert error.hint == f"Pass the id of the one you mean: {DUNE}, {EMMA}"


def test_a_hint_lists_ten_of_many(books):
    for _ in range(SHOWN + 2):
        put(books, new_id(), "Dune")
    error = refused(lambda: books.named("Dune"), "BOOK_AMBIGUOUS")
    assert error.message == "12 books have that name" and error.hint.count(", ") == SHOWN - 1


def test_a_wrong_title_is_answered_with_the_closest(books):
    put(books, DUNE, "Dune")
    error = refused(lambda: books.named("Dume"), "BOOK_NOT_FOUND")
    assert (error.category, error.message, error.hint) == (
        ErrorCategory.NOT_FOUND, "no book has that name or id",
        "Did you mean `Dune`? List them: toft books list (--read for those too).",
    )  # fmt: skip
    far = refused(lambda: books.named("Middlemarch"), "BOOK_NOT_FOUND")
    assert far.hint == "List them: toft books list (--read for those too)."


def test_a_title_that_only_personal_has_is_told_with_its_prefix(books):
    put(books, f"personal:{DUNE}", "Dune", read=None)
    error = refused(lambda: books.named("Dune"), "BOOK_NOT_FOUND")
    assert error.hint.startswith("Did you mean `personal:Dune`?")


def test_from_a_tenant_one_of_personal_s_is_named_and_not_changed(books, calls):
    personal = TenantContext.at(toft_home(), "personal")
    with Shelf.for_tenant(personal) as catalog:
        catalog.execute("INSERT INTO books VALUES (?, 0)", (DUNE,))
    put(books, f"personal:{DUNE}", "Dune", read=None)
    for given in (f"personal:{DUNE}", "personal:dune"):
        found = books.named(given)
        assert (found.ref, found.id, found.personal) == (f"personal:{DUNE}", DUNE, True)
        assert found.whole == Row(DUNE)
    assert "personal:dune" in calls.secrets  # as it was typed too
    refused(lambda: books.refuse_personal(" personal:dune", "books.read"), "PERSONAL_READ_ONLY")
    assert (books.level(True), books.level(False)) == ("personal", "tenant")
    assert books.read_only(True) and not books.read_only(False)
    # at personal itself the prefix is its own
    there = Books(Calls(personal))
    assert not there.is_personal("personal:dune") and there.level(False) == "personal"
    there.refuse_personal("personal:dune", "books.read")


def test_a_title_that_is_given_is_checked_and_kept_out_of_run_history(books, calls):
    assert books.new_title(" Dune ", "books.add") == "Dune" and "Dune" in calls.secrets
    error = refused(lambda: books.new_title("", "books.add"), "INVALID_PARAMS")
    assert "`name`" in error.message and "toft books add Dune" in error.hint
    refused(lambda: books.new_title("personal:Dune", "books.add"), "PERSONAL_READ_ONLY")


# -- what is out of step ---------------------------------------------------------------------------


def test_one_without_a_row_is_shown_and_not_changed(books):
    put(books, DUNE, "Dune", read=None)
    found = books.named(DUNE)
    assert found.row is None
    error = refused(lambda: found.to_change, "BOOK_UNFINISHED")
    assert (error.category, error.message, error.hint) == (
        ErrorCategory.CONFLICT,
        "that book has only its name: a change to it stopped halfway",
        "Put it right: toft books doctor --repair (toft books doctor says first what it does).",
    )


def test_one_that_artifacts_lost_is_refused_and_one_that_never_was_is_none(books, calls):
    put(books, DUNE, "Dune")
    calls.kept.clear()
    error = refused(lambda: books.by_id(DUNE), "BOOK_UNREGISTERED")
    assert (error.category, error.message, error.hint) == (
        ErrorCategory.CONFLICT,
        "that book is here, but toft's artifacts lost it, and its name with it",
        "Bring it back into the lists: toft books doctor --repair",
    )
    assert books.by_id(EMMA) is None


def test_an_id_of_another_type_is_refused(books):
    put(books, DUNE, "Dune", type_="film", read=None)
    error = refused(lambda: books.named(DUNE), "NOT_A_BOOK")
    assert (error.category, error.message, error.hint) == (
        ErrorCategory.INVALID_INPUT, "that id is a film's, not a book's",
        "Find the book: toft books find PART",
    )  # fmt: skip


def test_any_other_refusal_of_artifacts_is_the_answer(books, calls):
    calls.refuses["artifacts.get"] = HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "busy")
    refused(lambda: books.by_id(DUNE), "CATALOG_BUSY")


def test_one_that_goes_between_the_two_reads_is_not_found(books, calls, monkeypatch):
    put(books, DUNE, "Dune", read=None)

    def find(**params: Any) -> Any:
        found = Calls.find(calls, **params)
        calls.kept.clear()  # another process removes it, once its title was looked up
        return found

    monkeypatch.setattr(calls, "find", find)
    error = refused(lambda: books.named("Dune"), "BOOK_NOT_FOUND")
    assert error.hint == "List them: toft books list (--read for those too)."


def test_an_answer_about_another_artifact_is_none(books, calls):
    calls.kept[DUNE] = ("book", "Dune", "active")
    calls.get = lambda id: _answer(calls.about(DUNE))  # by the start of its name
    assert books.by_id(EMMA) is None


def test_one_is_left_halfway_once_making_it_would_be_over():
    made = "2026-12-14T12:00:00.000Z"
    assert not left_halfway(made, datetime(2026, 12, 14, 12, 0, MAKING_S - 1, tzinfo=UTC))
    assert left_halfway(made, datetime(2026, 12, 14, 12, 1, 1, tzinfo=UTC))


# -- a change in two catalogs that stopped ---------------------------------------------------------
# what is taken back of one is in the modules' own tests, which end a call at each of its steps


def test_a_change_that_stopped_has_what_it_made_and_leaves_what_may_be_another_s():
    noon = datetime(2026, 12, 14, 12, tzinfo=UTC)

    def at(seconds: int) -> str:
        return stamp(noon + timedelta(seconds=seconds))

    def made(name: str, seconds: int) -> dict[str, str]:
        return {"id": f"{name} at {seconds}", "name": name, "created_at": at(seconds)}

    row = BegunRow("R1", at(0), False, SimpleNamespace(making=["Dune"]))
    lost, its, young = made("Dune", -5), made("Dune", 1), made("Dune", 90)
    without = [lost, its, made("Emma", 1)]
    assert list(stopped([row], without, noon + timedelta(seconds=MAKING_S))) == []
    after = noon + timedelta(seconds=100)
    assert list(stopped([row], without, after)) == [Stopped(row, ("Dune at 1",))]
    assert list(stopped([row], [*without, young], after)) == [
        Stopped(row, ("Dune at 1",), all_=False)
    ]


@pytest.mark.parametrize(
    ("code", "over"),
    [
        ("BOOK_RENAMED", True), ("BOOK_EXISTS", True), ("LINKS_CHANGED", True),
        ("ARTIFACT_EXISTS", True), ("ARTIFACT_NOT_FOUND", True),
        ("BOOK_BUSY", False), ("CATALOG_BUSY", False), ("TASK_RENAMED", False),
    ],
)  # fmt: skip
def test_what_someone_else_changed_since_is_not_asked_for_again(code, over):
    assert is_over(Book.words, code) is over


# -- what artifacts keep of them -------------------------------------------------------------------


def test_a_title_that_is_looked_for_is_kept_out_of_run_history(books, calls):
    put(books, DUNE, "Dune")
    assert [one["id"] for one in books.find(False, name="dune", exact=True)] == [DUNE]
    assert books.find(True, name="Emma", exact=True) == []
    assert calls.secrets == ["dune", "Emma"]
    assert calls.made[-1][1]["name"] == "personal:Emma"


def test_what_artifacts_say_of_several_is_by_their_ids(books, calls):
    put(books, DUNE, "Dune")
    put(books, EMMA, "Emma", status="archived")
    put(books, ATLAS, "Atlas", status="superseded")
    asked = books.about([DUNE, EMMA])
    assert {id_: one["name"] for id_, one in asked.items()} == {DUNE: "Dune", EMMA: "Emma"}
    assert {"Dune", "Emma"} <= set(calls.secrets)
    assert books.put_away() == {EMMA, ATLAS}
    assert books.marks([DUNE]) == {DUNE: {"id": DUNE, "tags": ["new"]}}
    calls.made.clear()
    assert (books.about([]), books.marks([]), calls.made) == ({}, {}, [])


def test_a_new_one_is_made_under_its_title(books, calls):
    assert books.register("Dune", tags=["sf"]) == DUNE and "Dune" in calls.secrets
    assert calls.made == [("artifacts.register", {"type": "book", "name": "Dune", "tags": ["sf"]})]


def test_a_new_title_is_given_only_while_it_has_the_old_one(books, calls):
    assert books.rename(DUNE, "Dune II", "Dune", ["0", "1"]) == ["1", "2"]
    asked = {"id": DUNE, "name": "Dune II", "expected": "Dune", "takes_back": ["0", "1"]}
    assert calls.made == [("artifacts.rename", asked)] and {"Dune", "Dune II"} <= {*calls.secrets}
    calls.refuses["artifacts.rename"] = HandlerError(
        ErrorCategory.CONFLICT, "ARTIFACT_RENAMED", "no"
    )
    error = refused(lambda: books.rename(DUNE, "Dune II", "Dune"), "BOOK_RENAMED")
    assert (error.category, error.message, error.hint) == (
        ErrorCategory.CONFLICT,
        "someone else gave the book another name meanwhile, so it keeps that one",
        f"See the name it has: toft books show {DUNE}",
    )


@pytest.mark.parametrize("operation", ["register", "rename"])
def test_a_title_that_artifacts_refuse_is_told_of_the_param_that_gave_it(books, calls, operation):
    make = {"register": lambda: books.register("Dune"),
            "rename": lambda: books.rename(DUNE, "Dune", "Emma")}[operation]  # fmt: skip
    calls.refuses[f"artifacts.{operation}"] = HandlerError(
        ErrorCategory.INVALID_INPUT, "SECRET_IN_TEXT", "`name` holds a secret"
    )
    error = refused(make, "SECRET_IN_TEXT")
    assert (error.message, error.param) == ("the title holds a secret", "name")
    calls.refuses[f"artifacts.{operation}"] = HandlerError(
        ErrorCategory.CONFLICT, "ARTIFACT_EXISTS", "taken"
    )
    assert refused(make, "ARTIFACT_EXISTS").param is None


def test_one_with_no_row_of_its_own_has_its_title_and_its_ids():
    held = Held({"id": f"personal:{DUNE}", "name": "Dune"}, True)
    assert (held.ref, held.id, held.title) == (f"personal:{DUNE}", DUNE, "Dune")
