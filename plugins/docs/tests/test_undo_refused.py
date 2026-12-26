"""`docs.undo_refused`: what a restore would be refused for, and a kind that was changed again. It
is what `docs.restore` and `docs.library_restore` answer, and it changes nothing."""

from __future__ import annotations

from datetime import timedelta
from itertools import count

import pytest

from toft_docs import clock

from .conftest import new, ok, refused, rows
from .library import put


def said(s, **asked):
    found = ok(s.dispatch("docs.undo_refused", **asked))["refused"]
    return {one["id"]: (one["code"], one["why"]) for one in found}


def _taken(s, monkeypatch, make):
    make(s)


def _back(s, monkeypatch, make):
    of = {"document": ("docs.restore", "doc"), "file": ("docs.library_restore", "file")}
    operation, name = of[make.__name__]
    ok(s.dispatch(operation, **{name: make.id}))


def _late(s, monkeypatch, make):
    now = clock.now()
    monkeypatch.setattr(clock, "now", lambda: now + timedelta(days=31))


@pytest.mark.parametrize("since", [None, _taken, _back, _late])
@pytest.mark.parametrize("of", ["document", "file"])
def test_it_says_what_the_restore_says(s, monkeypatch, of, since):
    texts = count()

    def document(s):
        return new(s, "Plan")

    def file(s):
        return put(s, "plan.txt", f"text {next(texts)}".encode())["id"]

    make, delete, restore, name, asked = {
        "document": (document, "docs.delete", "docs.restore", "doc", "restore"),
        "file": (file, "docs.library_delete", "docs.library_restore", "file", "restore_files"),
    }[of]
    make.id = id_ = make(s)
    ok(s.dispatch(delete, **{name: id_}))
    if since is not None:
        since(s, monkeypatch, make)
    before = rows("SELECT id, trashed_at FROM documents")
    found = said(s, **{asked: [id_]})
    assert rows("SELECT id, trashed_at FROM documents") == before
    result = s.dispatch(restore, **{name: id_})
    assert list(found.values()) == [(e.code, e.message) for e in result.errors]
    assert bool(found) == (since is not None)


def test_a_document_that_was_archived_when_it_was_deleted_may_share_its_title(s):
    old = new(s, "Plan")
    ok(s.dispatch("docs.archive", doc=old))
    ok(s.dispatch("docs.delete", doc=old))
    new(s, "Plan")
    assert said(s, restore=[old]) == {}
    ok(s.dispatch("docs.restore", doc=old))


def test_a_kind_is_as_it_was_given_or_not(s):
    a, b, c = new(s, "A", kind="idea"), new(s, "B", kind="idea"), new(s, "C", kind="idea")
    ok(s.dispatch("docs.set_kind", doc=b, kind="problem"))
    ok(s.dispatch("docs.delete", doc=c))
    found = said(s, kinds=dict.fromkeys((a, b, c), "idea"))
    assert {id_: code for id_, (code, _) in found.items()} == {
        b: "KIND_CHANGED", c: "DOCUMENT_TRASHED",
    }  # fmt: skip
    refused(s.dispatch("docs.set_kind", doc=c, kind="note"), "DOCUMENT_TRASHED")


def test_a_title_is_given_back_unless_it_has_another_or_another_has_it(s):
    id_ = new(s, "Plan")
    back = {id_: {"now": "Plan", "was": "Old plan"}}
    assert said(s, titles=back) == {}
    assert said(s, titles={id_: {"now": "Other", "was": "Old plan"}})[id_][0] == "TITLE_CHANGED"
    new(s, "Old plan")
    ((code, _),) = said(s, titles=back).values()
    refused(s.dispatch("docs.rename", doc=id_, to="Old plan"), code)
