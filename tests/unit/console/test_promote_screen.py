"""Screen 31's server part: what the owner wrote in a tenant, the dry run with its findings, and the
copies in personal, all of it over real sessions."""

from __future__ import annotations

import json
import time
import urllib.parse
from collections.abc import Iterator
from typing import Any

import pytest

from toft.console.screens import promote as screen
from toft.contracts import ExecutionResult
from toft.testing import inline_session, ok

from ..tenants.test_history import runs
from .conftest import START_S, over_own_sessions
from .test_tenants_screen import refused, said

ACME, PERSONAL = ("/api/levels/acme", "/api/levels/personal")
PASSWORD = "Vq9" + "-tern-" + "Lx27"  # made up here


@pytest.fixture
def wrote(acme_and_beta: None) -> dict[str, str]:
    """What acme's owner wrote, by name: its id."""
    ids = {}
    with inline_session("acme") as s:
        saved = s.dispatch("query.save", name="orders", sql="SELECT 1", engine="sqlite")
        ids["orders"] = ok(saved).report["id"]
        text = f"😀 Ask Acme.\npassword: {PASSWORD}\n"
        rules = {"title": "Order rules", "kind": "design", "description": "How they are kept"}
        ids["Order rules"] = ok(s.dispatch("docs.new", text=text, **rules)).report["id"]
        ok(s.dispatch("storage.create", scope="raw", kind="folder"))
    return ids


@pytest.fixture
def browser(wrote: dict[str, str]) -> Iterator[Any]:
    with over_own_sessions() as one:
        yield one


def asked(browser: Any, what: str, items: list[str], once: str = "a", **copies: Any) -> Any:
    """How the call that the page starts ended."""
    body = {"items": items, "copies": copies, "once": once}
    id_ = said(browser.post(f"{ACME}/promote/{what}", body))["started"]
    by = time.monotonic() + START_S
    while not (call := said(browser.get(f"{ACME}/promote/calls/{id_}")))["ended"]:
        assert time.monotonic() < by
        time.sleep(0.02)
    return call


# -- the list -----------------------------------------------------------------------------------


def test_the_list_has_what_the_owner_wrote_and_none_of_the_data(browser, wrote):
    said(browser.post(f"{ACME}/settings/words", {"words": ["Contoso", "ORA7"], "base": 0}))
    shown = said(browser.get(f"{ACME}/promote"))
    assert [thing["id"] for thing in shown["things"]] == [wrote["Order rules"], wrote["orders"]]
    first = shown["things"][0]
    assert (first["type"], first["kind"], first["name"], first["description"]) == (
        "document", "design", "Order rules", "How they are kept",
    )  # fmt: skip
    assert first["updated_at"].endswith("+00:00")
    counts = {one["type"]: one["things"] for one in shown["counts"]}
    assert counts == {"document": 1, "query": 1, "pipeline": 0, "preset": 0, "project": 0}
    assert [one["many"] for one in shown["counts"]][:3] == ["documents", "queries", "pipelines"]
    assert shown["words"] == 2 and "Contoso" not in json.dumps(shown)


def test_it_is_filtered_by_text_and_by_type_and_the_counts_say_what_a_type_would_leave(browser):
    def names(**given: str) -> tuple[list[str], int]:
        shown = said(browser.get(f"{ACME}/promote?{urllib.parse.urlencode(given)}"))
        return [t["name"] for t in shown["things"]], sum(c["things"] for c in shown["counts"])

    assert names(type="query") == (["orders"], 2)
    assert names(text="RULES") == (["Order rules"], 1)
    assert names(text="order", limit="1") == (["Order rules"], 2)
    assert names(text="100%") == ([], 0)


def test_loading_the_screen_records_no_run(browser):
    was = [runs(level) for level in ("personal", "acme", "beta")]
    for address in ("promote", "promote/count", "promote/before"):
        said(browser.get(f"{ACME}/{address}"))
        said(browser.get(f"/api/levels/beta/{address}"))
    assert [runs(level) for level in ("personal", "acme", "beta")] == was


# -- the dry run --------------------------------------------------------------------------------


