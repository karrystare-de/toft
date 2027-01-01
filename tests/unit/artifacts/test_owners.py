"""An artifact's fields, and the operations only its module may run: register, rename,
remove and set_classification (ticket 13, criteria 1 and 2)."""

from __future__ import annotations

import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest

from toft.artifacts.catalog import ArtifactCatalog
from toft.core import catalog as core_catalog
from toft.testing import act_before, clock_at

from .conftest import as_, catalog_bytes, err, ok, reg

ULID = re.compile(r"[0-9A-HJKMNP-TV-Z]{26}")
NOW = datetime(2031, 5, 6, 9, tzinfo=UTC)


def test_an_artifact_has_every_field_the_design_names(s):
    a = reg(
        s, "q3", "note", description="Quarter", classification="internal",
        tags=["oracle/performance", "q3"], stage="captured", unsorted=True,
    )  # fmt: skip
    got = ok(s.dispatch("artifacts.get", id=a))
    assert ULID.fullmatch(got["id"])
    assert {k: got[k] for k in ("type", "module", "name", "made_in", "description")} == {
        "type": "note",
        "module": "maker",
        "name": "q3",
        "made_in": "main",
        "description": "Quarter",
    }
    assert got["tags"] == ["oracle/performance", "q3"]  # a nested tag is one tag
    assert (got["classification"], got["status"], got["superseded_by"]) == (
        "internal",
        "active",
        None,
    )
    assert (got["stage"], got["unsorted"]) == ("captured", True)
    assert got["created_at"] and got["updated_at"] >= got["created_at"]
    plain = ok(s.dispatch("artifacts.get", id=reg(s, "q4")))
    assert (plain["stage"], plain["unsorted"], plain["tags"]) == (None, False, [])


def test_made_in_is_main_or_a_project_scope(s):
    ok(s.dispatch("storage.create", scope="apps/billing", kind="project"))
    ok(s.dispatch("storage.create", scope="notes"))
    a = reg(s, "invoice-model", made_in="apps/billing")
    assert ok(s.dispatch("artifacts.get", id=a))["made_in"] == "apps/billing"
    e = err(as_(s, "maker", "artifacts.register", type="report", name="x", made_in="notes"),
            "INVALID_PARAMS")  # fmt: skip
    assert "project" in e.message and "toft storage list --kind project" in e.hint
    err(as_(s, "maker", "artifacts.register", type="report", name="x", made_in="nowhere"),
        "SCOPE_NOT_FOUND")  # fmt: skip


def test_a_link_has_an_id_source_type_target_time_and_who_wrote_it(s):
    a, b = reg(s, "a"), reg(s, "b")
    mine = ok(s.dispatch("artifacts.link", source=a, type="supports", target=b))
    theirs = ok(as_(s, "other", "artifacts.link", source=b, type="explains", target=a))
    links = ok(s.dispatch("artifacts.related", id=a))["links"]
    by_type = {x["type"]: x for x in links}
    assert by_type["supports"]["link_id"] == mine["link_id"]
    assert by_type["supports"]["written_by"] == "owner"  # the owner wrote it
    assert by_type["explains"]["written_by"] == "other"  # a module wrote it
    assert by_type["explains"]["link_id"] == theirs["link_id"]
    assert all(x["created_at"] for x in links)


def test_owner_only_operations_are_refused_for_anyone_but_its_module(s):
    e = err(s.dispatch("artifacts.register", type="report", name="q3"), "NOT_OWNER")
    assert "module" in e.hint
    a = reg(s, "q3")
    for op, args in (
        ("artifacts.rename", {"id": a, "name": "q4"}),
        ("artifacts.remove", {"id": a}),
        ("artifacts.set_classification", {"id": a, "level": "public"}),
        ("artifacts.update", {"id": a, "kind": "design"}),
        ("artifacts.touch", {"ids": [a]}),
    ):
        err(s.dispatch(op, **args), "NOT_OWNER")  # the owner, at the top level
        e = err(as_(s, "other", op, **args), "NOT_OWNER")  # another module
        assert "maker" in e.message
    ok(as_(s, "maker", "artifacts.rename", id=a, name="q4"))
    ok(as_(s, "maker", "artifacts.set_classification", id=a, level="confidential"))
    got = ok(s.dispatch("artifacts.get", id=a))
    assert (got["name"], got["classification"]) == ("q4", "confidential")


