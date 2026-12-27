"""What is typed for an artifact, or for one that is not there yet, is kept until it is saved or
discarded (`toft.artifacts.drafts`, ticket 119): nothing typed is lost, and nothing replaced
unnoticed."""

from __future__ import annotations

import shutil
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing
from typing import Any

import pytest

from toft.artifacts import catalog
from toft.artifacts.catalog import ArtifactCatalog
from toft.cli.main import main
from toft.core import descriptions
from toft.core.ids import new_id
from toft.core.level_copy import carry_over
from toft.core.tenant import TenantContext, toft_home
from toft.session import Session

from .conftest import MARKER, as_, catalog_bytes, err, ok, reg

SAVE = "artifacts.describe"


@pytest.fixture
def a(s) -> str:
    return reg(s, "a", description="was")


def draft(s: Session, of: str = "", save: str = SAVE, **more: Any) -> dict[str, Any]:
    return ok(s.dispatch("artifacts.draft", save=save, of=of, **more))


def typed(s: Session, of: str = "", save: str = SAVE) -> dict[str, Any]:
    return ok(s.dispatch("artifacts.typed", save=save, of=of))


def test_what_is_typed_is_there_again_in_another_session(s, a):
    said = draft(s, a, texts={"text": "now"}, was={"text": "was"}, writer="p", number=1)
    assert (said["kept"], said["draft"], said["edit"], said["left_out"]) == (True, True, 1, None)
    with Session("acme", opened_by="script") as later:
        now = typed(later, a)
    assert (now["texts"], now["was"], now["edit"]) == ({"text": "now"}, {"text": "was"}, 1)
    assert now["typed_at"] == said["typed_at"]
    assert ok(s.dispatch("artifacts.get", id=a))["description"] == "was"  # nothing is saved


def test_each_place_has_its_own(s, a):
    b = reg(s, "b")
    draft(s, a, texts={"text": "of a"})
    draft(s, b, texts={"text": "of b"})
    draft(s, texts={"text": "of none yet"})
    draft(s, a, "artifacts.tag", texts={"tags": ["x", "y"]})
    assert typed(s, a)["texts"] == {"text": "of a"}
    assert typed(s, b)["texts"] == {"text": "of b"}
    assert typed(s)["texts"] == {"text": "of none yet"}
    assert typed(s, a, "artifacts.tag")["texts"] == {"tags": ["x", "y"]}


def test_every_draft_of_an_operation_is_listed_in_the_order_it_was_typed(s, a):
    assert ok(s.dispatch("artifacts.drafts", save=SAVE))["drafts"] == []
    for of in ("sent:b", a, "", "sent:a"):
        draft(s, of, texts={"text": f"of {of}"}, writer="p", number=1)
    draft(s, a, "artifacts.tag", texts={"tags": ["x"]})
    draft(s, "", writer="p", number=2)  # dropped
    rows = ok(s.dispatch("artifacts.drafts", save=SAVE))["drafts"]
    assert [(row["of"], row["texts"]["text"]) for row in rows] == [
        ("sent:b", "of sent:b"), (a, f"of {a}"), ("sent:a", "of sent:a"),
    ]  # fmt: skip
    assert all(row["typed_at"] for row in rows)


def test_a_thing_that_is_no_artifact_is_called_by_its_name(s):
    draft(s, "raw.orders", texts={"text": "One row an order"})
    assert typed(s, "raw.orders")["texts"] == {"text": "One row an order"}
    assert typed(s, "raw.others")["texts"] is None


def test_a_thing_that_is_gone_is_found_by_what_it_was_called(s):
    """A lake table's draft is of the table's own id; who opens its page after a drop has only its
    name, which `was` has."""
    of = "1e72355f-8e3a-420a-b7c9-d6220e89e91a"
    draft(s, of, texts={"text": "One row an order"}, was={"text": "", "id": "raw.orders"})
    found = typed(s, "raw.orders")
    assert (found["of"], found["texts"]) == (of, {"text": "One row an order"})
    assert typed(s, "raw.others")["texts"] is None
    assert typed(s)["texts"] is None
    draft(s, "raw.orders", texts={"text": "Its own"})
    assert typed(s, "raw.orders")["texts"] == {"text": "Its own"}


