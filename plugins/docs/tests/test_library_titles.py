"""A title belongs to one library file of a level, wherever that file is, until it is in the trash;
and whatever happens to the files, a document goes on showing the one it showed. It shows another
only when its own text changes, or when the owner was told of it before."""

from __future__ import annotations

import random
from datetime import timedelta
from typing import Any

import pytest

from toft.contracts import Status
from toft.core.mentions import escaped
from toft.session import Session
from toft_docs import clock

from .conftest import new, ok, refused, show
from .library import PDF, add, files, put

SHOWN = "LIBRARY_FILE_TITLE_SHOWN"


def details(s: Session, id_: str) -> dict[str, Any]:
    return ok(s.dispatch("docs.library_show", file=id_))


def shows(s: Session, doc: str) -> list[str | None]:
    """The library file that each line of a document shows, one that has a `![[link]]` alone."""
    lines = show(s, doc)["text"].splitlines()
    said = ok(s.read("docs.library_shown", doc=doc, links=lines))["shown"]
    return [one["id"] if (one := said[line]) and one["is"] == "library_file" else None
            for line in lines]  # fmt: skip


def put_away(s: Session, id_: str, how: str) -> None:
    """Have a library file be in none of the lists, by one of the ways there are."""
    if how == "trashed":
        ok(s.dispatch("docs.library_delete", file=id_))
    elif how == "archived":
        ok(s.dispatch("artifacts.set_status", id=id_, status="archived"))
    else:
        newer = put(s, f"newer {id_}.pdf", PDF + id_.encode())["id"]
        ok(s.dispatch("artifacts.link", source=newer, type="supersedes", target=id_))


# -- a title that is taken -------------------------------------------------------------------


@pytest.mark.parametrize("how", ["active", "archived", "superseded"])
def test_a_title_stays_its_files_until_that_is_in_the_trash(s, how):
    first = put(s, "report.pdf", PDF)["id"]
    doc = new(s, "Plan", text="![[report.pdf]]")
    if how != "active":
        put_away(s, first, how)
    second = put(s, "report.pdf", PDF * 2)
    assert second["title"] == "report (2).pdf" and shows(s, doc) == [first]
    typed = {"value": PDF * 3, "name": "a.pdf", "title": "REPORT.pdf"}
    e = refused(s.dispatch("docs.library_put", **typed), "LIBRARY_FILE_EXISTS")
    assert first in e.hint and (how == "active" or how in e.message)
    for dry_run in (True, False):
        asked = {"file": second["id"], "to": "report.pdf", "dry_run": dry_run}
        e = refused(s.dispatch("docs.library_rename", **asked), "LIBRARY_FILE_EXISTS")
        assert first in e.hint
    ok(s.dispatch("docs.library_delete", file=second["id"]))
    asked = {"file": second["id"], "as_": "report.pdf"}
    e = refused(s.dispatch("docs.library_restore", **asked), "LIBRARY_FILE_EXISTS")
    assert first in e.hint and shows(s, doc) == [first]
    assert details(s, first)["embed"] == "![[report.pdf]]"
    ok(s.dispatch("artifacts.set_status", id=first, status="active"))  # nothing is in its way


def test_a_file_that_is_out_of_the_lists_gets_no_title_that_another_has(s):
    first, second = put(s, "a.pdf", PDF)["id"], put(s, "b.pdf", PDF * 2)["id"]
    put_away(s, first, "archived")
    refused(s.dispatch("docs.library_rename", file=first, to="b.pdf"), "LIBRARY_FILE_EXISTS")
    put_away(s, second, "archived")
    refused(s.dispatch("docs.library_rename", file=first, to="b.pdf"), "LIBRARY_FILE_EXISTS")


# -- the title of one in the trash -----------------------------------------------------------


@pytest.fixture
def trashed(s) -> tuple[str, str]:
    """`report.pdf` in the trash, and the document that shows it."""
    first = put(s, "report.pdf", PDF)["id"]
    doc = new(s, "Plan", text="![[report.pdf]]")
    put_away(s, first, "trashed")
    return first, doc


def test_a_file_that_no_document_names_leaves_its_title_free_in_the_trash(s, trashed):
    first, doc = trashed
    ok(s.dispatch("docs.save", doc=doc, text="nothing\n"))
    assert put(s, "report.pdf", PDF * 2)["title"] == "report.pdf"
    e = refused(s.dispatch("docs.library_restore", file=first), "LIBRARY_FILE_EXISTS")
    assert f"library-restore {first} --as" in e.hint


