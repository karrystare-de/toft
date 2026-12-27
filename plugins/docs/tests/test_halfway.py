"""A call that dies between any two of its steps, as in a power cut: the document has its old text
or its new one, whole, with every version it had; `docs.doctor --repair` makes the two catalogs
agree again; and the same call made again does what it was asked to."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from toft.dispatch.handler import HandlerContext
from toft_docs.catalog import DocsCatalog
from toft_docs.kinds import KINDS

from .conftest import catalog_file, new, ok, rows, show

OLD, TYPED, NEW = "old text\n", "typed text\n", "new text\n"


class Died(BaseException):
    """The process is gone: no handler's `except` sees it."""


@pytest.fixture
def dies_at(monkeypatch) -> Callable[[int | None], None]:
    """`dies_at(n)`: the next call dies at its n-th step, a statement that changes the docs
    catalog or an operation of another module, before the step (n even) or after it."""
    left: list[int | None] = [None]

    def step() -> None:
        if left[0] is not None:
            left[0] -= 1
            if left[0] < 0:
                left[0] = None
                raise Died

    def stepped(real: Callable[..., Any]) -> Callable[..., Any]:
        def run(*args: Any, **kwargs: Any) -> Any:
            step()
            done = real(*args, **kwargs)
            step()
            return done

        return run

    monkeypatch.setattr(DocsCatalog, "execute", stepped(DocsCatalog.execute))
    monkeypatch.setattr(HandlerContext, "dispatch", stepped(HandlerContext.dispatch))

    def set_(n: int | None) -> None:
        left[0] = n

    return set_


def prepared(s, title: str, state: str) -> str:
    id_ = new(s, title, OLD, kind="decision")
    ok(s.dispatch("docs.draft", id=id_, text=TYPED, base=1))
    if state == "trashed":
        ok(s.dispatch("docs.delete", doc=id_))
    elif state == "archived":
        ok(s.dispatch("docs.archive", doc=id_))
    return id_


CASES: dict[str, tuple[str, str, dict[str, Any], Callable[[dict[str, Any]], bool]]] = {
    "save": ("docs.save", "active", {"text": NEW}, lambda d: d["text"] == NEW and not d["draft"]),
    "cut": ("docs.save", "active", {"name": "kept"}, lambda d: d["latest"] == 2),
    "delete": ("docs.delete", "active", {}, lambda d: d["status"] == "trashed"),
    "restore": ("docs.restore", "trashed", {}, lambda d: d["status"] == "active"),
    "restore as": ("docs.restore", "trashed", {"as_": "New {n}"},
                   lambda d: d["title"].startswith("New") and d["status"] == "active"),
    "archive": ("docs.archive", "active", {}, lambda d: d["status"] == "archived"),
    "unarchive": ("docs.unarchive", "archived", {}, lambda d: d["status"] == "active"),
    "rename": ("docs.rename", "active", {"to": "New {n}"}, lambda d: d["title"].startswith("New")),
    "kind": ("docs.set_kind", "active", {"kind": "idea"}, lambda d: d["kind"] == "idea"),
    "fields": ("docs.set_fields", "active", {"fields": {"status": "accepted"}},
               lambda d: d["fields"] == {"status": "accepted"}),
}  # fmt: skip


@pytest.mark.parametrize("case", CASES)
def test_a_call_that_dies_at_any_step_leaves_the_document_whole(s, dies_at, case):
    operation, state, params, done = CASES[case]
    for n in range(100):
        id_ = prepared(s, f"Doc {n}", state)
        given = {k: v.format(n=n) if isinstance(v, str) else v for k, v in params.items()}
        dies_at(n)
        try:
            ok(s.dispatch(operation, doc=id_, **given))
        except Died:
            pass
        else:
            dies_at(None)
            assert n > 2 and done(show(s, id_))  # each step before was tried
            return
        shown = show(s, id_)
        assert shown["text"] in (TYPED, NEW), n
        texts = [t for (t,) in rows("SELECT text FROM versions WHERE document_id = ? "
                                    "ORDER BY version", id_)]  # fmt: skip
        assert texts in ([OLD], [OLD, TYPED], [OLD, TYPED, NEW]), n
        repaired = s.dispatch("docs.doctor", repair=True)
        assert repaired.ok and ok(s.dispatch("docs.doctor"))["found"] == 0, n
        again = s.dispatch(operation, doc=id_, **given)
        assert again.ok or done(show(s, id_)), (n, again.errors)  # it was done but for a word
        assert done(show(s, id_)), n
    raise AssertionError("the call never ends")