def test_of_two_that_had_the_name_the_one_typed_on_last_is_found(s, monkeypatch):
    """A table that was dropped, and one of the same name that was made and dropped since."""
    first, second = (f"1e72355f-8e3a-420a-b7c9-d6220e89e91{n}" for n in "ab")
    for at, of in enumerate((first, second, first), 1):
        monkeypatch.setattr(catalog, "now", lambda at=at: f"2026-12-22T15:00:0{at}.000+00:00")
        was = {"text": "", "id": "raw.orders"}
        draft(s, of, texts={"text": f"typed {at}"}, was=was, writer="p", number=at)
        found = typed(s, "raw.orders")
        assert (found["of"], found["texts"]) == (of, {"text": f"typed {at}"})


def test_a_draft_that_is_dropped_is_gone_and_a_late_text_does_not_bring_it_back(s, a):
    draft(s, a, texts={"text": "now"}, writer="p", number=1)
    said = draft(s, a, writer="p", number=3)
    assert (said["kept"], said["draft"], said["edit"]) == (True, False, 2)
    late = s.dispatch("artifacts.draft", save=SAVE, of=a, texts={"text": "n"}, writer="p", number=2)
    assert ok(late)["kept"] is False
    assert [w.code for w in late.warnings] == ["TEXT_NOT_KEPT"]
    assert typed(s, a)["texts"] is None


def test_nor_after_one_who_names_no_writer_dropped_it(s, a):
    """The console does, as the call that saves it ended well."""
    draft(s, a, texts={"text": "now"}, writer="p", number=2)
    assert draft(s, a, base=1)["draft"] is False
    late = {"save": SAVE, "of": a, "texts": {"text": "no"}, "writer": "p", "number": 1}
    assert ok(s.dispatch("artifacts.draft", **late))["kept"] is False
    assert typed(s, a)["texts"] is None


def test_what_says_what_was_saved_is_no_draft(s, a):
    draft(s, a, texts={"text": "now"}, was={"text": "was"}, writer="p", number=1)
    said = draft(s, a, texts={"text": "was"}, was={"text": "was"}, writer="p", number=2)
    assert (said["kept"], said["draft"]) == (True, False)
    draft(s, a, "artifacts.link", texts={"type": "", "target": "x"}, was={"type": ""})
    assert typed(s, a, "artifacts.link")["texts"] == {"target": "x"}


def test_a_text_of_elsewhere_is_not_replaced_unseen(s, a):
    draft(s, a, texts={"text": "one"}, writer="p", number=1)
    other = {"save": SAVE, "of": a, "texts": {"text": "two"}, "writer": "q", "number": 1}
    refused = err(s.dispatch("artifacts.draft", **other, base=0), "DRAFT_STALE")
    assert "two" not in str(refused)
    assert typed(s, a)["texts"] == {"text": "one"}
    assert draft(s, a, texts={"text": "one"}, writer="q", number=2)["kept"]  # the same text
    draft(s, a, texts={"text": "two"}, writer="q", number=3, base=1)
    err(s.dispatch("artifacts.draft", save=SAVE, of=a, writer="p", number=2, base=1), "DRAFT_STALE")
    assert typed(s, a)["texts"] == {"text": "two"}
    draft(s, a, texts={"text": "three"}, writer="p", number=3, base=typed(s, a)["edit"])
    assert typed(s, a)["texts"] == {"text": "three"}


CATALOG = "tenants/acme/catalogs/artifacts.sqlite"


@pytest.fixture
def reader(s, home) -> Iterator[None]:
    """Another program has the catalog open: so SQLite doesn't empty its log by itself."""
    with closing(sqlite3.connect(home / CATALOG)) as con:
        con.execute("SELECT count(*) FROM links").fetchall()
        yield


