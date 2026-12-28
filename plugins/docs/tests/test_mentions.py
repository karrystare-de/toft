"""The `mentions` links of a document, in step with the `[[links]]` of its last version whatever
becomes of it or of what it names (ticket 52, criteria 4, 5, 6 and 9)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

import toft_docs
from toft.artifacts.mentions import Mention
from toft.contracts import Status
from toft.core.catalog import held_catalog
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.mentions import escaped
from toft.dispatch.handler import HandlerContext
from toft.testing import act_before, inline_session, tenant_command
from toft_docs import catalog as catalog_module
from toft_docs.base import DocsChange
from toft_docs.catalog import MIGRATIONS, MOST_NAMES, DocsCatalog

from .conftest import MODULES, catalog_file, new, ok, refused, rows, runs, show


def links(s, id_: str) -> set[tuple[str, str]]:
    """What `id_` links to: each target and who wrote the link."""
    found = ok(s.dispatch("artifacts.related", id=id_, direction="out"))["links"]
    assert {row["type"] for row in found} <= {"mentions"}
    return {(row["id"], row["written_by"]) for row in found}


def save(s, id_: str, text: str | None = None, **params: Any) -> dict[str, Any]:
    given = {} if text is None else {"text": text}
    return ok(s.dispatch("docs.save", doc=id_, **given, **params))


def findings(s) -> list[str]:
    return [one["code"] for one in s.dispatch("docs.doctor").report["findings"]]


def test_a_save_adds_and_removes_the_links_its_text_does(s):
    orders, stock, a = new(s, "Orders"), new(s, "Stock"), new(s, "A", "see [[Orders]]")
    assert links(s, a) == {(orders, "docs")}
    save(s, a, "see [[stock|it]] and [[Orders#Setup]]")
    assert links(s, a) == {(orders, "docs"), (stock, "docs")}
    save(s, a, "`[[Orders]]` and [[Nothing]]")
    assert links(s, a) == set()
    save(s, a, from_version=1)
    assert links(s, a) == {(orders, "docs")}
    assert findings(s) == []


def test_a_preset_that_a_text_shows_is_linked_and_runs_nothing(s):
    call = {"operation": "storage.list", "params": {"kind": "folder"}}
    preset = ok(s.dispatch("runs.preset_save", name="nightly", **call))["id"]
    text = "1. Load it:\n\n![[preset:nightly]]\n"
    runbook = new(s, "Runbook", text)
    assert links(s, runbook) == {(preset, "docs")}
    assert ok(s.read("docs.show", doc=runbook))["text"] == text
    s.dispatch("docs.library_shown", doc=runbook, links=["![[preset:nightly]]"]).raise_for_error()
    save(s, runbook)
    (its,) = ok(s.read("runs.presets"))["presets"]
    assert its["last_run"] is None


def test_a_draft_links_once_it_is_a_version(s):
    orders, a = new(s, "Orders"), new(s, "A", "text")
    before = len(runs())
    ok(s.dispatch("docs.draft", id=a, text="see [[Orders]]", base=1))
    assert links(s, a) == set() and len(runs()) == before + 1  # related's own
    save(s, a)
    assert links(s, a) == {(orders, "docs")}


@pytest.mark.parametrize("operation", toft_docs.MODULE.handlers, ids=lambda one: one.name)
def test_no_operation_can_forget_the_links_its_change_asks_for(operation):
    """What changes a document has `change`; the base does the rest as it ends."""
    if operation.safety_tier != "S0":
        assert issubclass(operation, DocsChange)
        assert operation.on_handle is DocsChange.on_handle


def test_a_change_that_fails_halfway_leaves_the_links_in_step(s, monkeypatch):
    a, x = new(s, "A", "see [[B]]"), new(s, "X")
    ok(s.dispatch("docs.delete", doc=x))
    with monkeypatch.context() as patched:
        act_before(patched, DocsCatalog, "set_trashed", busy)
        refused(s.dispatch("docs.restore", doc=x, as_="B"), "CATALOG_BUSY")
    assert links(s, a) == {(x, "docs")}


def busy() -> None:
    raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "another process writes", "Again.")


def test_links_of_other_types_and_of_the_owner_stay(s):
    orders, a = new(s, "Orders"), new(s, "A", "text")
    for type_ in ("explains", "mentions"):
        ok(s.dispatch("artifacts.link", source=a, type=type_, target=orders))
    save(s, a, "see [[Orders]]")
    save(s, a, "no more")
    kept = ok(s.dispatch("artifacts.related", id=a, direction="out"))["links"]
    assert {(row["type"], row["written_by"]) for row in kept} == {
        ("explains", "owner"), ("mentions", "owner"),
    }  # fmt: skip


def test_a_text_with_no_link_runs_nothing_more(s):
    a = new(s, "A", "text")
    before = [operation for operation, _ in runs()]
    save(s, a, "other text")
    assert "artifacts.mention" not in [operation for operation, _ in runs()][len(before) :]


def test_a_document_made_later_is_linked_by_the_texts_that_name_it(s):
    a, b = new(s, "A", "see [[Orders]]"), new(s, "B", "see [[Orders#Setup]]")
    orders = new(s, "orders")
    assert links(s, a) == links(s, b) == {(orders, "docs")}
    lines = {one["id"]: one["updated"] for one in ok(s.dispatch("docs.list"))["documents"]}
    assert lines[a] < lines[orders]  # they were not changed: they stay where they were in a list
    assert findings(s) == []


def test_an_artifact_of_another_type_made_later_is_the_doctors_or_the_next_saves(s):
    a, b = new(s, "A", "see [[orders]]"), new(s, "B", "see [[orders]]")
    ok(s.dispatch("storage.create", scope="orders", kind="project"))
    assert links(s, a) == set()
    (one,) = s.dispatch("docs.doctor").report["findings"]
    assert one["code"] == "DOCUMENT_MENTIONS_STALE" and a in one["what"] and b in one["what"]
    save(s, b, "still see [[orders]]")
    assert len(links(s, b)) == 1 and findings(s) == ["DOCUMENT_MENTIONS_STALE"]
    ok(s.dispatch("docs.doctor", repair=True))
    assert links(s, a) == links(s, b) and findings(s) == []


def test_a_name_goes_to_who_has_it(s):
    a = new(s, "A", "see [[Orders]]")
    first = new(s, "Orders")
    ok(s.dispatch("docs.delete", doc=first))
    assert links(s, a) == {(first, "docs")}  # in the trash it is still what the text means
    second = new(s, "Orders")
    assert links(s, a) == {(second, "docs")}
    ok(s.dispatch("docs.rename", doc=second, to="Sales"))
    assert show(s, a)["text"] == "see [[Sales]]"
    save(s, a, "see [[Orders]]")
    ok(s.dispatch("docs.restore", doc=first))
    assert links(s, a) == {(first, "docs")}
    ok(s.dispatch("docs.archive", doc=first))
    assert links(s, a) == {(first, "docs")}
    third = new(s, "Orders")
    assert links(s, a) == {(third, "docs")}
    ok(s.dispatch("docs.delete", doc=third))
    ok(s.dispatch("docs.unarchive", doc=first))
    assert links(s, a) == {(first, "docs")}
    assert findings(s) == []


def test_the_links_of_what_is_deleted_for_good_go(s):
    a, orders = new(s, "A", "see [[Orders]]"), new(s, "Orders", "see [[A]]")
    b = new(s, "B", "text")
    ok(s.dispatch("artifacts.link", source=b, type="mentions", target=orders))
    ok(s.dispatch("docs.delete", doc=orders))
    with closing(sqlite3.connect(catalog_file())) as con:
        con.execute("UPDATE documents SET trashed_at = '2020-01-01T00:00:00.000+00:00' "
                    "WHERE trashed_at IS NOT NULL")  # fmt: skip
        con.commit()
    ok(s.dispatch("docs.gc"))
    assert links(s, a) == set()  # its name names nothing now
    assert links(s, b) == {(orders, "owner")}  # broken: the owner's to mend
    assert findings(s) == []


def test_brought_in_edited_and_restored_texts_link_too(s, tmp_path):
    orders = new(s, "Orders")
    file = tmp_path / "notes.md"
    file.write_text("see [[Orders]]", encoding="utf-8")
    notes = ok(s.dispatch("docs.add", file=str(file)))["id"]
    assert links(s, notes) == {(orders, "docs")}
    ok(s.dispatch("docs.delete", doc=notes))
    assert links(s, notes) == {(orders, "docs")}
    ok(s.dispatch("docs.restore", doc=notes))
    assert links(s, notes) == {(orders, "docs")}
    file.write_text("no more", encoding="utf-8")
    ok(s.dispatch("docs.save", doc=notes, file=str(file)))
    assert links(s, notes) == set()


def test_an_archived_document_gives_its_links_to_an_active_one_of_its_name(s):
    orders, a = new(s, "Orders"), new(s, "A", "see [[orders]]")
    ok(s.dispatch("storage.create", scope="orders", kind="project"))
    ok(s.dispatch("docs.archive", doc=orders))
    ((other, writer),) = links(s, a)
    assert writer == "docs" and ok(s.dispatch("artifacts.get", id=other))["type"] != "document"
    ok(s.dispatch("docs.unarchive", doc=orders))
    assert links(s, a) == {(orders, "docs")} and findings(s) == []


def test_another_kinds_template_links_what_it_names(s):
    orders = new(s, "Orders")
    ok(s.dispatch("docs.template_save", template="runbook", text="see [[Orders]]"))
    a = new(s, "A", None)
    assert links(s, a) == set()
    ok(s.dispatch("docs.set_kind", doc=a, kind="runbook"))
    assert show(s, a)["text"] == "see [[Orders]]" and links(s, a) == {(orders, "docs")}


def test_a_recovered_text_links_what_it_names(s):
    orders, a = new(s, "Orders"), new(s, "A", "see [[Orders]]")
    with closing(sqlite3.connect(catalog_file(module="artifacts"))) as con:
        con.execute("DELETE FROM artifacts WHERE id = ?", (a,))
        con.commit()
    ok(s.dispatch("docs.doctor", repair=True))
    assert links(s, show(s, f"Recovered document {a}")["id"]) == {(orders, "docs")}
    assert findings(s) == []


def test_a_text_saved_while_another_is_linked_has_the_links_of_the_last(s, monkeypatch):
    new(s, "Orders")
    stock, a = new(s, "Stock"), new(s, "A", "text")
    with monkeypatch.context() as patched:
        act_before(patched, Mention, "run", lambda: save(s, a, "see [[Stock]]"))
        save(s, a, "see [[Orders]]")
    assert show(s, a)["text"] == "see [[Stock]]"
    assert links(s, a) == {(stock, "docs")} and findings(s) == []


def test_a_text_kept_aside_links_nothing(s):
    new(s, "Orders")
    a = new(s, "A", "text")
    save(s, a, "see [[Orders]]", aside=True)
    assert links(s, a) == set() and findings(s) == []


# -- levels -------------------------------------------------------------------------------------


def test_a_plain_name_is_the_tenants_and_a_personal_one_says_so(s, personal):
    mine = new(personal, "Orders")
    a = new(s, "A", "see [[Orders]]")
    assert links(s, a) == set()
    save(s, a, "see [[personal:Orders]]")
    assert links(s, a) == {(f"personal:{mine}", "docs")}
    ours = new(s, "Orders")
    save(s, a, "see [[Orders]]")
    assert links(s, a) == {(ours, "docs")}
    new(s, "Only ours")
    b = new(personal, "B", "[[Only ours]] [[personal:Only ours]] [[personal:Orders]]")
    assert links(personal, b) == {(mine, "docs")}
    assert findings(s) == findings(personal) == []


def test_a_personal_document_renamed_is_still_what_a_tenants_text_means(s, personal):
    mine = new(personal, "Orders")
    a = new(s, "A", "see [[personal:Orders]]")
    ok(personal.dispatch("docs.rename", doc=mine, to="Sales"))
    assert show(s, a)["text"] == "see [[personal:Orders]]"  # personal never writes a tenant's
    assert findings(s) == []
    save(s, a, "still see [[personal:Orders]]")
    assert links(s, a) == {(f"personal:{mine}", "docs")}


def test_what_links_to_a_document_is_told_wherever_it_is(s, personal):
    """What the Document page lists: also what was put away, and in a tenant personal's too."""

    def linking(session, id_: str) -> set[tuple[str, str]]:
        found = ok(session.dispatch("artifacts.related", id=id_, direction="in"))["links"]
        return {(one["id"], one["status"]) for one in found}

    mine = new(personal, "Orders")
    of_mine = new(personal, "Of mine", "[[Orders]]")
    ours = new(s, "Orders")
    away, thrown, over = (new(s, title, "[[Orders]] [[personal:Orders]]") for title in "ABC")
    ok(s.dispatch("docs.archive", doc=away))
    ok(s.dispatch("docs.delete", doc=thrown))
    here = {(away, "archived"), (thrown, "archived"), (over, "active")}
    assert linking(s, ours) == here
    assert linking(s, f"personal:{mine}") == {*here, (f"personal:{of_mine}", "active")}
    assert linking(personal, mine) == {(of_mine, "active")}  # personal knows of no tenant's


