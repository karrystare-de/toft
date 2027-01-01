"""The `mentions` links a module writes for its texts (ticket 52): what each `[[name]]` names,
and the links kept in step with it, those of anyone else left as they are."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from toft.artifacts.catalog import MIGRATIONS, ArtifactCatalog
from toft.contracts import Status
from toft.session import Session, TenantCommands

from .conftest import as_, catalog_bytes, err, ok, reg
from .test_search_index import left_out, outdate


def doc(s: Session, name: str, **kw: Any) -> str:
    return reg(s, name, "document", "writer", **kw)


def mention(s: Session, id_: str, *names: str) -> dict[str, Any]:
    """Say that the text of `id_` mentions `names`, and nothing else."""
    return ok(as_(s, "writer", "artifacts.mention", texts={id_: list(names)}))


def links(s: Session, id_: str) -> set[tuple[str, str, str]]:
    """The links from `id_`: each one's type, target, and who wrote it."""
    found = ok(s.dispatch("artifacts.related", id=id_, direction="out"))["links"]
    return {(row["type"], row["id"], row["written_by"]) for row in found}


def means(s: Session, id_: str, name: str) -> dict[str, Any] | None:
    """What `[[name]]` names in the text of `id_`."""
    (text,) = ok(s.dispatch("artifacts.mentioned", texts={id_: [name]}))["texts"]
    return text["means"][name]


def named(s: Session, id_: str, name: str) -> str | None:
    found = means(s, id_, name)
    return None if found is None else found["id"]


@pytest.fixture
def a(s) -> str:
    return doc(s, "Source")


@pytest.fixture
def p(s) -> Iterator[Session]:
    """A personal session, open before the first call in acme: name it before `a`."""
    with Session("personal") as session:
        yield session


def test_the_links_of_a_text_are_those_of_its_names_and_no_others(s, a):
    orders, stock = doc(s, "Orders"), doc(s, "Stock")
    assert mention(s, a, "Orders", "Stock", "Nothing", "orders#Setup") == {"added": 2, "removed": 0}
    assert links(s, a) == {("mentions", orders, "writer"), ("mentions", stock, "writer")}
    assert mention(s, a, "ORDERS") == {"added": 0, "removed": 1}
    assert links(s, a) == {("mentions", orders, "writer")}
    assert mention(s, a, "Orders") == {"added": 0, "removed": 0}
    assert mention(s, a) == {"added": 0, "removed": 1}
    assert links(s, a) == set()


def test_a_link_of_anyone_else_is_left_as_it_is(s, a):
    mine, both, other = doc(s, "Mine"), doc(s, "Both"), reg(s, "other's")
    for type_, target in (("mentions", mine), ("mentions", both), ("explains", mine)):
        ok(s.dispatch("artifacts.link", source=a, type=type_, target=target))
    ok(as_(s, "maker", "artifacts.link", source=a, type="mentions", target=other))
    before = links(s, a)
    assert mention(s, a, "Both") == {"added": 0, "removed": 0}  # it is there already
    assert mention(s, a) == {"added": 0, "removed": 0}
    assert links(s, a) == before


def test_a_link_the_owner_asks_for_after_the_text_made_it_is_the_owners(s, a):
    orders = doc(s, "Orders")
    mention(s, a, "Orders")
    asked = s.dispatch("artifacts.link", source=a, type="mentions", target=orders)
    assert "undo" in ok(asked)
    assert links(s, a) == {("mentions", orders, "owner")}
    mention(s, a)
    assert links(s, a) == {("mentions", orders, "owner")}
    mention(s, a, "Orders")
    ok(s.dispatch("artifacts.undo", run_id=asked.run_id))  # and until it is undone
    assert links(s, a) == {("mentions", orders, "writer")}
    mention(s, a)
    assert links(s, a) == set()


def test_a_text_that_names_itself_makes_no_link(s, a):
    assert mention(s, a, "Source") == {"added": 0, "removed": 0}
    assert named(s, a, "Source") == a


# -- which one a name names ---------------------------------------------------------------------


