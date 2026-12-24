"""Screens 16, 17 and 18: the Design library, a new design, and what a design has beside its text,
as their pages ask for them (ticket 62): loading them is no run, each tick and each baseline is
one, and personal's designs are read-only in a tenant."""

from __future__ import annotations

from typing import Any

import pytest

from toft.core.errors import ErrorCategory
from toft.session import Session, TenantCommands

from .conftest import failed

ACME = "/api/levels/acme/"
D = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"


@pytest.mark.parametrize(
    ("target", "operation", "params"),
    [
        ("designs", "docs.design_list", {"limit": 50}),
        (
            "designs?stages=designed,building&project=orders-extract&level=tenant&title=q"
            "&sort=checklist&limit=100",
            "docs.design_list",
            {"stages": ["designed", "building"], "project": "orders-extract", "level": "tenant",
             "title": "q", "sort": "checklist", "limit": 100},
        ),
        ("designs?implemented=no", "docs.design_list", {"implemented": "no", "limit": 50}),
        ("designs/counts", "docs.design_list", {"level": "tenant", "limit": 1}),
        ("designs/templates", "docs.templates", {}),
        (f"designs/{D}", "docs.design_show", {"doc": D}),
    ],
)  # fmt: skip
def test_what_the_pages_read_is_dispatched_with_recording_off(start, target, operation, params):
    up = start()
    assert up.browser.get(ACME + target).status == 200
    assert up.session("acme").calls == [("read", operation, params)]


@pytest.mark.parametrize(
    ("target", "body", "operation", "params"),
    [
        (f"designs/{D}/baseline", {"to_version": 3}, "docs.design_baseline", {"to_version": 3}),
        (f"designs/{D}/baseline", {"clear": True}, "docs.design_baseline", {"clear": True}),
        (f"designs/{D}/tick", {"line": 2}, "docs.design_tick", {"line": 2}),
        (f"designs/{D}/tick", {"line": 2, "off": True}, "docs.design_tick",
         {"line": 2, "off": True}),
        (f"designs/{D}/lines/add", {"text": "null", "topic": "Security"},
         "docs.design_add_line", {"text": "null", "topic": "Security"}),
        (f"designs/{D}/lines/remove", {"line": 13}, "docs.design_remove_line", {"line": 13}),
    ],
)  # fmt: skip
def test_what_changes_a_design_is_a_dispatch(start, target, body, operation, params):
    up = start()
    assert up.browser.post(ACME + target, body).status == 200
    assert up.session("acme").calls == [("dispatch", operation, {"doc": D, **params})]


def test_a_design_is_made_as_any_document_from_a_template_and_an_idea(start):
    up = start()
    given = {"title": "Extract", "template": "data pipeline", "derived_from": D}
    assert up.browser.post(ACME + "documents/new", given).status == 200
    assert up.session("acme").calls == [("dispatch", "docs.new", given)]


def test_a_refused_change_says_why_with_its_hint(start):
    refusal = failed("docs.design_tick", "LINE_NOT_FOUND", ErrorCategory.NOT_FOUND)
    up = start({"docs.design_tick": refusal})
    said = up.browser.post(f"{ACME}designs/{D}/tick", {"line": 99}).json()["error"]
    assert (said["code"], said["hint"]) == ("LINE_NOT_FOUND", "Do this.")


def test_no_other_name_is_taken(start):
    up = start()
    for target in ("designs?project_id=1", f"designs/{D}?line=1"):
        assert up.browser.get(ACME + target).json()["error"]["code"] == "INVALID_REQUEST"
    said = up.browser.post(f"{ACME}designs/{D}/tick", {"line": 1, "by": "me"}).json()["error"]
    assert said["code"] == "INVALID_REQUEST"


def test_the_undo_of_a_tick_is_that_of_docs(start):
    run = "01JF3ZK8Q2N4V6W8Y0A2C4E6G9"
    up = start({"runs.show": {"operation": "docs.design_tick"}})
    assert up.browser.post(f"{ACME}changes/{run}/undo", {}).status == 200
    assert up.session("acme").calls[-1] == ("dispatch", "docs.undo", {"run_id": run})