def test_a_dry_run_gives_each_copy_with_its_findings_and_no_credential(browser, wrote):
    call = asked(browser, "scan", [wrote["Order rules"], wrote["orders"]])
    assert (call["errors"], call["copied"], call["made"]) == ([], 0, [])
    assert "runs_made" not in call  # it changed nothing
    rules, orders = call["copies"]
    assert (rules["id"], rules["type"], rules["kind"]) == (
        wrote["Order rules"],
        "document",
        "design",
    )
    assert rules["name"] == rules["original"] == "Order rules"
    assert [part["name"] for part in rules["parts"]] == ["text", "about"]
    text = rules["parts"][0]
    assert text["text"] == "😀 Ask Acme.\npassword: ‹password, covered›\n" and text["findings"] == 2
    assert [(f["kind"], f["line"]) for f in rules["findings"]] == [("tenant", 1), ("credential", 2)]
    # the places are those of a JavaScript string, where the smile is two
    raw = text["text"].encode("utf-16-le")
    cut = [raw[2 * f["start"] : 2 * f["end"]].decode("utf-16-le") for f in rules["findings"]]
    assert cut == ["Acme", "‹password, covered›"]
    assert (orders["count"], orders["findings"], orders["seen"] != rules["seen"]) == (0, [], True)
    assert [warning["code"] for warning in call["warnings"]] == ["NO_PROMOTE_WORDS"]
    assert PASSWORD not in json.dumps(call)
    (run,) = [run for run in runs("acme") if run["run_id"] == call["run_id"]]
    assert (run["operation"], run["opened_by"]) == ("tenant.promote", "console")


def test_the_console_gives_an_answer_once_and_keeps_no_text_of_it(browser, wrote):
    """What the owner wrote, and typed, is in the tenant and in the page: not in the console."""
    body = {"items": [wrote["Order rules"]], "copies": {}, "once": "a"}
    id_ = said(browser.post(f"{ACME}/promote/scan", body))["started"]
    at = f"{ACME}/promote/calls/{id_}"
    by = time.monotonic() + START_S
    while not said(browser.get(at))["ended"]:
        assert time.monotonic() < by
        time.sleep(0.02)
    refused(browser.get(at), 404, "STARTED_NOT_FOUND")
    assert "Order rules" not in held(browser)
    assert said(browser.post(f"{ACME}/promote/scan", body))["started"] == id_  # sent twice


def test_a_page_that_goes_takes_the_answer_with_it(browser, wrote):
    """Whether the call ended before the page went, or ends after it."""
    for n in range(2):
        body = {"items": [wrote["Order rules"]], "copies": {}, "once": f"left {n}"}
        id_ = said(browser.post(f"{ACME}/promote/scan", body))["started"]
        at = f"{ACME}/promote/calls/{id_}"
        by = time.monotonic() + START_S
        while n and "Order rules" not in held(browser):  # it ended
            assert time.monotonic() < by
            time.sleep(0.02)
        said(browser.post(f"{at}/left", {}))
        refused(browser.get(at), 404, "STARTED_NOT_FOUND")
        while len([one for one in runs("acme") if one["finished_at"] and scanned(one)]) <= n:
            assert time.monotonic() < by
            time.sleep(0.02)
        assert "Order rules" not in held(browser)


def test_one_that_a_form_started_leaves_no_text_here_either(browser, wrote):
    """Tools lists the same operation: its answer is given once, or goes as the browser's page
    does."""
    params = {"items": [wrote["Order rules"]], "texts": "yes"}
    by = time.monotonic() + START_S
    for left in (False, True):
        body = {"params": params, "once": f"form {left}"}
        begun = said(browser.post(f"{ACME}/commands/tenant.promote/start", body))
        at = f"{ACME}/started/{begun['started']}"
        if left:
            said(browser.post(f"{at}/left", {}))
        else:
            while not (call := said(browser.get(at)))["ended"]:
                assert time.monotonic() < by
                time.sleep(0.02)
            assert "How they are kept" in str(call["report"]["copies"])
            assert call["run_id"] and call["status"] == "success"
        refused(browser.get(at), 404, "STARTED_NOT_FOUND")
        while len([one for one in runs("acme") if one["finished_at"] and scanned(one)]) <= left:
            assert time.monotonic() < by
            time.sleep(0.02)
        assert "Order rules" not in held(browser)


def scanned(run: dict[str, Any]) -> bool:
    return run["operation"] == "tenant.promote"


def held(browser: Any) -> str:
    """All that the console holds of the calls its pages started."""
    return repr(list(vars(browser.console.starts)["_started"].values()))