def test_a_module_says_that_what_its_artifact_stands_for_changed(s):
    """A document's text is in its module's catalog: a new version of it is the newest change."""
    a, b = reg(s, "a", kind="note"), reg(s, "b")
    first = lambda: ok(s.dispatch("artifacts.find", limit=1))["artifacts"][0]["name"]  # noqa: E731
    assert first() == "b"
    assert ok(as_(s, "maker", "artifacts.update", id=a)) == {"id": a, "kind": "note"}
    assert first() == "a"
    assert ok(as_(s, "maker", "artifacts.update", id=b, kind="design"))["kind"] == "design"
    assert first() == "b"
    assert ok(s.dispatch("artifacts.get", id=b))["kind"] == "design"


def test_one_whose_making_stopped_gets_what_it_would_have_been_made_with(s):
    """At once, and back again unless something changed it since, in the same moment too."""
    a = reg(s, "a", "note", kind="note", tags=["old"], description="Before", stage="captured")
    seen = lambda: [  # noqa: E731
        ok(s.dispatch("artifacts.get", id=a))[name]
        for name in ("kind", "stage", "tags", "description", "unsorted")
    ]
    before = seen()
    asked = {"kind": "idea", "stage": None, "tags": ["new, x"], "description": "Now",
             "unsorted": True}  # fmt: skip
    done = ok(as_(s, "maker", "artifacts.update", id=a, made_as=asked))
    assert seen() == ["idea", None, ["new", "x"], "Now", True] != before
    ok(as_(s, "maker", "artifacts.update", id=a, made_as=done["was"], last=done["at"]))
    assert seen() == before
    with clock_at(NOW):
        done = ok(as_(s, "maker", "artifacts.update", id=a, made_as={"kind": "idea"}))
        ok(s.dispatch("artifacts.tag", id=a, tags=["mine"]))
        ok(as_(s, "maker", "artifacts.update", id=a, made_as=done["was"], last=done["at"]))
    assert seen()[:3] == ["idea", "captured", ["old", "mine"]]


def test_a_module_says_so_of_several_at_once_or_of_none(s):
    a, b, c = reg(s, "a", kind="note"), reg(s, "b"), reg(s, "c")
    names = lambda: [r["name"] for r in ok(s.dispatch("artifacts.find"))["artifacts"]]  # noqa: E731
    told = ok(as_(s, "maker", "artifacts.touch", ids=[a, b, a]))
    assert told["touched"] == 2 and sorted(told["marks"]) == sorted([a, b])
    assert sorted(names()[:2]) == ["a", "b"] and names()[2] == "c"
    assert ok(s.dispatch("artifacts.get", id=a))["kind"] == "note"
    ok(as_(s, "maker", "artifacts.touch", ids=[c]))
    gone = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
    err(as_(s, "maker", "artifacts.touch", ids=[a, gone]), "ARTIFACT_NOT_FOUND")
    assert names()[0] == "c"


@pytest.fixture
def still():
    """Whatever the test does, it does in one moment: what tells two changes apart is no time."""
    with clock_at(NOW):
        yield


def test_a_change_that_is_taken_back_leaves_the_time_of_the_one_before(s, still):
    """So what an earlier change made is as that left it, by `artifacts.marks` too: unless
    something else changed it since."""
    a = reg(s, "a")
    marks = lambda: ok(as_(s, "maker", "artifacts.marks", ids=[a]))["artifacts"]  # noqa: E731
    was = marks()
    times = ok(as_(s, "maker", "artifacts.touch", ids=[a]))["marks"]
    renamed = ok(as_(s, "maker", "artifacts.rename", id=a, name="b"))["marks"]
    assert times[a][1] == renamed[0] and marks() != was
    ok(as_(s, "maker", "artifacts.rename", id=a, name="a", takes_back=renamed))
    ok(as_(s, "maker", "artifacts.touch", ids=[a], takes_back=times))
    assert marks() == was