# -- what stops halfway, and the doctor ---------------------------------------------------------


def test_a_text_is_kept_when_its_links_cant_be_and_the_doctor_says_so(s, monkeypatch):
    orders, a = new(s, "Orders"), new(s, "A", "text")

    def breaks(*_: Any) -> None:
        raise RuntimeError("stopped here")

    with monkeypatch.context() as patched:
        act_before(patched, Mention, "run", breaks)
        said = s.dispatch("docs.save", doc=a, text="see [[Orders]]")
    assert said.status is Status.SUCCESS and show(s, a)["text"] == "see [[Orders]]"
    (warning,) = said.warnings
    assert "the text is kept" in warning.message and "toft docs doctor --repair" in warning.hint
    doctor = s.dispatch("docs.doctor")
    (one,) = doctor.report["findings"]
    assert one["code"] == "DOCUMENT_MENTIONS_STALE" and a in one["what"]
    assert one["fix"] == "toft docs doctor --repair"
    ok(s.dispatch("docs.doctor", repair=True))
    assert links(s, a) == {(orders, "docs")} and findings(s) == []


def test_the_doctor_reads_the_text_itself(s):
    orders, a = new(s, "Orders"), new(s, "A", "text")
    with closing(sqlite3.connect(catalog_file())) as con:  # as another program writes it
        con.execute("UPDATE versions SET text = 'see [[Orders]]' WHERE document_id = ?", (a,))
        con.commit()
    assert "DOCUMENT_MENTIONS_STALE" in findings(s)
    ok(s.dispatch("docs.doctor", repair=True))
    assert links(s, a) == {(orders, "docs")} and findings(s) == []