def test_a_name_is_a_documents_first_then_the_first_made_of_another_type(s, a):
    note = reg(s, "Orders", "note")
    report = reg(s, "orders")
    assert named(s, a, "Orders") == note
    orders = doc(s, "Orders")
    assert named(s, a, "Orders") == orders
    assert named(s, a, "report:Orders") == report
    assert named(s, a, "note: orders#Setup|the setup") == note
    assert named(s, a, "table:Orders") is None


def test_what_a_text_shows_is_a_library_file_first(s, a):
    orders = doc(s, "Orders.png")
    assert named(s, a, "![[Orders.png]]") == orders  # nothing else has the name
    file = reg(s, "orders.png", "library_file", "writer")
    assert named(s, a, "![[Orders.png]]") == file
    assert means(s, a, "![[Orders.png|the plan]]")["start"] == 3
    assert named(s, a, "Orders.png") == orders
    assert named(s, a, "![[document:Orders.png]]") == orders
    assert mention(s, a, "Orders.png", "![[Orders.png]]") == {"added": 2, "removed": 0}
    assert {id_ for _, id_, _ in links(s, a)} == {orders, file}
    # also one that is put away: only the library has files to show
    ok(as_(s, "writer", "artifacts.set_status", id=file, status="archived", because="gone"))
    assert named(s, a, "![[Orders.png]]") == file
    newer = reg(s, "Orders.png", "library_file", "writer")
    assert named(s, a, "![[Orders.png]]") == newer


def shown(s: Session, a: str, name: str) -> str | None:
    return named(s, a, f"![[{name}]]")


def file(s: Session, name: str, *instead_of: str) -> str:
    """A library file that takes its name from no other but these."""
    return reg(s, name, "library_file", "writer", instead_of=list(instead_of))


def put_away(s: Session, id_: str, **kw: Any) -> None:
    ok(as_(s, "writer", "artifacts.set_status", id=id_, status="archived", **kw))


def renames(s: Session, id_: str, name: str, *instead_of: str, **kw: Any) -> None:
    ok(as_(s, "writer", "artifacts.rename", id=id_, name=name, instead_of=list(instead_of), **kw))


def test_a_name_is_taken_from_those_that_are_said_and_from_no_other(s, a):
    first = file(s, "plan.pdf")
    register = {"type": "library_file", "name": "PLAN.pdf"}
    err(as_(s, "writer", "artifacts.register", **register, instead_of=[first]), "ARTIFACT_EXISTS")
    put_away(s, first)  # it is out of the lists, and its name is its own all the same
    e = err(as_(s, "writer", "artifacts.register", **register, instead_of=[]), "ARTIFACT_EXISTS")
    assert first in e.hint
    other = file(s, "other.pdf")
    rename = {"id": other, "name": "plan.pdf"}
    err(as_(s, "writer", "artifacts.rename", **rename, instead_of=[]), "ARTIFACT_EXISTS")
    assert shown(s, a, "plan.pdf") == first and shown(s, a, "other.pdf") == other
    second = file(s, "plan.pdf", first)
    assert shown(s, a, "plan.pdf") == second


@pytest.mark.parametrize("because", ["chosen", "gone"])
def test_a_name_that_was_given_up_names_the_one_it_went_to_wherever_that_is(s, a, because):
    """Not another one again, as that is put away, or is deleted for good."""
    first = file(s, "plan.pdf")
    put_away(s, first)
    second = file(s, "plan.pdf", first)
    put_away(s, second, because=because)
    assert shown(s, a, "plan.pdf") == named(s, a, "plan.pdf") == second
    ok(as_(s, "writer", "artifacts.remove", id=second))
    assert shown(s, a, "plan.pdf") is None
    renames(s, first, "plan.pdf", active=True)  # it takes its name back
    assert shown(s, a, "plan.pdf") == first


def test_a_name_that_was_given_up_is_none_its_artifact_had(s, a):
    first = file(s, "plan.pdf")
    put_away(s, first)
    second = file(s, "plan.pdf", first)
    renames(s, first, "old plan.pdf")
    ok(as_(s, "writer", "artifacts.remove", id=second))
    assert shown(s, a, "plan.pdf") is None and shown(s, a, "old plan.pdf") == first