# -- with real sessions ----------------------------------------------------------------------------


def ok(reply) -> dict[str, Any]:
    assert reply.status == 200, reply.text
    return reply.json()


def refused(reply, code: str) -> None:
    assert reply.status != 200 and reply.error["code"] == code, reply.text
    assert reply.error["hint"]


def new(real, title: str = "Extract", level: str = "acme", **fields: Any) -> str:
    given = {"title": title, "template": "system", **fields}
    return ok(real.post(f"/api/levels/{level}/documents/new", given))["id"]


def operations(level: str = "acme") -> list[str]:
    with Session(level, record=False, runs=False) as s:
        rows = s.dispatch("runs.list", all=True, limit=1000).report["runs"]
        return [one["operation"] for one in rows]


def test_loading_the_three_screens_is_no_run_and_each_change_is_one(real):
    made = new(real)
    before = operations()
    for target in ("designs", "designs/counts", "designs/templates", f"designs/{made}",
                   f"documents/{made}", "documents/words"):  # fmt: skip
        ok(real.get(ACME + target))
    assert operations() == before
    ticked = ok(real.post(f"{ACME}designs/{made}/tick", {"line": 1}))
    marked = ok(real.post(f"{ACME}designs/{made}/baseline", {}))
    said = ok(real.get(f"{ACME}designs/{made}"))
    assert (said["baseline"], said["ticked"]) == (1, 1)
    changed = [one for one in operations() if one.startswith("docs.design")]
    assert changed == ["docs.design_baseline", "docs.design_tick"]
    for change in (marked, ticked):
        ok(real.post(f"{ACME}changes/{change['undo']}/undo", {}))
    said = ok(real.get(f"{ACME}designs/{made}"))
    assert (said["baseline"], said["ticked"]) == (None, 0)


@pytest.mark.parametrize("words", ["none", "null", "@last", "-", "a, b", "<b>x</b>"])
def test_a_line_is_the_words_that_were_typed(real, words):
    made = new(real)
    ok(real.post(f"{ACME}designs/{made}/lines/add", {"text": words, "topic": words}))
    last = ok(real.get(f"{ACME}designs/{made}"))["checklist"][-1]
    assert (last["text"], last["topic"], last["own"]) == (words, words, True)
    ok(real.post(f"{ACME}designs/{made}/lines/remove", {"line": last["line"]}))
    assert last["line"] not in {
        one["line"] for one in ok(real.get(f"{ACME}designs/{made}"))["checklist"]
    }


def test_personals_designs_are_read_only_in_a_tenant(real):
    new(real, "Backoff", "personal")
    (row,) = ok(real.get(f"{ACME}designs"))["designs"]
    at = f"{ACME}designs/{row['id']}"
    said = ok(real.get(at))
    assert row["level"] == "personal" and said["read_only"] and said["lines"] == row["lines"]
    for change, body in (
        ("baseline", {}),
        ("tick", {"line": 1}),
        ("lines/add", {"text": "x"}),
        ("lines/remove", {"line": 1}),
    ):
        refused(real.post(f"{at}/{change}", body), "PERSONAL_READ_ONLY")
    assert ok(real.get(at)) == said


def test_an_archived_tenants_designs_are_read_and_not_changed(real):
    made = new(real)
    with TenantCommands() as commands:
        commands.dispatch("tenant.archive", name="acme").raise_for_error()
    assert ok(real.get(f"{ACME}designs"))["found"] == 1
    refused(real.post(f"{ACME}designs/{made}/tick", {"line": 1}), "TENANT_ARCHIVED")


def test_global_is_told_of_no_design_by_name_and_of_no_other_level(real):
    new(real, "Marker of acme")
    new(real, "Marker of mine", "personal")
    for level in ("acme", "personal"):
        reply = real.get(f"/api/levels/{level}/designs/counts")
        assert ok(reply)["found"] == 1 and "Marker" not in reply.text
    assert ok(real.get("/api/levels/beta/designs/counts"))["found"] == 0
    assert "of acme" not in real.get("/api/levels/beta/designs").text
