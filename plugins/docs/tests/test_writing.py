"""Drafts and versions: a draft is one row, kept in place and never recorded; a late or a stale
one replaces nothing; a cut keeps exactly what was typed, and makes no version of no change."""

from __future__ import annotations

import dataclasses

import pytest

import toft_docs
from toft.core.errors import ErrorCategory, HandlerError
from toft.testing import inline_session
from toft_docs.catalog import DocsCatalog
from toft_docs.params import DraftParams

from .conftest import TEXT, new, not_kept, ok, refused, rows, runs, show


def draft(s, id_, text, base, **params):
    return ok(s.dispatch("docs.draft", id=id_, text=text, base=base, **params))


def texts(level="t"):
    return [t for (t,) in rows("SELECT text FROM versions ORDER BY version", level=level)]


# -- the draft --------------------------------------------------------------------------------


def test_a_draft_is_one_row_updated_in_place_and_adds_no_run(s):
    id_ = new(s)
    before = runs()
    edit = show(s, id_)["edit"]
    for n in range(1, 6):
        done = draft(s, id_, f"{TEXT}{n}", edit, writer="page", number=n)
        assert done["kept"] is True and done["draft"] is True
    assert rows("SELECT document_id, text FROM drafts") == [(id_, f"{TEXT}5")]
    assert runs() == before
    assert texts() == [TEXT]  # no version of it yet
    shown = show(s, id_)
    assert (shown["text"], shown["draft"], shown["version"], shown["latest"]) == (
        f"{TEXT}5", True, None, 1,
    )  # fmt: skip
    assert show(s, id_, from_version=1)["text"] == TEXT


def test_a_late_draft_of_the_same_writer_never_replaces_a_newer_one(s):
    id_ = new(s)
    draft(s, id_, "first", 1, writer="page", number=1)
    draft(s, id_, "third", 1, writer="page", number=3)  # it need not wait for an answer
    late = not_kept(
        s.dispatch("docs.draft", id=id_, text="second", base=1, writer="page", number=2)
    )
    assert show(s, id_)["text"] == "third"
    again = draft(s, id_, "third", 1, writer="page", number=3)  # sent twice: the network failed
    assert again["kept"] is True and again["edit"] == late["edit"]


def test_a_text_typed_back_still_makes_an_older_one_late(s):
    id_ = new(s)
    draft(s, id_, "a", 1, writer="page", number=1)
    draft(s, id_, "a", 1, writer="page", number=3)  # typed b, and took it back
    not_kept(s.dispatch("docs.draft", id=id_, text="ab", base=1, writer="page", number=2))
    assert show(s, id_)["text"] == "a"


def test_two_writers_never_replace_each_others_text_in_silence(s):
    id_ = new(s)
    seen = show(s, id_)["edit"]
    one = draft(s, id_, "from page one", seen, writer="one", number=1)
    e = refused(
        s.dispatch("docs.draft", id=id_, text="from page two", base=seen, writer="two", number=1),
        "DRAFT_STALE",
    )
    assert f"toft docs show {id_}" in e.hint and "page one" not in e.hint
    assert show(s, id_)["text"] == "from page one"
    # page two shows both, and writes what it was given: now page one is the one to be told
    draft(s, id_, "from both", one["edit"], writer="two", number=2)
    refused(
        s.dispatch("docs.draft", id=id_, text="one more", base=seen, writer="one", number=2),
        "DRAFT_STALE",
    )
    assert show(s, id_)["text"] == "from both"


def test_the_same_text_from_two_writers_is_no_conflict(s):
    id_ = new(s)
    draft(s, id_, "same", 1, writer="one", number=1)
    done = draft(s, id_, "same", 1, writer="two", number=1)
    assert done["kept"] is True and done["edit"] == show(s, id_)["edit"]