def test_the_doctor_links_many_documents_some_at_a_time_and_says_how_far(s, monkeypatch):
    ids = [new(s, f"Doc {i}", "see [[orders]]") for i in range(7)]
    ok(s.dispatch("storage.create", scope="orders", kind="project"))
    (one,) = s.dispatch("docs.doctor").report["findings"]
    assert one["what"].startswith("7 document(s)") and "..." in one["what"]
    asked: list[int] = []
    real = HandlerContext.dispatch

    def dispatch(self, operation: str, **params: Any) -> Any:
        if operation == "artifacts.mention":
            asked.append(len(params["texts"]))
            if len(asked) == 2:
                busy()
        return real(self, operation, **params)

    monkeypatch.setattr("toft_docs.linking.AT_ONCE", 3)
    with monkeypatch.context() as patched:
        patched.setattr(HandlerContext, "dispatch", dispatch)
        done = s.dispatch("docs.doctor", repair=True)
    assert asked == [3, 3, 1]  # the second could not be made, and keeps the others from nothing
    assert [e.code for e in done.errors] == ["CATALOG_BUSY"]
    assert sum(bool(links(s, id_)) for id_ in ids) == 4
    ok(s.dispatch("docs.doctor", repair=True))
    assert all(links(s, id_) for id_ in ids) and findings(s) == []


