"""Screen 14, Templates: what each kind of document starts from, as its pages ask for it. Looking is
no run, a save and the way back are one each, and personal's are read-only in a tenant. Over real
sessions, but for how a call is passed on."""

from __future__ import annotations

from typing import Any

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.session import TenantCommands
from toft_docs.own_templates import TemplatesList

from .conftest import failed
from .test_designs_screen import new, ok, operations, refused

ACME = "/api/levels/acme/"
MINE = "/api/levels/personal/"
FIELDS = {"fields": {"outcome": "kept|dropped"}, "starts": {"outcome": "dropped"}}
WHY = "# {{title}}\n\n## Why\n\nFor {{initiative}}\n"


def save(real, name: str = "decision", level: str = "acme", **given: Any) -> dict[str, Any]:
    given = {"text": WHY, **given}
    return ok(real.post(f"/api/levels/{level}/templates/{name}/save", given))


def listed(real, level: str = "acme") -> dict[str, dict[str, Any]]:
    said = ok(real.get(f"/api/levels/{level}/templates"))
    return {one["name"]: one for one in (*said["templates"], *said["personal"])}


def shown(real, name: str = "decision", query: str = "", level: str = "acme") -> dict[str, Any]:
    return ok(real.get(f"/api/levels/{level}/templates/{name}{query}"))


@pytest.mark.parametrize(
    ("path", "body", "operation", "params"),
    [
        (
            "save",
            {"text": "none", "after": 2, "drop": ["outcome"], **FIELDS},
            "docs.template_save",
            {"text": "none", "after": 2, "drop": ["outcome"], **FIELDS},
        ),
        ("save", {"from_version": 1}, "docs.template_save", {"from_version": 1}),
        ("reset", {"after": 2}, "docs.template_reset", {"after": 2}),
    ],
)
def test_a_change_is_passed_on_as_it_is_typed(start, path, body, operation, params):
    up = start()
    assert up.browser.post(f"{ACME}templates/data-pipeline/{path}", body).status == 200
    assert up.session("acme").dispatched == [(operation, {"template": "data-pipeline", **params})]


def test_personals_that_cannot_be_read_leave_the_tenants_own_with_a_warning(real, monkeypatch):
    save(real)
    ok_ = TemplatesList.on_handle

    def outdated(self, request):
        if request.params.level == "personal":
            raise HandlerError(ErrorCategory.CONFLICT, "CATALOG_OUTDATED", "it is old", "Do this.")
        return ok_(self, request)

    monkeypatch.setattr(TemplatesList, "on_handle", outdated)
    said = real.get(f"{ACME}templates").json()
    assert [one["code"] for one in said["warnings"]] == ["CATALOG_OUTDATED"]
    assert said["personal"] == []
    assert {one["name"]: one["own"] for one in said["templates"]}["decision"] is True


def test_a_refused_change_says_why_with_its_hint(start):
    refusal = failed("docs.template_save", "FILL_IN_UNKNOWN", ErrorCategory.INVALID_INPUT)
    up = start({"docs.template_save": refusal})
    said = up.browser.post(f"{ACME}templates/decision/save", {"text": "x"}).json()["error"]
    assert (said["code"], said["hint"]) == ("FILL_IN_UNKNOWN", "Do this.")


def test_each_kind_shows_what_a_new_one_starts_with_the_ones_made_most_first(real):
    for title in ("One", "Two"):
        ok(real.post(f"{ACME}documents/new", {"title": title, "kind": "decision"}))
    new(real, "Lake", template="data model")
    new(real, "Flow")
    ok(real.post(f"{MINE}documents/new", {"title": "Mine", "kind": "concept"}))
    rows = listed(real)
    assert next(iter(rows)) == "decision" and len(rows) == 19
    assert {name: one["documents"] for name, one in rows.items() if one["documents"]} == {
        "decision": 2, "data model": 1, "system": 1,
    }  # fmt: skip
    save(real, **FIELDS)
    one = listed(real)["decision"]
    assert (one["own"], one["version"], one["documents"]) == (True, 1, 2)
    assert [each["title"] for each in one["sections"]] == ["Why"]
    assert [each["name"] for each in one["fields"]] == ["status", "outcome"]
    assert one["fill_ins"] == ["title", "initiative"]
    assert "text" not in one  # up to 19 texts that no list shows


def test_one_shows_its_text_its_versions_and_how_many_documents_stay_as_they_are(real):
    ok(real.post(f"{ACME}documents/new", {"title": "One", "kind": "decision"}))
    assert shown(real)["version"] is None and shown(real)["documents"] == 1
    save(real)
    save(real, text="## Second\n")
    one = shown(real)
    assert (one["text"], one["version"], one["latest"]) == ("## Second\n", 2, 2)
    assert shown(real, query="?from_version=1")["text"] == WHY
    assert shown(real, query="?builtin=true")["version"] is None
    versions = ok(real.get(f"{ACME}templates/decision/versions"))["versions"]
    assert [(each["version"], each["in_use"]) for each in versions] == [(2, True), (1, False)]
    assert ok(real.get(f"{ACME}documents?title=One"))["documents"][0]["version"] == 1