@pytest.mark.parametrize("by", ["add", "put"])
def test_a_title_of_its_own_is_never_one_that_documents_show_another_by(s, trashed, tmp_path, by):
    first, doc = trashed
    if by == "put":
        made = put(s, "report.pdf", PDF * 2)
    else:
        path = tmp_path / "report.pdf"
        path.write_bytes(PDF * 2)
        made = add(s, path)
    assert made["title"] == "report (2).pdf" and shows(s, doc) == [first]


def test_a_title_that_documents_show_another_by_is_taken_only_when_that_is_meant(s, trashed):
    first, doc = trashed
    typed = {"value": PDF * 2, "name": "new.pdf", "title": "Report.pdf"}
    e = refused(s.dispatch("docs.library_put", **typed), SHOWN)
    assert "1 document" in e.message and "trash" in e.message and "Report" not in e.message
    for way in ("--take-over", "--title", f"toft docs library-restore {first}"):
        assert way in e.hint
    assert len(files()) == 1 and shows(s, doc) == [first]
    second = ok(s.dispatch("docs.library_put", **typed, take_over=True))
    assert shows(s, doc) == [second["id"]] and second["embed"] == "![[Report.pdf]]"
    put_away(s, second["id"], "trashed")  # and it stays that one
    assert shows(s, doc) == [second["id"]] and details(s, first)["embed"] is None


def test_a_name_is_the_title_when_that_is_meant(s, trashed, tmp_path):
    _, doc = trashed
    path = tmp_path / "report.pdf"
    path.write_bytes(PDF * 2)
    said = add(s, path, take_over=True, dry_run=True)
    assert said["title"] == "report.pdf"
    made = add(s, path, take_over=True)
    assert made["title"] == "report.pdf" and shows(s, doc) == [made["id"]]


def test_a_dry_run_refuses_what_would_turn_documents_to_another_file(s, trashed, tmp_path):
    path = tmp_path / "new.pdf"
    path.write_bytes(PDF * 2)
    for dry_run in (True, False):
        asked = {"file": str(path), "title": "report.pdf", "dry_run": dry_run}
        refused(s.dispatch("docs.library_add", **asked), SHOWN)


def test_a_rename_takes_a_title_that_documents_show_another_by_only_when_that_is_meant(s, trashed):
    first, doc = trashed
    second = put(s, "other.pdf", PDF * 2)["id"]
    asked = {"file": second, "to": "Report.pdf"}
    said = []
    for dry_run in (True, False):
        e = refused(s.dispatch("docs.library_rename", **asked, dry_run=dry_run), SHOWN)
        said.append((e.message, e.hint))
    assert said[0] == said[1] and "1 document shows" in e.message and "Report" not in e.message
    for way in ("--take-over", "pick another title", f"toft docs library-restore {first}"):
        assert way in e.hint
    assert details(s, second)["title"] == "other.pdf" and shows(s, doc) == [first]
    for dry_run in (True, False):
        assert shows(s, doc) == [first]
        done = s.dispatch("docs.library_rename", **asked, take_over=True, dry_run=dry_run)
        assert done.ok and [w.code for w in done.warnings] == ["TITLE_LINKED_ALREADY"]
    assert details(s, second)["title"] == "Report.pdf" and shows(s, doc) == [second]


def test_a_document_in_the_trash_counts_too(s, trashed):
    _, doc = trashed
    ok(s.dispatch("docs.delete", doc=doc))
    typed = {"value": PDF * 2, "name": "report.pdf", "title": "report.pdf"}
    e = refused(s.dispatch("docs.library_put", **typed), SHOWN)
    assert "1 document" in e.message and "in the trash" in e.message


def test_the_title_a_file_had_is_not_free_while_documents_name_it_so(s, monkeypatch):
    """A text that a rename did not change goes on showing the file by its old title."""
    first = put(s, "report.pdf", PDF)["id"]
    doc = new(s, "Plan", text="![[report.pdf]]")
    ok(s.dispatch("docs.delete", doc=doc))  # the texts in the trash are left as they are
    ok(s.dispatch("docs.library_rename", file=first, to="old.pdf"))
    ok(s.dispatch("docs.restore", doc=doc))
    assert shows(s, doc) == [first]
    assert put(s, "report.pdf", PDF * 2)["title"] == "report (2).pdf"
    typed = {"value": PDF * 3, "name": "a.pdf", "title": "report.pdf"}
    e = refused(s.dispatch("docs.library_put", **typed), SHOWN)
    assert first in e.hint and "library-restore" not in e.hint