def test_a_draft_back_at_the_last_versions_text_is_no_draft(s):
    id_ = new(s)
    draft(s, id_, "typed", 1, writer="page", number=1)
    done = draft(s, id_, TEXT, 1, writer="page", number=2)
    assert (done["kept"], done["draft"]) == (True, False)
    assert rows("SELECT count(*) FROM drafts") == [(0,)]


def test_a_draft_needs_what_it_was_made_from(s):
    id_ = new(s)
    e = refused(s.dispatch("docs.draft", id=id_, text="x"), "INVALID_PARAMS")
    assert "missing required parameter `base`" in e.message
    (base,) = [f for f in dataclasses.fields(DraftParams) if f.name == "base"]
    assert base.default is dataclasses.MISSING  # so --help and a form say it too
    for number in (-1, 2**63):  # SQLite's numbers end there
        for operation, doc in (("docs.draft", "id"), ("docs.save", "doc")):
            given = {doc: id_, "text": "x", "base": 1, "writer": "page", "number": number}
            refused(s.dispatch(operation, **given), "INVALID_PARAMS")
    refused(s.dispatch("docs.draft", id=id_, text="x", base=1, writer="page"), "INVALID_PARAMS")
    refused(s.dispatch("docs.draft", id=id_, text="x", base=1, writer="", number=1),
            "INVALID_PARAMS")  # fmt: skip
    refused(s.dispatch("docs.draft", id="01" + "A" * 24, text="x", base=1), "DOCUMENT_NOT_FOUND")


# -- a version --------------------------------------------------------------------------------


def test_a_version_is_cut_from_the_draft_with_a_name_or_without_and_is_a_run(s):
    id_ = new(s)
    draft(s, id_, f"{TEXT}one\ntwo\n", 1, writer="page", number=1)
    result = s.dispatch("docs.save", doc=id_)
    saved = ok(result)
    assert (saved["version"], saved["new"], saved["name"]) == (2, True, None)
    assert (saved["added"], saved["removed"]) == (2, 0)
    assert result.artifacts == (id_,)
    assert rows("SELECT count(*) FROM drafts") == [(0,)]
    draft(s, id_, "all new\n", 1, writer="page", number=2)  # the page goes on as if nothing was
    named = ok(s.dispatch("docs.save", doc=id_, name="before the review"))
    assert (named["version"], named["name"]) == (3, "before the review")
    assert texts() == [TEXT, f"{TEXT}one\ntwo\n", "all new\n"]
    assert [op for op, caller in runs() if caller is None] == ["docs.new", "docs.save", "docs.save"]


def test_a_draft_that_changes_nothing_cuts_no_version(s):
    id_ = new(s)
    assert ok(s.dispatch("docs.save", doc=id_))["new"] is False
    named = ok(s.dispatch("docs.save", doc=id_, name="first"))  # the text is a version already
    assert (named["new"], named["version"], named["name"]) == (False, 1, "first")
    again = ok(s.dispatch("docs.save", doc=id_, name="the first"))
    assert (again["name"], again["was_named"]) == ("the first", "first")
    assert texts() == [TEXT]


def test_a_version_gets_its_name_whatever_was_typed_since(s):
    id_ = new(s)
    draft(s, id_, "two\n", 1, writer="page", number=1)
    ok(s.dispatch("docs.save", doc=id_))
    draft(s, id_, "three\n", 2, writer="page", number=2)
    before = show(s, id_)
    named = s.dispatch("docs.name_version", doc=id_, of_version=2, name=" as sent ")
    assert ok(named) == {"id": id_, "title": "Extract by SCN", "version": 2, "name": "as sent"}
    assert named.artifacts == (id_,)
    assert texts() == [TEXT, "two\n"]  # what was typed since is no version yet, and stays
    assert show(s, id_) == before
    ok(s.dispatch("docs.save", doc=id_))
    ok(s.dispatch("docs.name_version", doc=id_, of_version=1, name="first"))
    again = ok(s.dispatch("docs.name_version", doc=id_, of_version=2, name="sent"))
    assert (again["name"], again["was_named"]) == ("sent", "as sent")
    versions = ok(s.dispatch("docs.versions", doc=id_))["versions"]
    assert [one["name"] for one in versions] == [None, "sent", "first"]