def test_loading_the_screens_is_no_run_and_a_save_and_its_undo_are_one_each(real):
    before = operations()
    for target in ("templates", "templates/counts", "templates/decision",
                   "templates/decision/versions", "templates/personal:decision"):  # fmt: skip
        ok(real.get(ACME + target))
    assert operations() == before
    saved = save(real)
    assert [one for one in operations() if one.startswith("docs.")] == ["docs.template_save"]
    ok(real.post(f"{ACME}changes/{saved['undo']}/undo", {}))
    assert shown(real)["own"] is False
    save(real)
    back = ok(real.post(f"{ACME}templates/decision/reset", {"after": 2}))
    assert shown(real)["own"] is False
    ok(real.post(f"{ACME}changes/{back['undo']}/undo", {}))
    assert shown(real)["text"] == WHY


def typed(real, text: str, was: str = "0", *, number: int = 1, name: str = "decision") -> Any:
    given = {
        "texts": {"text": text}, "was": {"after": was}, "writer": "w1", "number": number,
    }  # fmt: skip
    return ok(real.post(f"{ACME}drafts/docs.template_save:{name}/draft", given))


def test_what_is_typed_is_marked_in_the_list_and_a_save_takes_it_along(real):
    typed(real, "## Half")
    assert {name for name, one in listed(real).items() if one["draft"]} == {"decision"}
    draft = {"of": "decision", "texts": {"text": "## Whole"}, "was": {"after": "0"}}
    save(real, text="## Whole", after=0, draft=draft | {"writer": "w1", "number": 2})
    assert not listed(real)["decision"]["draft"]
    assert shown(real)["text"] == "## Whole"


def test_two_pages_never_replace_each_other_s_template(real):
    save(real, after=0)
    refused(
        real.post(f"{ACME}templates/decision/save", {"text": "## B\n", "after": 0}),
        "TEMPLATE_CHANGED",
    )
    assert shown(real)["text"] == WHY


def test_an_unknown_fill_in_is_refused_with_those_there_are(real):
    reply = real.post(f"{ACME}templates/decision/save", {"text": "{{titel}}"})
    refused(reply, "FILL_IN_UNKNOWN")
    assert "title" in reply.error["hint"] and "initiative" in reply.error["hint"]


def test_personals_own_are_shown_in_a_tenant_and_taken_with_use_here(real):
    ids = save(real, level="personal")["id"]
    rows = listed(real)
    assert len(rows) == 20
    mine = rows["personal:decision"]
    assert (mine["read_only"], mine["here"]) == (True, None)
    assert mine["id"] == f"personal:{ids}"
    refused(
        real.post(f"{ACME}templates/personal:decision/save", {"text": "x"}), "PERSONAL_READ_ONLY"
    )
    refused(real.post(f"{ACME}templates/personal:decision/reset", {}), "PERSONAL_READ_ONLY")
    copy = ok(real.post(f"{ACME}use", {"of": mine["id"]}))
    assert copy["name"] == "decision template"
    assert shown(real)["text"] == WHY
    assert listed(real)["personal:decision"]["here"] == {"version": 1, "is_copy": True}
    save(real, text="## Another\n")
    page = shown(real, "personal:decision")
    assert (page["text"], page["read_only"], page["here"]["is_copy"]) == (WHY, True, True)
    # it has one of its own by now, and nothing takes that one's place unasked
    refused(real.post(f"{ACME}use", {"of": mine["id"]}), "USE_NAME_TAKEN")
    assert shown(real)["text"] == "## Another\n"
    assert ok(real.get(f"{MINE}templates"))["personal"] == []


def test_one_of_the_tenants_own_that_is_no_copy_is_said_to_be_none(real):
    save(real, level="personal")
    save(real, text="## Ours\n")
    assert listed(real)["personal:decision"]["here"] == {"version": 1, "is_copy": False}


def test_an_archived_tenants_templates_are_read_and_not_changed(real):
    save(real)
    with TenantCommands() as commands:
        commands.dispatch("tenant.archive", name="acme").raise_for_error()
    assert shown(real)["read_only"] is True
    refused(real.post(f"{ACME}templates/decision/save", {"text": "x"}), "TENANT_ARCHIVED")
    refused(real.post(f"{ACME}templates/decision/reset", {}), "TENANT_ARCHIVED")


def test_global_is_told_how_many_are_a_levels_own_and_nothing_else(real):
    save(real, text="## Marker\n")
    reply = real.get(f"{ACME}templates/counts")
    assert ok(reply)["own"] == 1 and "Marker" not in reply.text
    assert ok(real.get(f"{MINE}templates/counts"))["own"] == 0


def test_one_there_is_not_is_said_with_those_there_are(real):
    refused(real.get(f"{ACME}templates/decisoin"), "TEMPLATE_UNKNOWN")