def test_a_line_with_a_password_is_left_out_and_said_and_is_in_no_file(s, a, home, reader):
    draft(s, a, texts={"text": "one\npassword=hunt"}, writer="p", number=1)  # not one yet
    assert b"password=hunt" in catalog_bytes(home)
    text = f"one\npassword={MARKER}\nthree"
    result = s.dispatch(
        "artifacts.draft", save=SAVE, of=a, texts={"text": text}, writer="p", number=2
    )
    said = ok(result)
    assert said["left_out"] == {"lines": {"text": [2]}, "texts": [], "rest": {"text": "one\nthree"}}
    (warning,) = result.warnings
    assert (warning.code, "line 2 of `text`" in warning.message) == ("SECRET_IN_TEXT", True)
    assert MARKER not in str(warning)
    assert typed(s, a)["texts"] == {"text": "one\nthree"}
    assert b"password=hunt" not in catalog_bytes(home)
    assert MARKER.encode() not in catalog_bytes(home)
    assert MARKER.encode() not in catalog_bytes(home, name="runs")


def test_what_it_said_before_is_held_against_the_same_rule(s, a, home):
    was = {"text": f"one\npassword={MARKER}\nthree"}
    result = s.dispatch("artifacts.draft", save=SAVE, of=a, texts={"text": "two"}, was=was)
    assert (ok(result)["left_out"], typed(s, a)["was"]) == (None, {"text": "one\nthree"})
    (warning,) = result.warnings
    assert warning.code == "SECRET_IN_TEXT"
    assert "line 2 of what `text` was before holds" in warning.message
    assert MARKER.encode() not in catalog_bytes(home)
    both = {"texts": {"text": f"password={MARKER}"}, "was": was}
    said = s.dispatch("artifacts.draft", save=SAVE, of=a, base=1, **both)
    assert [w.code for w in said.warnings] == ["SECRET_IN_TEXT"] * 2


def test_a_half_typed_password_leaves_the_log_once_nobody_reads(s, a, home, reader):
    """SQLite can't empty its log while another is in the middle of a read: the next question of
    the page does, and nobody waits for it."""
    draft(s, a, texts={"text": "password=hunt"}, writer="p", number=1)  # not one yet
    with closing(sqlite3.connect(home / CATALOG, isolation_level=None)) as other:
        other.execute("BEGIN")
        other.execute("SELECT count(*) FROM links").fetchall()
        began = time.monotonic()
        draft(s, a, texts={"text": f"password={MARKER}"}, writer="p", number=2)
        typed(s, a)
        assert time.monotonic() - began < 2  # SQLite would wait 5 s for it, each time
        assert b"password=hunt" in catalog_bytes(home)
    typed(s, a)
    assert b"password=hunt" not in catalog_bytes(home)


KEY = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC"


@pytest.mark.parametrize("end", ["-----END PRIVATE KEY-----\nafter", ""])
def test_a_private_key_goes_with_all_its_lines(s, a, home, end):
    text = f"before\n-----BEGIN PRIVATE KEY-----\n{KEY}\n{end}"
    said = draft(s, a, texts={"text": text}, writer="p", number=1)
    assert said["left_out"]["lines"] == {"text": [2, 3, 4]}
    assert typed(s, a)["texts"] == {"text": "before\nafter" if end else "before"}
    assert KEY.encode() not in catalog_bytes(home)


def test_what_only_the_whole_text_shows_goes_whole(s, a, monkeypatch):
    """No rule finds one there today. One that does later must not leave the draft what the save
    refuses."""
    monkeypatch.setattr(descriptions, "looks_secret", lambda text: "one\ntwo" in text)
    said = draft(s, a, texts={"text": "one\ntwo"}, writer="p", number=1)
    assert (said["draft"], said["left_out"]["texts"]) == (False, ["text"])


def test_a_text_that_is_all_password_leaves_the_others(s, home):
    link = {"type": f"token={MARKER}", "target": "x"}
    said = draft(s, save="artifacts.link", texts=link, writer="p", number=1)
    assert said["left_out"] == {"lines": {}, "texts": ["type"], "rest": {"target": "x"}}
    said = draft(s, save="artifacts.link", texts={"type": link["type"]}, writer="p", number=2)
    assert (said["draft"], said["left_out"]["rest"]) == (False, {})
    said = draft(s, save="artifacts.tag", texts={"tags": ["x", link["type"]]})
    assert said["left_out"]["texts"] == ["tags"]
    assert MARKER.encode() not in catalog_bytes(home)