def test_only_a_version_that_is_there_gets_a_name_of_one_line(s):
    id_ = new(s)
    e = refused(
        s.dispatch("docs.name_version", doc=id_, of_version=2, name="x"), "VERSION_NOT_FOUND"
    )
    assert "versions 1 to 1" in e.hint
    for name in ("", " ", "a\nb", "x" * 101):
        refused(s.dispatch("docs.name_version", doc=id_, of_version=1, name=name), "INVALID_PARAMS")
    ok(s.dispatch("docs.delete", doc=id_))
    refused(s.dispatch("docs.name_version", doc=id_, of_version=1, name="x"), "DOCUMENT_TRASHED")


@pytest.mark.parametrize(
    "text",
    [
        "a\r\nb\r\n",
        "a\nb",  # no line end at its end
        "trailing  \n\ttab\t\n\n\n",
        "nul \0 bell \x07 escape \x1b[31m form \x0c",
        "Đà Nẵng \U0001f469‍\U0001f4bb e\u0301 \ufeff inside \u2028 line",
        "\ufeffa mark in front",
        "",
    ],
)
def test_the_text_kept_is_exactly_what_was_typed(s, text):
    id_ = new(s, text=text)
    assert show(s, id_)["text"] == text
    draft(s, id_, f"{text}!", 1)
    assert show(s, id_)["text"] == f"{text}!"
    ok(s.dispatch("docs.save", doc=id_))
    ok(s.dispatch("docs.save", doc=id_, text=text))
    assert texts() == [text, f"{text}!", text]


def test_half_of_an_emoji_is_refused_as_no_text_can_hold_it(s):
    id_ = new(s)
    for refuse in (
        s.dispatch("docs.new", title="X", text="cut \ud83d"),
        s.dispatch("docs.draft", id=id_, text="cut \ud83d", base=1),
        s.dispatch("docs.save", doc=id_, text="cut \ud83d"),
    ):
        refused(refuse, "INVALID_PARAMS")


def test_a_text_over_the_most_is_refused_and_the_most_is_a_setting():
    config = toft_docs.DocsConfig(max_text_bytes=10)
    with inline_session("small", modules=(toft_docs.MODULE,), docs=config) as s:
        id_ = new(s, text="é" * 5)  # ten bytes
        for refuse in (
            s.dispatch("docs.new", title="X", text="é" * 6),
            s.dispatch("docs.draft", id=id_, text="é" * 6, base=1),
            s.dispatch("docs.save", doc=id_, text="é" * 6),
        ):
            e = refused(refuse, "TEXT_TOO_LARGE")
            assert "max_text_bytes" in e.hint
        assert ok(s.dispatch("docs.settings")) == {"version_after_s": 60, "max_text_bytes": 10}


def test_ten_megabytes_of_text_are_kept_whole(s):
    text = "".join(f"line {n} of a long log\n" for n in range(380_000))
    id_ = new(s, text=text)
    done = draft(s, id_, text + "one more\n", 1)
    assert done["kept"]
    saved = ok(s.dispatch("docs.save", doc=id_))
    assert (saved["added"], saved["removed"]) == (1, 0)
    assert show(s, id_)["text"] == text + "one more\n"


def test_a_text_given_to_save_keeps_a_draft_nobody_saw_as_a_version_first(s):
    id_ = new(s)
    draft(s, id_, "typed in the page", 1, writer="page", number=1)
    saved = ok(s.dispatch("docs.save", doc=id_, text="from a script"))
    assert (saved["version"], saved["draft_kept_as"]) == (3, 2)
    assert texts() == [TEXT, "typed in the page", "from a script"]
    # the page, whose text is not the current one any more, is told
    refused(s.dispatch("docs.draft", id=id_, text="typed on", base=1, writer="page", number=2),
            "DRAFT_STALE")  # fmt: skip