@pytest.mark.parametrize("level", ["t", "personal"])
def test_a_file_gets_a_title_back_that_documents_still_show_it_by(s, personal, level):
    its, place = (personal, "personal:") if level == "personal" else (s, "")
    first = put(its, "report.pdf", PDF)["id"]
    doc = new(s, "Plan", text=f"![[{place}report.pdf]]")
    ok(s.dispatch("docs.delete", doc=doc))  # its text is left as it is
    ok(its.dispatch("docs.library_rename", file=first, to="old.pdf"))
    ok(s.dispatch("docs.restore", doc=doc))
    assert shows(s, doc) == [place + first]
    done = its.dispatch("docs.library_rename", file=first, to="report.pdf")
    assert ok(done)["title"] == "report.pdf" and shows(s, doc) == [place + first]


def test_a_longer_title_does_not_take_the_links_of_a_shorter_one(s):
    first = put(s, "a.pdf", PDF)["id"]
    doc = new(s, "Plan", text="![[a.pdf#b.pdf]]")
    assert shows(s, doc) == [first]
    assert put(s, "a.pdf#b.pdf", PDF * 2)["title"] == "a.pdf#b (2).pdf"
    assert shows(s, doc) == [first]


def test_one_that_comes_back_takes_its_title_from_another_only_when_that_is_meant(s, trashed):
    first, doc = trashed
    second = put(s, "report.pdf", PDF * 2, title="report.pdf", take_over=True)["id"]
    put_away(s, second, "trashed")
    e = refused(s.dispatch("docs.library_restore", file=first), SHOWN)
    assert "--take-over" in e.hint and "--as" in e.hint and second in e.hint
    assert details(s, first)["status"] == "trashed" and shows(s, doc) == [second]
    ok(s.dispatch("docs.library_restore", file=first, take_over=True))
    assert shows(s, doc) == [first] and details(s, first)["embed"] == "![[report.pdf]]"


def test_the_one_that_documents_show_comes_back_without_a_question(s, trashed):
    first, doc = trashed
    ok(s.dispatch("docs.library_restore", file=first))
    assert shows(s, doc) == [first]


@pytest.mark.parametrize("how", ["archived", "superseded"])
def test_one_that_was_put_away_before_it_was_deleted_takes_its_title_back(s, how):
    first = put(s, "report.pdf", PDF)["id"]
    put_away(s, first, how)
    put_away(s, first, "trashed")
    second = put(s, "report.pdf", PDF * 2)["id"]
    doc = new(s, "Plan", text="![[report.pdf]]")
    assert shows(s, doc) == [second]  # though the other one was made first
    put_away(s, second, "trashed")
    assert shows(s, doc) == [second]
    ok(s.dispatch("docs.library_restore", file=first, take_over=True))
    assert shows(s, doc) == [first] and details(s, first)["status"] == how


def test_personal_says_that_it_can_not_see_what_tenants_show(s, personal):
    first = put(personal, "report.pdf", PDF)["id"]
    doc = new(s, "Plan", text="![[personal:report.pdf]]")
    assert shows(s, doc) == [f"personal:{first}"]
    put_away(personal, first, "trashed")
    assert put(personal, "report.pdf", PDF * 2)["title"] == "report (2).pdf"
    typed = {"value": PDF * 3, "name": "a.pdf", "title": "report.pdf"}
    e = refused(personal.dispatch("docs.library_put", **typed), SHOWN)
    assert "tenants" in e.message
    second = put(personal, "other.pdf", PDF * 4)["id"]
    asked = {"file": second, "to": "report.pdf"}
    for dry_run in (True, False):
        e = refused(personal.dispatch("docs.library_rename", **asked, dry_run=dry_run), SHOWN)
        assert "tenants" in e.message and "--take-over" in e.hint
    assert shows(s, doc) == [f"personal:{first}"]
    ok(personal.dispatch("docs.library_rename", **asked, take_over=True))
    assert shows(s, doc) == [f"personal:{second}"]


# -- a model ---------------------------------------------------------------------------------

NAMES = ("plan.pdf", "C#.pdf", "a|b.pdf", "Talk #2.pdf")
TEXT = "".join(f"![[{escaped(name)}]]\n" for name in NAMES)