def test_an_artifact_that_had_the_name_once_has_it_no_more_as_another_takes_it(s, a):
    first = file(s, "plan.pdf")
    renames(s, first, "old plan.pdf")
    assert shown(s, a, "plan.pdf") == first
    second = file(s, "plan.pdf")
    renames(s, second, "new plan.pdf")
    assert shown(s, a, "plan.pdf") == second  # the last one that had it
    renames(s, first, "plan.pdf")
    renames(s, first, "old plan.pdf")
    assert shown(s, a, "plan.pdf") == first
    ok(as_(s, "writer", "artifacts.remove", id=first))
    assert shown(s, a, "plan.pdf") is None and shown(s, a, "new plan.pdf") == second


def test_what_the_links_would_name_were_there_a_new_one_of_a_name(s, a):
    first, note = file(s, "plan.pdf"), doc(s, "plan.pdf")
    put_away(s, first)
    links = ["![[Plan.pdf]]", "plan.pdf", "library_file:plan.pdf", "![[plan.pdf#a.pdf]]", "x"]

    def then(name: str) -> dict[str, str | None]:
        asked = {"texts": {a: links}, "as_new": {"library_file": name}}
        (text,) = ok(s.dispatch("artifacts.mentioned", **asked))["texts"]
        return {link: means and means["id"] for link, means in text["means"].items()}

    assert then("PLAN.pdf") == dict(zip(links, ("NEW", note, "NEW", "NEW", None), strict=True))
    assert then("plan.pdf#a.pdf") == dict(
        zip(links, (first, note, first, "NEW", None), strict=True)
    )
    assert shown(s, a, "plan.pdf") == first


def test_the_longest_start_that_is_a_name_is_what_is_named(s, a):
    c = doc(s, "C")
    assert named(s, a, "C# notes") == c
    whole = doc(s, "C# notes")
    assert means(s, a, "C# notes#Set up|how") == {
        "id": whole, "type": "document", "name": "C# notes", "status": "active", "kind": None,
        "gone": False, "heading": "Set up", "start": 0, "end": 8,
    }  # fmt: skip
    colon = doc(s, "report:Orders")
    reg(s, "Orders")
    assert named(s, a, "report:Orders") == colon


@pytest.mark.parametrize("away", ["archived", "gone", "renamed", "active"])
def test_a_longer_name_is_what_is_named_wherever_its_artifact_is(s, a, away):
    """Else the links of a title with a `#` in it would go to a shorter one as it is put away."""
    c, notes = doc(s, "C"), doc(s, "C# notes")
    if away == "renamed":
        ok(as_(s, "writer", "artifacts.rename", id=notes, name="Letters"))
    elif away != "active":
        because = {"because": "gone"} if away == "gone" else {}
        ok(as_(s, "writer", "artifacts.set_status", id=notes, status="archived", **because))
    assert named(s, a, "C# notes") == named(s, a, "C# notes#Set up") == notes
    assert named(s, a, "C# note") == named(s, a, "C") == c


def test_of_several_that_share_a_name_the_first_made_is_named_after_any_document(s, a):
    """A task that repeats has one title each time: a link stays with the one it led to."""
    first, second = reg(s, "Orders", "entry"), reg(s, "Orders", "entry")
    assert named(s, a, "Orders") == named(s, a, "entry:orders") == first
    ok(as_(s, "writer", "artifacts.mention", texts={a: ["Orders"]}))
    reg(s, "Orders", "entry")
    assert named(s, a, "Orders") == first
    ok(s.dispatch("artifacts.set_status", id=first, status="archived"))
    assert named(s, a, "Orders") == second  # an active one goes before one put away
    orders = doc(s, "Orders")
    assert named(s, a, "Orders") == orders and named(s, a, "entry:Orders") == second


def test_who_asks_is_told_which_others_have_the_name_too(s, p, a):
    """What is named stays the first made: the others are of its type and level, have that name now,
    and none is put away."""
    first, second, gone, was = (reg(s, "Orders", "entry") for _ in range(4))
    doc(s, "Stock"), reg(s, "Stock", "entry"), reg(p, "Orders", "entry")
    ok(s.dispatch("artifacts.set_status", id=gone, status="archived"))
    ok(as_(s, "maker", "artifacts.rename", id=was, name="Orders of old"))

    def alike(name: str) -> list[str]:
        texts = ok(s.dispatch("artifacts.mentioned", texts={a: [name]}, alike=True))["texts"]
        return texts[0]["means"][name]["alike"]

    assert named(s, a, "Orders") == first and alike("orders#Why") == [second]
    assert "alike" not in means(s, a, "Orders")
    assert alike("Stock") == [] and alike("personal:Orders") == []
    reg(s, "Sales", "entry")
    assert named(s, a, "Orders of old") == was and alike("Orders of old") == []
    ok(as_(s, "maker", "artifacts.rename", id=was, name="Sales"))
    # by the name that it had: those of the one it has now are no others of that
    assert named(s, a, "Orders of old") == was and alike("Orders of old") == []