OVER_IT = {
    "touch": {"ids": ["{a}"]},
    "rename": {"id": "{a}", "name": "b"},
    "set_kinds": {"kinds": {"{a}": {"was": {"kind": None, "stage": None},
                                    "now": {"kind": None, "stage": None}}}},
}  # fmt: skip


@pytest.mark.parametrize("what", OVER_IT)
def test_a_change_since_keeps_its_time_when_the_one_before_it_is_taken_back(s, still, what):
    """Also one of the same millisecond: what was made before both is not as it was."""
    a = reg(s, "a")
    marks = lambda: ok(as_(s, "maker", "artifacts.marks", ids=[a]))["artifacts"]  # noqa: E731
    given = json.loads(json.dumps(OVER_IT[what]).replace("{a}", a))
    was = marks()
    times = ok(as_(s, "maker", f"artifacts.{what}", **given))["marks"]
    ok(s.dispatch("artifacts.tag", id=a, tags=["mine"]))
    ok(as_(s, "maker", f"artifacts.{what}", **given, takes_back=times))
    assert marks() != was


TOUCHED = {
    "a tag": ("artifacts.tag", {"id": "{a}", "tags": ["star"]}),
    "a description": ("artifacts.describe", {"id": "{a}", "text": "Words"}),
    "a stage": ("artifacts.set_stage", {"id": "{a}", "stage": "captured"}),
    "a status": ("artifacts.set_status", {"id": "{a}", "status": "archived"}),
    "sorted": ("artifacts.sort", {"id": "{a}"}),
    "a link": ("artifacts.link", {"source": "{a}", "type": "used_by", "target": "{b}"}),
    "a link to it": ("artifacts.link", {"source": "{b}", "type": "used_by", "target": "{a}"}),
    "a link less": ("artifacts.unlink", {"link_id": "{link}"}),
    "a pin": ("artifacts.views", {"action": "pin", "id": "{a}"}),
}


@pytest.mark.parametrize("by", TOUCHED)
def test_a_module_can_tell_that_anyone_did_anything_to_its_artifact(s, still, by):
    a, b = reg(s, "a", unsorted=True), reg(s, "b")
    link = ok(s.dispatch("artifacts.link", source=a, type="related_to", target=b))["link_id"]
    marks = lambda: ok(s.dispatch("artifacts.marks", ids=[a, "gone"]))["artifacts"]  # noqa: E731
    was = marks()
    assert [(one["id"], one["links"], one["pinned"]) for one in was] == [(a, [link], False)]
    ok(s.dispatch("artifacts.visit", page=f"artifacts/{a}"))
    ok(s.dispatch("artifacts.get", id=a))
    ok(s.dispatch("artifacts.tag", id=b, tags=["star"]))
    assert marks() == was  # it was looked at, and another one changed
    operation, given = TOUCHED[by]
    ids = {"a": a, "b": b, "link": link}
    given = {k: v.format(**ids) if isinstance(v, str) else v for k, v in given.items()}
    ok(s.dispatch(operation, **given))
    assert marks() != was


def test_a_module_registers_only_its_own_types(s):
    e = err(as_(s, "maker", "artifacts.register", type="reprot", name="x"), "INVALID_PARAMS")
    assert "Did you mean `report`?" in e.hint
    e = err(as_(s, "other", "artifacts.register", type="note", name="x"), "INVALID_PARAMS")
    assert "report" in e.hint  # its own types