def test_toft_doctor_lists_it_and_exits_5(cli):
    cli("docs", "new", "A", "--text", "see [[orders]]")
    cli("storage", "create", "orders", "--kind", "project")
    code, out, err = cli("doctor")
    assert code == 5 and "DOCUMENT_MENTIONS_STALE" in out + err
    assert "toft --tenant acme docs doctor --repair" in out + err


def test_an_archived_tenant_is_told_and_not_changed(s):
    new(s, "A", "see [[orders]]")
    ok(s.dispatch("storage.create", scope="orders", kind="project"))
    s.close()
    tenant_command("tenant.archive", name="t")
    with inline_session(modules=MODULES) as archived:
        (one,) = archived.dispatch("docs.doctor").report["findings"]
        assert one["code"] == "DOCUMENT_MENTIONS_STALE"
        assert one["fix"] == "Bring the tenant back first: toft tenant unarchive t. " \
            "Then: toft docs doctor --repair"  # fmt: skip
        refused(archived.dispatch("docs.doctor", repair=True), "TENANT_ARCHIVED")
    tenant_command("tenant.unarchive", name="t")
    with inline_session(modules=MODULES) as back:
        ok(back.dispatch("docs.doctor", repair=True))
        assert findings(back) == []


def test_a_text_of_very_many_links_has_the_first_of_them(s):
    orders = new(s, "Orders")
    text = "[[Orders]]\n" + "".join(f"[[name {i}]]\n" for i in range(MOST_NAMES + 10))
    said = s.dispatch("docs.new", title="A", text=text)
    assert [w.code for w in said.warnings] == ["MENTIONS_LEFT_OUT"]
    assert links(s, said.report["id"]) == {(orders, "docs")}
    assert findings(s) == []