def test_an_accent_and_a_case_written_two_ways_are_one_name(s, a):
    cafe = doc(s, "Café Straße")
    assert named(s, a, "cafe\u0301 STRASSE") == cafe


def test_an_active_one_goes_before_one_put_away(s, a):
    old = doc(s, "Orders")
    ok(as_(s, "writer", "artifacts.set_status", id=old, status="archived", because="gone"))
    assert named(s, a, "Orders") == old  # its links stay while it is in the trash
    archived = reg(s, "Orders")
    ok(s.dispatch("artifacts.set_status", id=archived, status="archived"))
    assert named(s, a, "Orders") == archived
    note = reg(s, "Orders", "note")
    assert named(s, a, "Orders") == note


def test_a_name_an_artifact_had_names_it_until_another_has_it(s, a):
    orders = reg(s, "Orders")
    mention(s, a, "Orders")
    ok(as_(s, "maker", "artifacts.rename", id=orders, name="Sales"))
    assert named(s, a, "orders") == orders and named(s, a, "report:Orders") == orders
    assert mention(s, a, "Orders") == {"added": 0, "removed": 0}
    second = reg(s, "Orders 2")
    ok(as_(s, "maker", "artifacts.rename", id=second, name="Orders"))
    ok(as_(s, "maker", "artifacts.rename", id=second, name="Orders 3"))
    assert named(s, a, "Orders") == second  # the last that had it
    third = reg(s, "Orders")
    assert named(s, a, "Orders") == third
    assert mention(s, a, "Orders") == {"added": 1, "removed": 1}
    ok(as_(s, "maker", "artifacts.remove", id=third))
    ok(as_(s, "maker", "artifacts.remove", id=second))
    assert named(s, a, "Orders") == orders


def test_a_name_that_goes_for_good_leaves_nothing_of_the_names_it_had(s, home):
    one = reg(s, "zebra-crossing")
    ok(as_(s, "maker", "artifacts.rename", id=one, name="plain"))
    ok(as_(s, "maker", "artifacts.remove", id=one))
    s.close()
    assert b"zebra-crossing" not in catalog_bytes(home)


# -- levels ----------------------------------------------------------------------------------------


def test_a_plain_name_is_the_tenants_own_and_personals_says_personal(s, p, a):
    theirs = doc(p, "Orders")
    assert named(s, a, "Orders") is None
    assert mention(s, a, "personal:orders#Setup") == {"added": 1, "removed": 0}
    assert links(s, a) == {("mentions", f"personal:{theirs}", "writer")}
    ours = doc(s, "Orders")
    mention(s, a, "Orders", "personal:document:Orders")
    assert links(s, a) == {
        ("mentions", ours, "writer"), ("mentions", f"personal:{theirs}", "writer"),
    }  # fmt: skip


def test_a_personal_text_names_personals_only(s, p):
    doc(s, "Tenant's own")
    doc(s, "Orders")
    source, theirs = doc(p, "Source"), doc(p, "Orders")
    assert named(p, source, "Tenant's own") is None
    assert named(p, source, "Orders") == named(p, source, "personal:Orders") == theirs
    mention(p, source, "personal:Orders", "Tenant's own")
    assert links(p, source) == {("mentions", theirs, "writer")}
    # read from the tenant, it names the same
    assert named(s, f"personal:{source}", "Orders") == f"personal:{theirs}"
    assert named(s, f"personal:{source}", "Tenant's own") is None
    refused = as_(s, "writer", "artifacts.mention", texts={f"personal:{source}": []})
    err(refused, "PERSONAL_READ_ONLY")