def test_registering_an_active_name_of_the_type_is_artifact_exists(s):
    a = reg(s, "taken")
    e = err(as_(s, "other", "artifacts.register", type="report", name="taken"), "ARTIFACT_EXISTS")
    assert a in e.hint
    reg(s, "taken", "note")  # another type may have it
    ok(s.dispatch("artifacts.set_status", id=a, status="archived"))
    b = reg(s, "taken")  # an archived one frees the name
    assert b != a
    e = err(as_(s, "maker", "artifacts.rename", id=reg(s, "c"), name="taken"), "ARTIFACT_EXISTS")
    assert b in e.hint


def test_a_dry_run_of_register_refuses_what_register_does_and_registers_nothing(s, home):
    id_ = reg(s, "taken")
    before = catalog_bytes(home)
    said = ok(as_(s, "maker", "artifacts.register", type="report", name=" New ", dry_run=True))
    assert said == {"type": "report", "name": "New", "dry_run": True}
    for bad in (
        {"name": "TAKEN"},
        {"name": ""},
        {"name": "x", "tags": ["a//b"]},
        {"name": "x", "type": "nope"},
        {"name": "x", "description": "x" * 2001},
    ):
        asked = {"type": "report", **bad}
        (dry,) = as_(s, "maker", "artifacts.register", dry_run=True, **asked).errors
        (real,) = as_(s, "maker", "artifacts.register", **asked).errors
        assert (dry.code, dry.message) == (real.code, real.message), bad
    assert catalog_bytes(home) == before
    ok(s.dispatch("artifacts.set_status", id=id_, status="archived"))
    ok(as_(s, "maker", "artifacts.register", type="report", name="taken", dry_run=True))


def test_a_module_may_ask_for_the_active_one_when_the_name_is_taken(s):
    """Two calls that each make the table a write needs register it once, whoever is first."""
    again = {"type": "report", "name": "Q3"}
    made = ok(as_(s, "maker", "artifacts.ensure", type="report", name="q3"))
    a = made["id"]
    assert made["created"] is True
    there = ok(as_(s, "maker", "artifacts.ensure", **again))
    assert (there["id"], there["created"]) == (a, False)
    assert ok(s.dispatch("artifacts.find", type="report"))["artifacts"][0]["name"] == "q3"
    ok(s.dispatch("artifacts.set_status", id=a, status="archived"))
    b = ok(as_(s, "maker", "artifacts.ensure", **again))["id"]
    assert b != a  # an archived one is none
    err(as_(s, "other", "artifacts.ensure", **again), "NOT_OWNER")  # and another module's is not it
    err(s.dispatch("artifacts.ensure", **again), "NOT_OWNER")


def test_a_rename_that_expects_a_name_changes_no_artifact_that_has_another(s):
    a = reg(s, "q3")
    ok(as_(s, "maker", "artifacts.rename", id=a, name="q4", expected="q3"))
    e = err(as_(s, "maker", "artifacts.rename", id=a, name="q5", expected="q3"), "ARTIFACT_RENAMED")
    assert a in e.message and f"toft artifacts get {a}" in e.hint
    assert not {"q3", "q4"} & set(e.message.split())  # a document's is never in run history
    assert ok(s.dispatch("artifacts.get", id=a))["name"] == "q4"
    err(as_(s, "other", "artifacts.rename", id=a, name="q5", expected="q3"), "NOT_OWNER")


def test_a_rename_that_makes_it_active_does_both_or_neither(s):
    a, b = reg(s, "q3"), reg(s, "q4")
    ok(s.dispatch("artifacts.set_stage", id=a, stage="building"))
    ok(as_(s, "maker", "artifacts.set_status", id=a, status="archived", because="gone"))
    before = ok(s.dispatch("artifacts.get", id=a))
    e = err(as_(s, "maker", "artifacts.rename", id=a, name="Q4", active=True), "ARTIFACT_EXISTS")
    assert b in e.hint
    now = ok(s.dispatch("artifacts.get", id=a))
    assert now == before and now["status"] == "archived"
    ok(as_(s, "maker", "artifacts.rename", id=a, name="q5", active=True))
    now = ok(s.dispatch("artifacts.get", id=a))
    assert (now["name"], now["status"], now["stage"]) == ("q5", "active", "building")
    assert now["archived_because"] is None