def test_a_page_saves_its_last_text_and_the_version_in_one_call(s):
    """What a page that closes sends: no answer comes back to it."""
    id_ = new(s)
    draft(s, id_, "typed", 1, writer="page", number=1)
    saved = ok(s.dispatch("docs.save", doc=id_, text="typed on", base=1, writer="page", number=2))
    assert (saved["version"], saved["kept"], "draft_kept_as" in saved) == (2, True, False)
    assert texts() == [TEXT, "typed on"]
    # one that comes late cuts what is there now, and says that its own text was not it
    draft(s, id_, "typed on and on", 1, writer="page", number=4)
    late = not_kept(s.dispatch("docs.save", doc=id_, text="typed on and", base=1, writer="page",
                               number=3))  # fmt: skip
    assert late["version"] == 3
    assert texts()[-1] == "typed on and on"
    # another page's, made from an older text, is refused and changes nothing
    refused(s.dispatch("docs.save", doc=id_, text="other", base=1, writer="other", number=1),
            "DRAFT_STALE")  # fmt: skip
    assert len(texts()) == 3


def aside(s, id_, text, name="Kept aside"):
    return ok(s.dispatch("docs.save", doc=id_, text=text, name=name, aside=True))


def test_a_text_kept_aside_is_a_version_before_the_documents_own(s):
    id_ = new(s)
    theirs = draft(s, id_, "theirs", 1, writer="page", number=1)
    done = aside(s, id_, "mine")
    assert (done["version"], done["name"], done["new"], done["latest"]) == (
        3,
        "Kept aside",
        True,
        4,
    )
    assert texts() == [TEXT, "theirs", "mine", "theirs"]
    shown = show(s, id_)
    assert (shown["text"], shown["draft"], shown["latest"]) == ("theirs", False, 4)
    assert (shown["edit"], done["edit"]) == (theirs["edit"], theirs["edit"])  # it is as it was
    draft(s, id_, "theirs, on", theirs["edit"], writer="page", number=2)
    lines = {v["version"]: (v["added"], v["removed"]) for v in ok(
        s.dispatch("docs.versions", doc=id_))["versions"]}  # fmt: skip
    assert lines[3] == lines[4] == (1, 1)


def test_a_text_kept_aside_twice_is_there_once(s):
    """The answer to the first try may have been lost."""
    id_ = new(s)
    first = aside(s, id_, "mine")
    again = aside(s, id_, "mine")
    assert (again["version"], again["latest"], again["new"]) == (first["version"], 3, False)
    assert aside(s, id_, TEXT)["new"] is False  # the document has that text
    assert texts() == [TEXT, "mine", TEXT]
    aside(s, id_, "mine", name="another name")
    assert texts() == [TEXT, "mine", TEXT, "mine", TEXT]


def test_the_document_never_has_the_text_that_is_kept_aside(s, monkeypatch):
    """Both versions are one change: what fails in the middle of it leaves nothing."""
    id_ = new(s)
    was = DocsCatalog.add_version

    def fails_second(self, id_, version, *args, **kwargs):
        if version == 3:
            raise HandlerError(ErrorCategory.RESOURCE, "DISK_FULL", "no room", "Make some.")
        was(self, id_, version, *args, **kwargs)

    with monkeypatch.context() as patched:
        patched.setattr(DocsCatalog, "add_version", fails_second)
        refused(s.dispatch("docs.save", doc=id_, text="mine", aside=True), "DISK_FULL")
    assert (texts(), show(s, id_)["text"]) == ([TEXT], TEXT)


@pytest.mark.parametrize(
    "params", [{}, {"text": "x", "base": 1}, {"text": "x", "writer": "w", "number": 1}]
)
def test_only_a_text_is_kept_aside_and_it_writes_over_nothing(s, params):
    refused(s.dispatch("docs.save", doc=new(s), aside=True, **params), "INVALID_PARAMS")