def test_the_links_to_a_personal_that_cant_be_read_stay_with_a_warning(s, p, a, home: Path):
    theirs = doc(p, "Orders")
    mention(s, a, "personal:Orders")
    outdate(home / "tenants" / "personal" / "catalogs" / "artifacts.sqlite")
    said = as_(s, "writer", "artifacts.mention", texts={a: ["personal:Orders", "personal:Other"]})
    left_out(said)
    assert ok(said) == {"added": 0, "removed": 0}
    left_out(as_(s, "writer", "artifacts.mention", texts={a: ["personal:Other"]}))
    with ArtifactCatalog(home / "tenants" / "acme" / "catalogs" / "artifacts.sqlite") as cat:
        assert [link.target for link in cat.links_from(a)] == [f"personal:{theirs}"]
    mentioned = s.dispatch("artifacts.mentioned", texts={a: ["personal:Other"]})
    left_out(mentioned)
    assert ok(mentioned)["texts"][0]["in_step"]
    # what names nothing of personal's never reads it
    assert as_(s, "writer", "artifacts.mention", texts={a: ["Orders"]}).warnings == ()


# -- who names it ----------------------------------------------------------------------------------


def mentioning(s: Session, *ids: str) -> dict[str, list[tuple[str, str]]]:
    found = ok(s.dispatch("artifacts.mentioning", ids=list(ids)))["mentioning"]
    return {ref: [(one["id"], one["name"]) for one in rows] for ref, rows in found.items()}


def test_mentioning_says_which_texts_name_each(s, p, a):
    orders, stock, theirs = doc(s, "Orders"), doc(s, "Stock"), doc(p, "Mine")
    b, mine = doc(s, "B"), doc(p, "Notes")
    mention(s, a, "Orders", "personal:Mine")
    mention(s, b, "Orders")
    mention(p, mine, "Mine")
    # one that the owner made is no text's
    ok(s.dispatch("artifacts.link", source=a, type="mentions", target=stock))
    ok(s.dispatch("artifacts.link", source=b, type="explains", target=stock))
    assert mentioning(s, orders, stock, f"personal:{theirs}", "gone") == {
        orders: [(a, "Source"), (b, "B")],
        stock: [],
        f"personal:{theirs}": [(a, "Source"), (f"personal:{mine}", "personal:Notes")],
        "gone": [],
    }
    named_here = [(mine, "Notes")]
    assert mentioning(p, theirs, f"personal:{theirs}") == {
        theirs: named_here, f"personal:{theirs}": named_here,
    }  # fmt: skip
    err(s.dispatch("artifacts.mentioning", ids=["x"] * 5000), "INVALID_PARAMS")


# -- in step ---------------------------------------------------------------------------------------


def in_step(s: Session, **texts: list[str]) -> list[bool]:
    given = {id_[1:]: names for id_, names in texts.items()}
    return [text["in_step"] for text in ok(s.dispatch("artifacts.mentioned", texts=given))["texts"]]


def test_mentioned_says_which_texts_have_other_links_than_their_names(s, a):
    orders, b = doc(s, "Orders"), doc(s, "Second")
    mention(s, a, "Orders")
    assert in_step(s, **{f"_{a}": ["Orders"], f"_{b}": []}) == [True, True]
    assert in_step(s, **{f"_{a}": [], f"_{b}": ["Orders"]}) == [False, False]
    ok(s.dispatch("artifacts.link", source=b, type="mentions", target=orders))
    assert in_step(s, **{f"_{b}": ["Orders"]}) == [True]
    assert in_step(s, **{f"_{b}": []}) == [True]  # the owner's


def test_mentioned_answers_as_if_one_had_another_name(s, a):
    orders, c = doc(s, "Orders"), doc(s, "C# notes")

    def then(name: str, target: str) -> str | None:
        asked = {"texts": {a: [target]}, "as_if": {orders: name}}
        (text,) = ok(s.dispatch("artifacts.mentioned", **asked))["texts"]
        return text["means"][target] and text["means"][target]["id"]

    assert then("Sales", "Sales#Part") == then("Sales", "document:sales") == orders
    assert then("Sales", "Orders") == orders  # a name it had
    assert then("C", "C# notes") == c and then("C", "C#other") == orders
    assert then("orders", "Orders") == orders
    assert then("Sales", "Nothing") is None and named(s, a, "Sales") is None