# -- what an older toft left -------------------------------------------------------------------


class Before(DocsCatalog):
    """The docs catalog as ticket 51 left it."""

    MIGRATIONS = MIGRATIONS[:1]


def made_before(s, texts: dict[str, list[str]]) -> None:
    """Close the session and leave a home whose documents have these texts, as ticket 51 did."""
    s.close()
    catalog_file().unlink()
    with Before(catalog_file()) as old:
        for id_, its in texts.items():
            old.execute("INSERT INTO documents (id) VALUES (?)", (id_,))
            for version, text in enumerate(its, 1):
                old.execute(
                    "INSERT INTO versions VALUES (?, ?, NULL, '2026-12-01', 1, 0, 0, ?)",
                    (id_, version, text),
                )


def damage(word: str) -> None:
    """Empty the page of the docs catalog that `word` is on in a text: the search index has it too,
    without the spaces."""
    data = bytearray(catalog_file().read_bytes())
    at = data.index(f" {word} ".encode()) // 4096 * 4096
    data[at : at + 4096] = bytes(4096)
    catalog_file().write_bytes(data)


def test_one_damaged_text_of_an_older_home_hides_no_other_document(s):
    orders, bad, a = new(s, "Orders"), new(s, "Bad"), new(s, "A")
    long = "word " * 3000 + "quixotic " + "word " * 3000
    made_before(s, {orders: ["alpha"], bad: [long], a: ["see [[Orders]] and zebra"]})
    damage("quixotic")
    with inline_session(modules=MODULES) as later:
        listed = ok(later.dispatch("docs.list"))["documents"]
        assert {one["title"] for one in listed} == {"Orders", "Bad", "A"}
        assert show(later, a)["text"] == "see [[Orders]] and zebra"
        refused(later.dispatch("docs.show", doc=bad), "CATALOG_CORRUPT")
        made = new(later, "New", "zebra too [[Bad]]")
        hits = ok(later.dispatch("docs.search", text="zebra"))["documents"]
        assert {one["id"] for one in hits} == {a, made}
        result = later.dispatch("docs.doctor")
        unread, stale = result.report["findings"]
        assert (unread["code"], stale["code"]) == ("DOCUMENT_UNREADABLE", "DOCUMENT_MENTIONS_STALE")
        assert bad in unread["what"] and "toft backup restore" in unread["fix"]
        done = later.dispatch("docs.doctor", repair=True)
        assert [e.code for e in done.errors] == ["DOCUMENT_UNREADABLE"]  # only a backup has it
        assert links(later, a) == {(orders, "docs")}
        assert findings(later) == ["DOCUMENT_UNREADABLE"]


