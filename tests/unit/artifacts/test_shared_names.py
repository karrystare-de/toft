"""A type whose active artifacts may share a name (`ModuleSpec.shared_names`): a task that
repeats has one title each week. Each keeps its own id, and what names one by a name that
several have says so."""

from __future__ import annotations

from pathlib import Path

from toft.artifacts.catalog import MIGRATIONS, ArtifactCatalog
from toft.session import Session

from .conftest import as_, err, ok, reg


def test_active_ones_of_the_type_may_have_one_name(s):
    first, second = reg(s, "weekly look", "entry"), reg(s, "Weekly look", "entry")
    assert first != second
    third = reg(s, "monthly look", "entry")
    ok(as_(s, "maker", "artifacts.rename", id=third, name="weekly look"))
    found = ok(s.dispatch("artifacts.find", type="entry", name="weekly look", exact=True))
    assert {r["id"] for r in found["artifacts"]} == {first, second, third}
    ok(s.dispatch("artifacts.set_status", id=first, status="archived"))
    ok(s.dispatch("artifacts.set_status", id=first, status="active"))  # its name was not taken


def test_several_are_registered_at_once_all_or_none(s):
    def all_(*names: str, who: str = "maker", type_: str = "entry"):
        return as_(s, who, "artifacts.register_all", type=type_, names=list(names))

    made = ok(all_("weekly look", "weekly look", "monthly look"))
    assert made["count"] == len(set(made["ids"])) == 3
    one = ok(s.dispatch("artifacts.get", id=made["ids"][2]))
    alone = ok(s.dispatch("artifacts.get", id=reg(s, "alone", "entry")))
    given = ("id", "name", "created_at", "updated_at")
    assert one["name"] == "monthly look"
    assert {k: v for k, v in one.items() if k not in given} == {
        k: v for k, v in alone.items() if k not in given
    }
    err(all_("good", "two\nlines"), "INVALID_PARAMS")
    assert len(ok(s.dispatch("artifacts.find", type="entry"))["artifacts"]) == 4
    err(all_("a", type_="report"), "INVALID_PARAMS")  # one of these has its name alone
    err(s.dispatch("artifacts.register_all", type="entry", names=["a"]), "NOT_OWNER")


def test_several_are_removed_at_once_all_or_none(s):
    mine = [reg(s, f"one {n}", "entry") for n in range(3)]
    ok(s.dispatch("artifacts.link", source=mine[0], type="related_to", target=mine[2]))
    theirs = reg(s, "a report", "report")
    err(as_(s, "writer", "artifacts.remove_all", ids=mine[:2]), "NOT_OWNER")
    err(s.dispatch("artifacts.remove_all", ids=mine[:2]), "NOT_OWNER")
    assert len(ok(s.dispatch("artifacts.find"))["artifacts"]) == 4
    gone = ok(as_(s, "maker", "artifacts.remove_all", ids=[*mine[:2], mine[0], "0" * 26]))
    assert gone["removed"] == 2
    left = ok(s.dispatch("artifacts.find"))["artifacts"]
    assert {one["id"] for one in left} == {mine[2], theirs}
    assert ok(s.dispatch("artifacts.linked", ids=[mine[2]]))["links"] == []


def test_every_other_type_still_has_a_name_once(s):
    reg(s, "weekly look", "entry")
    held = reg(s, "weekly look", "report")
    e = err(as_(s, "maker", "artifacts.register", type="report", name="weekly look"),
            "ARTIFACT_EXISTS")  # fmt: skip
    assert held in e.hint


def test_none_of_the_type_is_the_one_to_give_for_a_name(s):
    e = err(as_(s, "maker", "artifacts.ensure", type="entry", name="weekly look"), "INVALID_PARAMS")
    assert "artifacts.register" in e.hint
    assert ok(s.dispatch("artifacts.find", type="entry"))["artifacts"] == []


def test_a_name_several_have_names_none_of_them(s):
    first, second = reg(s, "weekly look", "entry"), reg(s, "weekly look", "entry")
    for asked in ({"type": "entry", "name": "weekly look"}, {"id": "weekly look"}):
        e = err(s.dispatch("artifacts.get", **asked), "ARTIFACT_ID_AMBIGUOUS")
        assert first in e.hint and second in e.hint
        assert "--type" not in e.hint  # which would not tell them apart
    ok(s.dispatch("artifacts.set_status", id=first, status="archived"))
    assert ok(s.dispatch("artifacts.get", type="entry", name="weekly look"))["id"] == second


def test_a_name_of_two_types_that_are_each_its_only_one_is_the_newest_s(s):
    reg(s, "weekly look", "report")
    newest = reg(s, "weekly look", "note")
    assert ok(s.dispatch("artifacts.get", name="weekly look"))["id"] == newest


def test_a_name_is_listed_once_for_completion(s):
    reg(s, "weekly look", "entry")
    reg(s, "weekly look", "entry")
    reg(s, "weekly look", "report")
    names = ok(s.dispatch("artifacts.names"))["artifacts"]
    assert sorted((n["name"], n["type"]) for n in names if n["name"] == "weekly look") == [
        ("weekly look", "entry"), ("weekly look", "report"),
    ]  # fmt: skip


def test_whether_a_name_is_shared_is_no_column_a_person_sees(s):
    entry = reg(s, "weekly look", "entry")
    assert "shared_name" not in ok(s.dispatch("artifacts.get", id=entry))
    err(s.dispatch("artifacts.find", sort="shared_name"), "INVALID_PARAMS")


class Ticket47(ArtifactCatalog):
    """The artifacts catalog as ticket 47 left it: its first three migrations."""

    MIGRATIONS = MIGRATIONS[:3]


def test_a_catalog_ticket_47_made_keeps_its_names_apart(home: Path):
    with Ticket47(home / "tenants" / "acme" / "catalogs" / "artifacts.sqlite") as old:
        old.execute(
            "INSERT INTO artifacts (id, type, module, name, name_key, created_at, updated_at) "
            "VALUES ('01OLD', 'report', 'maker', 'ledger', 'ledger', '2026-12-01', '2026-12-01')"
        )
    with Session("acme") as s:
        e = err(as_(s, "maker", "artifacts.register", type="report", name="ledger"),
                "ARTIFACT_EXISTS")  # fmt: skip
        assert "01OLD" in e.hint
        reg(s, "weekly look", "entry")
        reg(s, "weekly look", "entry")