def test_a_text_that_is_gone_is_passed_over(s, a):
    orders = doc(s, "Orders")
    given = {"01GONE": ["Orders"], a: ["Orders"]}
    assert ok(as_(s, "writer", "artifacts.mention", texts=given)) == {"added": 1, "removed": 0}
    assert links(s, a) == {("mentions", orders, "writer")}
    texts = ok(s.dispatch("artifacts.mentioned", texts={"01GONE": ["Orders"]}))["texts"]
    assert texts == []


def test_only_the_module_of_the_text_writes_its_links(s, a):
    err(as_(s, "maker", "artifacts.mention", texts={a: []}), "NOT_OWNER")
    err(s.dispatch("artifacts.mention", texts={a: []}), "NOT_OWNER")


def test_texts_that_are_written_together_are_linked_all_or_none(s, a):
    doc(s, "Orders")
    theirs = reg(s, "Theirs", "report", "maker")
    texts = {a: ["Orders"], theirs: ["Orders"]}
    err(as_(s, "writer", "artifacts.mention", texts=texts), "NOT_OWNER")
    err(as_(s, "writer", "artifacts.mention", texts=dict(reversed(texts.items()))), "NOT_OWNER")
    assert links(s, a) == links(s, theirs) == set()


def test_the_run_keeps_no_name(s, a, home):
    doc(s, "Orders")
    mention(s, a, "zebra-crossing", "Orders")
    ok(s.dispatch("artifacts.mentioned", texts={a: ["zebra-crossing"]}))
    s.close()
    assert b"zebra-crossing" not in catalog_bytes(home, name="runs")


def test_an_archived_tenant_says_what_is_in_step_and_changes_nothing(s, a, home):
    doc(s, "Orders")
    s.close()
    with TenantCommands() as tenants:
        ok(tenants.dispatch("tenant.archive", name="acme"))
    with Session("acme") as archived:
        assert in_step(archived, **{f"_{a}": ["Orders"]}) == [False]
        said = as_(archived, "writer", "artifacts.mention", texts={a: ["Orders"]})
        assert said.status is Status.FAILED


def test_many_names_and_many_texts_are_quick(s):
    ids = [doc(s, f"Document {i}") for i in range(20)]
    many = {id_: [f"nothing {n}#a#b|c" for n in range(1000)] + ["Document 3"] for id_ in ids}
    began = time.perf_counter()
    assert ok(as_(s, "writer", "artifacts.mention", texts=many))["added"] == 19
    assert time.perf_counter() - began < 10  # 0.7 s


@pytest.mark.parametrize("version", [3, 4, 5, 6, 7, 8, 9, 10])
def test_a_catalog_made_before_takes_its_links_and_names_along(home, version):
    """3: before artifacts could share a name; 4: before the names they had were kept; 5: before
    a link said which revision of its target it means; 6: before what is typed was kept; 7: before
    the search index found a word without its marks; 8: before how a screen was left was kept; 9:
    before two changes of one moment were told apart; 10: before a page was pinned."""

    class Before(ArtifactCatalog):
        MIGRATIONS = MIGRATIONS[:version]

    with Before(home / "tenants" / "acme" / "catalogs" / "artifacts.sqlite") as old:
        for id_, name in (("01A", "Source"), ("01B", "Orders")):
            old.execute(
                "INSERT INTO artifacts (id, type, module, name, name_key, created_at, updated_at) "
                "VALUES (?, 'document', 'writer', ?, ?, '2026-12-01', '2026-12-01')",
                (id_, name, name.lower()),
            )
    with Session("acme") as s:
        assert mention(s, "01A", "Orders") == {"added": 1, "removed": 0}
        ok(as_(s, "writer", "artifacts.rename", id="01B", name="Sales"))
        assert named(s, "01A", "Orders") == "01B"
        err(
            as_(s, "writer", "artifacts.register", type="document", name="sales"), "ARTIFACT_EXISTS"
        )
        ok(s.dispatch("artifacts.draft", save="artifacts.describe", of="", texts={"text": "x"}))
        ok(s.dispatch("artifacts.keep_screen", screen="runs", changed={"status": "failed"}))
    assert len(MIGRATIONS) == 11