def test_a_new_kind_for_an_untouched_template_that_dies_at_any_step_is_finished_by_the_next(
    s, dies_at
):
    """The template goes with the kind. One that stopped between the two has the new template
    under its old kind, which the doctor can't tell from a text of the owner's: the same call
    made again finishes it."""
    finished = False
    for n in range(100):
        id_ = new(s, f"Doc {n}", None, kind="decision")
        dies_at(n)
        try:
            ok(s.dispatch("docs.set_kind", doc=id_, kind="idea"))
            finished = True
        except Died:
            assert show(s, id_)["text"] in (KINDS["decision"].template, KINDS["idea"].template)
            assert ok(s.dispatch("docs.doctor"))["found"] == 0
            ok(s.dispatch("docs.set_kind", doc=id_, kind="idea"))
        dies_at(None)
        shown = show(s, id_)
        assert (shown["kind"], shown["text"]) == ("idea", KINDS["idea"].template), n
        assert ok(s.dispatch("artifacts.get", id=id_))["stage"] == "captured", n
        if finished:
            assert n > 6  # each step before was tried
            return
    raise AssertionError("the call never ends")


@pytest.mark.parametrize("operation", ["docs.new", "docs.add"])
def test_making_a_document_that_dies_at_any_step_is_finished_by_the_next(
    s, dies_at, tmp_path, operation
):
    for n in range(100):
        file = tmp_path / f"Doc {n}.md"
        file.write_text(NEW, encoding="utf-8", newline="\n")
        params: dict[str, Any] = {"title": f"Doc {n}", "kind": "idea"}
        params |= {"file": str(file), "mode": "move"} if operation == "docs.add" else {"text": NEW}
        dies_at(n)
        try:
            ok(s.dispatch(operation, **params))
        except Died:
            pass
        else:
            dies_at(None)
            assert n > 2 and show(s, f"Doc {n}")["text"] == NEW
            assert file.exists() is (operation == "docs.new")
            return
        again = s.dispatch(operation, **params)
        assert again.ok or again.errors[0].code == "DOCUMENT_EXISTS", (n, again.errors)
        shown = show(s, f"Doc {n}")
        assert (shown["text"], shown["kind"]) == (NEW, "idea")
        assert shown["fields"] == {"stage": "captured"}
        if operation == "docs.add" and not again.ok:
            assert file.exists()  # the text is kept, and so is the file
        assert ok(s.dispatch("docs.doctor"))["found"] == 0


def half_made(s, monkeypatch, title: str) -> str:
    """The id of a document that a kill left without a text."""
    with monkeypatch.context() as patch:
        patch.setattr("toft_docs.making.add_text", lambda *_: (_ for _ in ()).throw(Died))
        with pytest.raises(Died):
            s.dispatch("docs.new", title=title)
    return ok(s.dispatch("artifacts.find", name=title, exact=True))["artifacts"][0]["id"]


@pytest.mark.parametrize("there", [False, True], ids=["new", "over one made halfway"])
def test_a_new_document_that_has_its_text_has_all_it_was_made_with(s, dies_at, monkeypatch, there):
    """Wherever the call dies: its kind, stage, tags and description, the initiative it is made for
    and the document it comes from. The next call leaves one that has a text as it is."""
    ok(s.dispatch("work.initiative_create", name="Billing", goal="Off the old one"))
    new(s, "Why", OLD)
    asked = {"kind": "idea", "text": NEW, "tags": ["ops"], "description": "Nightly",
             "initiative": "Billing", "derived_from": "Why"}  # fmt: skip
    for n in range(300):
        if there:
            half_made(s, monkeypatch, f"Doc {n}")
        dies_at(n)
        try:
            ok(s.dispatch("docs.new", title=f"Doc {n}", **asked))
            break
        except Died:
            if rows("SELECT count(*) FROM documents") == [(n + 1,)]:  # no text yet, but in `Why`
                ok(s.dispatch("docs.new", title=f"Doc {n}", **asked))
    dies_at(None)
    assert n > 20 and ok(s.dispatch("docs.doctor"))["found"] == 0
    assert rows("SELECT count(*) FROM versions WHERE text = ?", NEW) == [(n + 1,)]
    found = ok(s.dispatch("artifacts.find", name="Doc", wide=True, limit=500))["artifacts"]
    has = [(one["kind"], one["stage"], one["tags"], one["description"]) for one in found]
    assert has == [("idea", "captured", "ops", "Nightly")] * (n + 1), n
    links = ok(s.dispatch("artifacts.linked", ids=[one["id"] for one in found]))["links"]
    named = sorted((one["type"], one["name"]) for one in links)
    assert named == [("derived_from", "Why")] * (n + 1) + [("part_of", "Billing")] * (n + 1)


