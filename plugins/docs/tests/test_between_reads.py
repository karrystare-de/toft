"""An operation reads a document's row, its draft and its versions. Someone else's save between
any two of those reads never makes it take an old text for the one the document holds: that text
would be shown, or written over the newer one, with an `edit` that says it is the last."""

from __future__ import annotations

import itertools
import sys
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import get_ident

import pytest

from toft.core.catalog import held_catalog
from toft_docs.catalog import DocsCatalog

from .conftest import new, ok, refused, show

TYPED = "typed, and in the draft only\n"


@pytest.fixture
def after_each_read(s, monkeypatch) -> Callable[..., Iterator[str]]:
    """`after_each_read(text)`: for each read of the docs catalog that the next call makes, one
    document whose draft someone else saves right after that read; until a call made fewer."""
    real, mine = DocsCatalog.one, get_ident()
    at: dict[str, int] = {}

    def one(self, *args, **kwargs):
        row = real(self, *args, **kwargs)
        if at and get_ident() == mine and held_catalog() is None:  # nobody writes between those
            at["left"] -= 1
            if at["left"] == 0:
                with ThreadPoolExecutor(1) as other:  # a call of its own
                    ok(other.submit(s.dispatch, "docs.save", doc=at["id"]).result())
        return row

    def documents(text: str | None) -> Iterator[str]:
        monkeypatch.setattr(DocsCatalog, "one", one)
        for step in itertools.count(1):
            at.clear()
            id_ = new(s, f"Doc {step}", text=text)
            held = show(s, id_)["text"]
            ok(s.dispatch("docs.draft", id=id_, text=held + TYPED, base=1))
            at.update(left=step, id=id_)
            yield id_
            made = step - at["left"]
            at.clear()
            if made < step:
                assert step > 2, "the call read nothing"
                return

    return documents


def test_show_gives_the_text_that_goes_with_its_edit(s, after_each_read):
    for id_ in after_each_read(""):
        shown = show(s, id_)
        assert (shown["text"], shown["edit"]) == (TYPED, 2)


def test_another_kind_replaces_no_text_that_was_typed(s, after_each_read):
    for id_ in after_each_read(None):
        ok(s.dispatch("docs.set_kind", doc=id_, kind="decision"))
        assert show(s, id_)["text"].endswith(TYPED)


def test_the_editor_opens_the_text_the_document_holds(s, after_each_read, monkeypatch, tmp_path):
    program = tmp_path / "ed.py"
    program.write_text("import sys\nopen(sys.argv[-1], 'ab').write(b'and more')\n", "utf-8")
    monkeypatch.setenv("VISUAL", f'"{sys.executable}" "{program}"')
    monkeypatch.setattr("toft_docs.editing.at_terminal", lambda: True)
    for id_ in after_each_read(""):
        ok(s.dispatch("docs.edit", doc=id_))
        assert show(s, id_)["text"] == f"{TYPED}and more"


@pytest.mark.parametrize("operation", ["docs.design_tick", "docs.design_baseline"])
def test_a_design_put_in_the_trash_meanwhile_is_not_changed(s, monkeypatch, operation):
    id_ = ok(s.dispatch("docs.new", title="Orders", template="system"))["id"]
    real, mine, put = DocsCatalog.transaction, get_ident(), []

    def transaction(self):
        if get_ident() == mine and not put:
            put.append(id_)
            with ThreadPoolExecutor(1) as other:  # after this call read that it is not
                ok(other.submit(s.dispatch, "docs.delete", doc=id_).result())
        return real(self)

    monkeypatch.setattr(DocsCatalog, "transaction", transaction)
    line = {"line": 1} if operation == "docs.design_tick" else {}
    refused(s.dispatch(operation, doc=id_, **line), "DOCUMENT_TRASHED")
    said = ok(s.dispatch("docs.design_show", doc=id_))
    assert (put, said["ticked"], said["baseline"]) == ([id_], 0, None)