def test_a_text_that_is_damaged_later_stops_nothing_that_is_done_with_others(s, monkeypatch):
    orders, a = new(s, "Orders", "alpha"), new(s, "A", "see [[Orders]] and zebra")
    bad = new(s, "Bad", "zebra [[Orders]] " + "word " * 3000 + "quixotic " + "word " * 3000)
    s.close()
    damage("quixotic")
    with inline_session(modules=MODULES) as later:
        hits = ok(later.dispatch("docs.search", text="zebra"))["documents"]
        assert {one["id"]: bool(one["snippet"]) for one in hits} == {a: True, bad: False}
        ok(later.dispatch("docs.rename", doc=orders, to="Sales"))
        assert show(later, a)["text"] == "see [[Sales]] and zebra"
        assert findings(later) == ["DOCUMENT_UNREADABLE"]
        ok(later.dispatch("docs.delete", doc=bad))
        ok(later.dispatch("docs.delete", doc=a))
        with monkeypatch.context() as patched:
            patched.setattr("toft_docs.clock.now", lambda: datetime.now(UTC) + timedelta(days=31))
            done = later.dispatch("docs.gc")
        assert done.report["deleted"] == 1
        assert [w.code for w in done.warnings] == ["CATALOG_CORRUPT"]
        assert bad in done.warnings[0].message
        assert rows("SELECT id FROM documents WHERE id = ?", a) == []


def test_documents_made_before_are_searched_at_once_and_linked_by_the_doctor(s):
    orders, a = new(s, "Orders"), new(s, "A", "text")
    made_before(s, {orders: ["alpha"], a: ["gamma", "see [[Orders]] and zebra"]})
    with inline_session(modules=MODULES) as later:
        hits = ok(later.dispatch("docs.search", text="zebra"))["documents"]
        assert [one["id"] for one in hits] == [a]
        assert ok(later.dispatch("docs.search", text="gamma"))["documents"] == []
        assert findings(later) == ["DOCUMENT_MENTIONS_STALE"]
        ok(later.dispatch("docs.rename", doc=orders, to="Sales"))  # known by its name already
        assert show(later, a)["text"] == "see [[Sales]] and zebra"
        assert links(later, a) == {(orders, "docs")} and findings(later) == []


def test_the_names_of_a_text_are_read_before_the_catalog_is_locked(s, monkeypatch):
    """A text of 5 MB takes a while, and nobody else could write meanwhile."""
    real, held = catalog_module.mentions_in, []

    def reading(text: str) -> Any:
        held.append(held_catalog())
        return real(text)

    monkeypatch.setattr(catalog_module, "mentions_in", reading)
    orders, a = new(s, "Orders"), new(s, "A", "see [[Orders]]")
    save(s, a, "see [[Orders]] twice")
    ok(s.dispatch("docs.draft", id=a, text="typed [[Orders]]", base=2))
    save(s, a, "over it [[Orders]]")  # the draft is a version of its own
    ok(s.dispatch("docs.rename", doc=orders, to="Sales"))
    ok(s.dispatch("storage.create", scope="stock", kind="project"))
    new(s, "B", "see [[stock]]")
    with closing(sqlite3.connect(catalog_file())) as con:
        con.execute("DELETE FROM mentions")
        con.commit()
    ok(s.dispatch("docs.doctor", repair=True))
    assert len(held) > 7 and set(held) == {None}


def test_run_history_holds_no_name_of_a_link(s):
    a = new(s, "A", "see [[heron-crossing]]")
    save(s, a, "see [[heron-crossing]] twice [[heron-crossing#giraffe]]")
    new(s, "Heron-crossing")
    ok(s.dispatch("docs.doctor"))
    kept = json.dumps(rows("SELECT * FROM runs", module="runs"), default=str).lower()
    assert "heron" not in kept and "giraffe" not in kept


@pytest.mark.parametrize("name", ["a [b] c", "C# notes", "docs:one", "a|b", "Café", "x `y` z"])
def test_a_name_of_any_shape_links(s, name):
    target = new(s, name)
    a = new(s, "A", f"see [[{escaped(name)}]] and [[{escaped(name)}#Part|words]]")
    assert links(s, a) == {(target, "docs")}