def test_an_older_versions_text_comes_back_as_a_new_version(s):
    id_ = new(s)
    ok(s.dispatch("docs.save", doc=id_, text="second"))
    saved = ok(s.dispatch("docs.save", doc=id_, from_version=1))
    assert (saved["version"], saved["new"]) == (3, True)
    assert texts() == [TEXT, "second", TEXT]
    e = refused(s.dispatch("docs.save", doc=id_, from_version=9), "VERSION_NOT_FOUND")
    assert "1 to 3" in e.hint
    refused(s.dispatch("docs.save", doc=id_, from_version=1, text="x"), "INVALID_PARAMS")


@pytest.mark.parametrize("name", ["", " ", "two\nlines", "x" * 101])
def test_a_versions_name_is_one_short_line(s, name):
    refused(s.dispatch("docs.save", doc=new(s), name=name), "INVALID_PARAMS")


# -- the versions and a diff ------------------------------------------------------------------


def test_versions_are_listed_the_newest_first_without_their_text(s):
    id_ = new(s, text="a\nb\n")
    ok(s.dispatch("docs.save", doc=id_, text="a\nB\nc\n", name="capital"))
    versions = ok(s.dispatch("docs.versions", doc=id_))["versions"]
    assert [(v["version"], v["name"], v["bytes"], v["added"], v["removed"]) for v in versions] == [
        (2, "capital", 6, 2, 1),
        (1, None, 4, 0, 0),
    ]
    assert all(v["saved_at"] for v in versions) and "text" not in versions[0]
    assert len(ok(s.dispatch("docs.versions", doc=id_, limit=1))["versions"]) == 1
    refused(s.dispatch("docs.versions", doc=id_, limit=0), "INVALID_PARAMS")


def test_any_two_versions_can_be_compared(s):
    id_ = new(s, text="one\ntwo\nthree\nfour\nfive\n")
    ok(s.dispatch("docs.save", doc=id_, text="one\ntwo\nthree\nfour\nfive\nsix\n"))
    ok(s.dispatch("docs.save", doc=id_, text="one\n2\nthree\nfour\nfive\nsix\n"))
    last = ok(s.dispatch("docs.diff", doc=id_))
    assert (last["a"], last["b"], last["added"], last["removed"]) == (2, 3, 1, 1)
    # only the lines that changed, when no line around them is asked for
    lines = ok(s.dispatch("docs.diff", doc=id_, a=1, b=3, context=0))["diff"].splitlines()
    assert [x for x in lines if x[:2] not in ("--", "++", "@@")] == ["-two", "+2", "+six"]
    back = ok(s.dispatch("docs.diff", doc=id_, a=3, b=1))
    assert (back["added"], back["removed"]) == (1, 2)
    assert ok(s.dispatch("docs.diff", doc=id_, a=2, b=2))["diff"] == ""


def test_a_diff_of_line_ends_alone_says_so(s):
    id_ = new(s, text="a\nb\n")
    ok(s.dispatch("docs.save", doc=id_, text="a\r\nb\r\n"))
    result = s.dispatch("docs.diff", doc=id_)
    assert [w.code for w in result.warnings] == ["LINE_ENDINGS_ONLY"]


def test_a_version_that_is_not_there_is_refused(s):
    id_ = new(s)
    e = refused(s.dispatch("docs.diff", doc=id_), "VERSION_NOT_FOUND")  # only one so far
    assert "docs save" in e.hint
    refused(s.dispatch("docs.diff", doc=id_, a=1, b=2), "VERSION_NOT_FOUND")
    refused(s.dispatch("docs.diff", doc=id_, a=0, b=1), "VERSION_NOT_FOUND")
    refused(s.dispatch("docs.show", doc=id_, from_version=2**70), "VERSION_NOT_FOUND")
    refused(s.dispatch("docs.diff", doc=id_, a=1, b=1, context=-1), "INVALID_PARAMS")