def test_a_text_too_long_to_show_is_left_out_and_its_findings_are_told(browser, wrote, monkeypatch):
    monkeypatch.setattr(screen, "PART_MAX", 20)
    (rules,) = asked(browser, "scan", [wrote["Order rules"]])["copies"]
    text, about = rules["parts"]
    assert (text["text"], text["length"] > 20, text["findings"]) == (None, True, 2)
    assert about["text"] == "How they are kept"
    monkeypatch.setattr(screen, "PART_MAX", 1000)
    monkeypatch.setattr(screen, "ALL_MAX", 45)
    (rules,) = asked(browser, "scan", [wrote["Order rules"]], once="b")["copies"]
    assert [part["text"] is None for part in rules["parts"]] == [False, True]


def test_what_is_not_there_is_an_error_with_its_hint(browser):
    call = asked(browser, "scan", ["raw"])
    (error,) = call["errors"]
    assert error["code"] == "NOT_PROMOTED" and "document:TITLE" in error["hint"]
    assert (call["copies"], call["made"]) == ([], [])


def test_a_hint_says_what_to_do_on_the_page_and_names_no_flag(browser, wrote):
    first = asked(browser, "scan", [wrote["Order rules"]])
    (warned,) = [one for one in first["warnings"] if one["code"] == "NO_PROMOTE_WORDS"]
    assert "word list" in warned["hint"]
    (still,) = asked(browser, "copy", [wrote["Order rules"]], once="b")["errors"]
    assert still["code"] == "PROMOTE_FINDINGS_OPEN" and still["hint"].startswith("Scan again.")
    out = {wrote["Order rules"]: {"leave_out": True}}
    (none,) = asked(browser, "copy", [wrote["Order rules"]], once="c", **out)["errors"]
    assert (none["code"], none["hint"]) == ("NOTHING_TO_PROMOTE", "Take one along again.")
    assert not any("--" in one["hint"] for one in (warned, still, none))


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"items": "orders", "copies": {}, "once": "a"},
        {"items": ["orders"], "copies": [], "once": "a"},
        {"items": ["orders"], "copies": {}},
        {"items": ["orders"], "copies": {}, "once": "x" * 65},
        {"items": ["orders"], "copies": {}, "once": "a", "confirm": True},
    ],
)
def test_a_request_no_page_sends_starts_nothing(browser, body):
    was = runs("acme")
    refused(browser.post(f"{ACME}/promote/scan", body), 400, "INVALID_REQUEST")
    refused(browser.post(f"{ACME}/promote/copy", body), 400, "INVALID_REQUEST")
    assert runs("acme") == was


# -- the copies ---------------------------------------------------------------------------------


def test_the_copies_are_made_once_nothing_is_open_and_listed_from_then_on(browser, wrote):
    id_ = wrote["Order rules"]
    (rules,) = asked(browser, "scan", [id_])["copies"]
    changed = {"seen": rules["seen"], "name": "Rules", "parts": {"text": "Ask Acme.\n"}}
    call = asked(browser, "copy", [id_, wrote["orders"]], once="b", **{id_: changed})
    assert [error["code"] for error in call["errors"]] == ["PROMOTE_FINDINGS_OPEN"]
    assert (call["copied"], said(browser.get(f"{ACME}/promote/before"))["copies"]) == (0, [])

    changed["parts"]["text"] = "Ask them: none.\n"
    body = {"items": [id_, wrote["orders"]], "copies": {id_: changed}, "once": "c"}
    first = said(browser.post(f"{ACME}/promote/copy", body))
    assert said(browser.post(f"{ACME}/promote/copy", body)) == first  # a second press
    call = asked(browser, "copy", body["items"], once="c", **body["copies"])
    assert (call["errors"], call["copied"]) == ([], 2)
    # a page says of the scan before it that it was a dry run
    told = said(browser.get("/api/calls"))["calls"]
    assert [(one["operation"], one["dry_run"], one["status"]) for one in told] == [
        ("tenant.promote", True, "success"),
        ("tenant.promote", False, "failed"),
        ("tenant.promote", False, "success"),
    ]
    (made,) = call["runs_made"]
    assert (made["operation"], made["level"], made["undoable"]) == (
        "tenant.promote", "acme", False,
    )  # fmt: skip
    assert [(one["id"], one["name"]) for one in call["made"]] == [
        (id_, "Rules"), (wrote["orders"], "orders"),
    ]  # fmt: skip

    listed = said(browser.get(f"{ACME}/promote/before"))
    assert [(c["type"], c["name"], c["run_id"]) for c in listed["copies"]] == [
        ("query", "personal:orders", call["run_id"]),
        ("document", "personal:Rules", call["run_id"]),
    ]
    # its page is picked by these: a query that is archived opens by its name no more
    assert [(c["status"], c["kind"]) for c in listed["copies"]] == [
        ("active", None), ("active", "design"),
    ]  # fmt: skip
    assert [c["id"] for c in listed["copies"]] == [one["copy"] for one in call["made"]][::-1]
    assert listed["more"] is False
    # the page's links to them open
    copy = said(browser.get(f"{ACME}/documents/{listed['copies'][1]['id']}"))
    assert copy["text"] == "Ask them: none.\n"
    mine = said(browser.get(f"{PERSONAL}/documents"))["documents"]
    assert "Rules" in [document["title"] for document in mine]