class Walk:
    """Whatever comes to a level's library, one thing after another, and what each document shows
    before and after it."""

    def __init__(self, s: Session, seed: int) -> None:
        self.s, self.chance, self.made = s, random.Random(seed), 0
        self.files: list[str] = []
        self.docs = [new(s, f"Doc {n}", text=TEXT) for n in range(2)]
        self.shown: dict[str, list[str | None]] = {}
        self.did: list[str] = []

    def some(self) -> str:
        return self.chance.choice(self.files)

    def step(self) -> None:
        ways = [self.puts] * 4 + [self.trashes, self.restores] * 3 + [
            self.renames, self.supersedes, self.archives, self.lists, self.cleans, self.repairs,
            self.writes, self.document,
        ]  # fmt: skip
        way = self.chance.choice(ways if self.files else [self.puts])
        told, before = way(), self.shown
        self.shown = {doc: shows(self.s, doc) for doc in self.docs}
        for doc, was in before.items():  # it may be gone, and a text may have more by now
            for one, other in zip(was, self.shown.get(doc, ()), strict=False):
                if one is None or one == other or told:
                    continue
                assert other is None and self.is_gone(one), (one, other, self.did)

    def is_gone(self, id_: str) -> bool:
        return not self.s.dispatch("artifacts.get", id=id_).ok

    def does(self, operation: str, **params: Any) -> Any:
        self.did.append(f"{operation} { {k: v for k, v in params.items() if k != 'value'} }")
        done = self.s.dispatch(operation, **params)
        assert all(e.category != "INTERNAL" for e in done.errors), (done.errors, self.did)
        return done if done.status is not Status.FAILED else None

    def puts(self) -> bool:
        self.made += 1
        params: dict[str, Any] = {"value": b"%d" % self.made, "name": self.chance.choice(NAMES)}
        if self.chance.random() < 0.4:
            params["title"] = self.chance.choice(NAMES)
        told = params["take_over"] = self.chance.random() < 0.3
        if (done := self.does("docs.library_put", **params)) is not None:
            self.files.append(done.report["id"])
        return told

    def trashes(self) -> bool:
        self.does("docs.library_delete", file=self.some())
        return False

    def restores(self) -> bool:
        told, title = self.chance.random() < 0.3, {}
        if self.chance.random() < 0.3:
            title = {"as_": self.chance.choice(NAMES)}
        self.does("docs.library_restore", file=self.some(), take_over=told, **title)
        return told

    def renames(self) -> bool:
        told, to = self.chance.random() < 0.3, self.chance.choice(NAMES)
        self.does("docs.library_rename", file=self.some(), to=to, take_over=told)
        return told

    def supersedes(self) -> bool:
        self.does("artifacts.link", source=self.some(), type="supersedes", target=self.some())
        return False

    def archives(self) -> bool:
        self.does("artifacts.set_status", id=self.some(), status="archived")
        return False

    def lists(self) -> bool:
        one = self.some()
        if details(self.s, one)["status"] != "trashed":
            done = self.does("artifacts.set_status", id=one, status="active")
            assert done is not None, self.did  # its title is its own all the time
        return False

    def cleans(self) -> bool:
        now = clock.now()
        with pytest.MonkeyPatch.context() as m:
            m.setattr(clock, "now", lambda: now + timedelta(days=31))
            self.does("docs.gc")
        self.docs = [one for one in self.docs if not self.is_gone(one)]
        self.files = [one for one in self.files if not self.is_gone(one)]
        return False

    def repairs(self) -> bool:
        assert ok(self.s.dispatch("docs.doctor"))["findings"] == [], self.did
        return False

    def writes(self) -> bool:
        """A line more, with what a document says to show a file."""
        if len(self.docs) < 2:
            self.docs.append(new(self.s, f"Doc {self.made}.{len(self.docs)}", text=TEXT))
        doc, embed = self.chance.choice(self.docs), details(self.s, self.some())["embed"]
        if embed is not None and show(self.s, doc)["status"] != "trashed":
            self.does("docs.save", doc=doc, text=f"{show(self.s, doc)['text']}{embed}\n")
        return False

    def document(self) -> bool:
        if not self.docs:
            return False
        doc = self.chance.choice(self.docs)
        away = show(self.s, doc)["status"] == "trashed"
        self.does("docs.restore" if away else "docs.delete", doc=doc)
        return False


@pytest.mark.parametrize("seed", range(2))
def test_a_document_shows_another_file_only_by_its_text_or_when_it_was_told(s, seed):
    walk = Walk(s, seed)
    for _ in range(50):
        walk.step()
    titles = [one["title"].casefold() for one in
              ok(s.dispatch("docs.library_list", status="all"))["files"]
              if one["status"] != "trashed"]  # fmt: skip
    assert len(titles) == len(set(titles)), walk.did