def test_making_a_design_that_dies_at_any_step_is_finished_with_its_template_and_lines(s, dies_at):
    """The checklist comes with the text, or not at all."""
    line = "- [x] Ask Ana\n"
    for n in range(200):
        params = {"title": f"Doc {n}", "template": "api", "checklist": line}
        dies_at(n)
        try:
            ok(s.dispatch("docs.new", **params))
            finished = True
        except Died:
            finished = False
        dies_at(None)
        if not finished:
            again = s.dispatch("docs.new", **params)
            assert again.ok or again.errors[0].code == "DOCUMENT_EXISTS", (n, again.errors)
        made = ok(s.dispatch("docs.design_show", doc=f"Doc {n}"))
        own = [one["text"] for one in made["checklist"] if one["own"]]
        assert (made["template"], made["ticked"], own) == ("api", 1, ["Ask Ana"]), n
        assert ok(s.dispatch("docs.doctor"))["found"] == 0, n
        if finished:
            assert n > 10  # each line of the checklist is a step
            return
    raise AssertionError("the call never ends")


@pytest.mark.parametrize("state", ["active", "trashed"])
def test_a_repair_that_gives_a_document_a_new_id_and_dies_at_any_step_is_ended_by_the_next(
    s, dies_at, monkeypatch, state
):
    """The links to it follow, wherever it stopped: under neither id would anybody find them."""

    def later() -> datetime:
        return datetime.now(UTC) + timedelta(hours=1)  # what a kill left did not just begin

    source = new(s, "Source")
    for n in range(100):
        id_ = prepared(s, f"Doc {n}", state)
        ok(s.dispatch("artifacts.link", source=source, type="supports", target=id_))
        with closing(sqlite3.connect(catalog_file(module="artifacts"))) as con, con:
            con.execute("DELETE FROM artifacts WHERE id = ?", (id_,))
        dies_at(n)
        try:
            s.dispatch("docs.doctor", repair=True)
            break
        except Died:
            with monkeypatch.context() as patch:
                patch.setattr("toft_docs.clock.now", later)
                repaired = s.dispatch("docs.doctor", repair=True).report["repaired"]
            assert {one["outcome"] for one in repaired} <= {"fixed"}, n
    dies_at(None)
    assert n > 10 and ok(s.dispatch("docs.doctor"))["found"] == 0
    links = ok(s.dispatch("artifacts.related", id=source, direction="out"))["links"]
    assert sorted(one["name"][:19] for one in links) == ["Recovered document "] * (n + 1)
    status = "archived" if state == "trashed" else "active"
    assert {one["status"] for one in links} == {status}
    texts = [show(s, one["id"])["text"] for one in links]
    assert texts == [TYPED] * (n + 1)


def test_a_gc_that_dies_at_any_step_is_finished_by_the_next(s, dies_at, monkeypatch):
    for n in range(100):
        ids = [prepared(s, f"Doc {n} {i}", "trashed") for i in range(2)]
        with DocsCatalog.for_tenant(s.context) as catalog:
            for id_ in ids:
                catalog.set_trashed(id_, "2020-01-01T00:00:00.000+00:00")
        dies_at(n)
        try:
            s.dispatch("docs.gc")
        except Died:
            assert ok(s.dispatch("docs.doctor"))["found"] == 0
            assert ok(s.dispatch("docs.gc"))["deleted"] >= 0
        else:
            dies_at(None)
            assert n > 2
            return
        assert rows("SELECT count(*) FROM documents") == [(0,)]