def run(operation: str, by: str | None) -> dict[str, Any]:
    return {"run_id": f"of {operation} by {by}", "operation": operation, "parent": f"run of {by}",
            "parent_operation": by, "started_at": "2026-12-20T09:00:00+00:00"}  # fmt: skip


def test_only_what_a_promote_made_is_listed_with_no_name_once_it_is_gone(start, monkeypatch):
    gone = {"type": None, "name": None, "status": "missing", "kind": None}
    setup = start(
        {
            "runs.list": {
                "runs": [
                    run("artifacts.tag", "tenant.promote"),
                    run("query.save", "tenant.promote"),
                    run("query.save", "pipeline.run"),
                    run("docs.new", "tenant.promote"),
                    run("docs.new", None),
                    run("query.save", "tenant.promote"),
                ]
            },
            "tenant.promote_kinds": {"kinds": [{"makes": "query.save"}, {"makes": "docs.new"}]},
            "runs.show": lambda _, run_id: {"artifacts": ["A"] if "query" in run_id else []},
            "artifacts.named": lambda _, ids: {
                "artifacts": [{"id": i, **gone, "read_only": None} for i in ids]
            },
        }
    )
    monkeypatch.setattr(screen, "BEFORE", 2)
    listed = said(setup.browser.get(f"{ACME}/promote/before"))
    assert (
        listed["copies"]
        == [
            {
                "id": "personal:A",
                **gone,
                "made_at": "2026-12-20T09:00:00+00:00",
                "run_id": "run of tenant.promote",
            }
        ]
        * 2
    )
    assert listed["more"] is True


def test_a_changed_text_may_be_larger_than_other_requests(browser, wrote):
    long = "Rules.\n" * 200_000
    (rules,) = asked(browser, "scan", [wrote["Order rules"]],
                     **{wrote["Order rules"]: {"parts": {"text": long}}})["copies"]  # fmt: skip
    assert (rules["parts"][0]["length"], rules["count"]) == (len(long), 0)


def test_the_consoles_own_link_is_a_credential_as_any_other(browser):
    """It lets a browser in: the page has it covered, and not another text in its place."""
    link = browser.console.link
    with inline_session("acme") as s:
        ok(s.dispatch("query.save", name="odd", sql=f"-- {link}\nSELECT 1", engine="sqlite"))
    (odd,) = asked(browser, "scan", ["odd"])["copies"]
    assert "covered›" in odd["parts"][0]["text"] and link not in json.dumps(odd)
    assert [finding["kind"] for finding in odd["findings"]] == ["credential"]


def test_an_archived_tenant_is_promoted_from_too(browser, wrote):
    said(browser.post("/api/tenants/acme/archive"))
    assert said(browser.get(f"{ACME}/promote"))["counts"][1]["things"] == 1
    call = asked(browser, "copy", [wrote["orders"]])
    assert (call["errors"], call["copied"]) == ([], 1)


def test_a_call_that_could_not_start_says_why(start):
    """Over sessions that fail: the level is busy, or gone."""
    setup = start({"tenant.promote": lambda *_, **__: raising()})
    body = {"items": ["orders"], "copies": {}, "once": "a"}
    id_ = said(setup.browser.post(f"{ACME}/promote/scan", body))["started"]
    by = time.monotonic() + START_S
    while not (call := said(setup.browser.get(f"{ACME}/promote/calls/{id_}")))["ended"]:
        assert time.monotonic() < by
        time.sleep(0.02)
    assert [error["code"] for error in call["errors"]] and call["copies"] == []
    refused(setup.browser.get(f"{ACME}/promote/calls/{id_}x"), 404, "STARTED_NOT_FOUND")


def raising() -> ExecutionResult:
    raise RuntimeError("no")