def test_a_rename_looks_at_the_name_and_changes_it_under_one_lock(s, monkeypatch):
    """So of two renames at once from one name, the second finds the first's."""
    monkeypatch.setattr(core_catalog, "BUSY_TIMEOUT_MS", 50)
    a = reg(s, "q3")

    def another() -> None:
        with ThreadPoolExecutor(1) as thread:  # as another process: this one holds the lock
            args = {"id": a, "name": "q5", "expected": "q3"}
            busy = thread.submit(as_, s, "maker", "artifacts.rename", **args).result()
        err(busy, "CATALOG_BUSY")

    act_before(monkeypatch, ArtifactCatalog, "change", another)
    report = ok(as_(s, "maker", "artifacts.rename", id=a, name="q4", expected="q3"))
    assert (report["from"], report["to"]) == ("q3", "q4")
    assert ok(s.dispatch("artifacts.get", id=a))["name"] == "q4"


def test_only_storage_registers_under_an_id_it_gives(s):
    e = err(as_(s, "maker", "artifacts.register", type="report", name="x", id="01ABC"), "NOT_OWNER")
    assert "storage" in e.message
    e = err(s.dispatch("artifacts.register", type="report", name="x", id="01ABC"),
            "INVALID_PARAMS")  # fmt: skip
    assert "internal" in e.message  # no top-level call passes it


def test_remove_deletes_outgoing_links_and_leaves_incoming_ones_broken(s):
    a, b, c = reg(s, "a"), reg(s, "b"), reg(s, "c")
    ok(s.dispatch("artifacts.link", source=a, type="depends_on", target=b))
    ok(s.dispatch("artifacts.link", source=b, type="references", target=c))
    ok(s.dispatch("artifacts.link", source=b, type="related_to", target=a))
    report = ok(as_(s, "maker", "artifacts.remove", id=b))
    assert (report["removed_links"], report["broken_links"]) == (2, 1)
    assert "toft artifacts doctor --repair" in report["note"]
    err(s.dispatch("artifacts.get", id=b), "ARTIFACT_NOT_FOUND")
    (row,) = ok(s.dispatch("artifacts.related", id=a))["links"]  # b's own link went with it
    assert (row["id"], row["status"], row["direction"]) == (b, "missing", "->")
    assert ok(s.dispatch("artifacts.related", id=c))["links"] == []


# -- from ticket 13's review -------------------------------------------------------------------


def test_made_in_follows_its_project_when_the_project_is_renamed(s):
    ok(s.dispatch("storage.create", scope="apps", kind="project"))
    rp = reg(s, "rp", made_in="apps")
    ok(s.dispatch("storage.rename", scope="apps", new="apps2"))
    assert ok(s.dispatch("artifacts.get", id=rp))["made_in"] == "apps2"


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("Report", "report"),  # one name in any case
        ("REPORT", "Report "),  # and with the space it was given
        (unicodedata.normalize("NFC", "café"), unicodedata.normalize("NFD", "café")),
        ("Straße", "STRASSE"),  # casefolded, not lowered
    ],
)
def test_a_name_is_one_name_in_any_case_or_unicode_form(s, first, second):
    aid = reg(s, first)
    e = err(as_(s, "maker", "artifacts.register", type="report", name=second), "ARTIFACT_EXISTS")
    assert aid in e.hint
    assert ok(s.dispatch("artifacts.get", id=second.strip()))["id"] == aid  # found by it too
    assert ok(s.dispatch("artifacts.get", type="report", name=second))["id"] == aid
    reg(s, second, "note")  # another type may have it


def test_a_name_is_kept_in_nfc(s, home):
    aid = reg(s, unicodedata.normalize("NFD", "café"))
    assert ok(s.dispatch("artifacts.get", id=aid))["name"] == unicodedata.normalize("NFC", "café")
    invisible = as_(s, "maker", "artifacts.register", type="report", name="Re\u200bport")
    err(invisible, "INVALID_PARAMS")  # a character that shows nothing is refused