@pytest.mark.parametrize(
    ("more", "code"),
    [
        ({"save": "nothing.there"}, "INVALID_PARAMS"),
        ({"texts": {"nothing": "x"}}, "INVALID_PARAMS"),
        ({"texts": {"text": 3}}, "INVALID_PARAMS"),
        ({"texts": {"text": "x"}, "was": {"other": "x"}}, "INVALID_PARAMS"),
        ({"texts": {"text": "x" * 1_000_001}}, "INVALID_PARAMS"),
        ({"texts": {"text": "\ud800"}}, "INVALID_PARAMS"),
        ({"save": "vault.add", "texts": {"secret": "x"}}, "INVALID_PARAMS"),
        ({"of": new_id()}, "ARTIFACT_NOT_FOUND"),
        ({"of": "two\nlines"}, "INVALID_PARAMS"),
        ({"of": f"token={MARKER}"}, "INVALID_PARAMS"),
        ({"run_id": f"token={MARKER}"}, "INVALID_PARAMS"),
        ({"run_id": new_id(), "texts": None}, "INVALID_PARAMS"),
    ],
)
def test_what_can_be_no_draft_is_refused(s, more, code):
    given = {"save": SAVE, "of": "", "texts": {"text": "x"}, **more}
    refused = err(s.dispatch("artifacts.draft", **given), code)
    assert MARKER not in str(refused)


def test_an_archived_one_keeps_its_draft_and_one_that_goes_does_not(s, a):
    draft(s, a, texts={"text": "now"})
    ok(s.dispatch("artifacts.set_status", id=a, status="archived"))
    assert typed(s, a)["texts"] == {"text": "now"}
    ok(as_(s, "maker", "artifacts.remove", id=a))
    with ArtifactCatalog.for_tenant(TenantContext.at(toft_home(), "acme")) as cat:
        assert cat.draft(SAVE, a).texts is None


def test_a_draft_marks_what_it_is_of_so_its_making_is_not_undone(s, a):
    marks = lambda: ok(s.dispatch("artifacts.marks", ids=[a]))["artifacts"][0]  # noqa: E731
    before = marks()
    draft(s, a, texts={"text": "now"}, writer="p", number=1)
    assert marks() != before
    draft(s, a, writer="p", number=2)
    assert marks() == before


def test_personal_s_are_personal_s(s):
    with Session("personal", opened_by="script") as p:
        mine = reg(p, "mine")
        draft(p, mine, texts={"text": "now"})
    refused = {"save": SAVE, "of": f"personal:{mine}", "texts": {"text": "x"}}
    err(s.dispatch("artifacts.draft", **refused), "PERSONAL_READ_ONLY")
    assert typed(s, f"personal:{mine}")["texts"] is None  # it is typed on in personal alone


def test_no_run_has_it(s, a):
    draft(s, a, texts={"text": "now"})
    typed(s, a)
    ok(s.dispatch("artifacts.drafts", save=SAVE))
    runs = ok(s.dispatch("runs.list"))["runs"]
    own = {"artifacts.draft", "artifacts.drafts", "artifacts.typed"}
    assert not {run["operation"] for run in runs} & own


def test_no_page_s_text_follows_a_restored_draft(s, a, home, tmp_path):
    """The drafts are the backup's; a page of today still sends, and hears of it."""
    draft(s, a, texts={"text": "then"}, writer="p", number=1)
    catalogs = home / "tenants" / "acme" / "catalogs"
    s.close()
    staged = tmp_path / "staged"
    shutil.copytree(catalogs, staged)
    with Session("acme", opened_by="script") as now:
        draft(now, a, texts={"text": "today"}, writer="p", number=2)
        draft(now, texts={"text": "a new one of today"}, writer="p", number=3)
    assert carry_over(staged, catalogs, {"artifacts": ArtifactCatalog}) == []
    with ArtifactCatalog(staged / "artifacts.sqlite") as cat:
        row = cat.draft(SAVE, a)
        assert (row.texts, row.writer, row.edit > 2) == ({"text": "then"}, None, True)
        assert (cat.draft(SAVE, "").texts, cat.draft(SAVE, "").edit > 1) == (None, True)


def test_they_are_the_screens_and_in_no_help(capsys):
    with pytest.raises(SystemExit):
        main(["artifacts", "--help"])
    said = capsys.readouterr().out
    assert "describe" in said and "draft" not in said and "typed" not in said
