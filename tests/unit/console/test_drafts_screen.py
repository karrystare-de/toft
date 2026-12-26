"""What is typed for a task, an initiative, a description or a note, as their pages keep it (ticket
119): on the server, by one route for all, and by no run."""

from __future__ import annotations

import threading
from typing import Any

import pytest

from toft.console import leaving
from toft.core.errors import ErrorCategory

from .conftest import failed, make_tenants, over_own_sessions, until

A = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"
ACME = "/api/levels/acme/drafts/"
TYPED = "typed, and told to nobody"
TEXTS = {"texts": {"description": TYPED}, "was": {"description": ""}, "writer": "w", "number": 4}
KEPT = {"kept": True, "draft": True, "edit": 2, "typed_at": None, "left_out": None}


@pytest.mark.parametrize(
    ("place", "asked"),
    [
        (f"work.update:{A}", {"save": "work.update", "of": A}),
        (f"work.update:personal:{A}", {"save": "work.update", "of": f"personal:{A}"}),
        ("dataset.annotate:raw.orders", {"save": "dataset.annotate", "of": "raw.orders"}),
        ("work.create", {"save": "work.create", "of": ""}),
    ],
)
def test_a_place_is_an_operation_and_what_it_is_of(start, place, asked):
    up = start({"artifacts.typed": {"texts": None}, "artifacts.draft": KEPT})
    assert up.browser.get(f"{ACME}{place}/typed").json()["typed"] == {
        "texts": None,
        "is_saved": False,
    }
    for route in ("draft", "left"):
        assert up.browser.post(f"{ACME}{place}/{route}", TEXTS).status == 200
    assert up.browser.post(f"{ACME}{place}/draft", {"writer": "w", "number": 5}).status == 200
    assert up.session("acme").calls == [
        ("read", "artifacts.typed", asked),
        ("dispatch", "artifacts.draft", {**asked, **TEXTS}),
        ("dispatch", "artifacts.draft", {**asked, **TEXTS}),
        ("dispatch", "artifacts.draft", {**asked, "writer": "w", "number": 5}),
    ]


def test_what_a_closed_page_left_is_kept_later_and_told_until_it_is(start, monkeypatch):
    monkeypatch.setattr(leaving, "PAUSES", (0.05,))
    may, kept = threading.Event(), []

    def draft(session, **typed: Any):
        if not may.is_set():
            return failed("artifacts.draft", "CATALOG_BUSY", ErrorCategory.RESOURCE, "locked")
        kept.append(typed)
        return KEPT

    up = start({"artifacts.draft": draft, "artifacts.typed": {"texts": None}})
    at = f"{ACME}work.update:{A}"
    assert up.browser.post(f"{at}/left", TEXTS).json()["kept"] == "later"
    told = up.browser.get(f"{at}/typed").json()["warnings"]
    assert [w["code"] for w in told] == ["LAST_TEXT_WAITS"] and TYPED not in str(told)
    may.set()
    until(lambda: kept)
    assert kept == [{"save": "work.update", "of": A, **TEXTS}]
    until(lambda: not up.browser.get(f"{at}/typed").json()["warnings"])


def test_it_is_there_after_a_restart_and_in_no_run():
    make_tenants("acme")
    at = f"{ACME}work.create"
    with over_own_sessions() as browser:
        said = browser.post(f"{at}/draft", {**TEXTS, "texts": {"title": TYPED}}).json()
        assert (said["kept"], said["edit"]) == (True, 1)
        runs = browser.get("/api/levels/acme/runs").text
        assert "artifacts.draft" not in runs and TYPED not in runs
    with over_own_sessions() as again:
        typed = again.get(f"{at}/typed").json()["typed"]
    assert (typed["texts"], typed["edit"]) == ({"title": TYPED}, 1)


# -- what a save does with the draft it saves (the fix list of ticket 119, point 8) ----------------

NEW = f"{ACME}work.create"
START = "/api/levels/acme/commands/{}/start"
WRITING = {"base": 0, "writer": "page", "number": 7}


def make(
    browser, title: str, draft: dict[str, Any] | None = None, by="work.create", **params: Any
) -> dict[str, Any]:
    """Start `by` as a form does, and wait until it ended."""
    given = {"params": {"title": title, **params}, "once": f"{title}{params}{draft}"[:64]}
    if draft is not None:
        given["draft"] = {**WRITING, "texts": {"title": title}, "was": {"title": ""}, **draft}
    started = browser.post(START.format(by), given).json()
    if not started.get("started"):
        return started

    def ended() -> dict[str, Any] | None:
        said = browser.get(f"/api/levels/acme/started/{started['started']}").json()
        return said if said["ended"] else None

    return until(ended)


def texts(browser) -> dict[str, Any] | None:
    return browser.get(f"{NEW}/typed").json()["typed"]["texts"]


@pytest.fixture
def browser():
    make_tenants("acme")
    with over_own_sessions() as opened:
        yield opened


def test_a_call_that_ends_well_drops_the_draft_it_saved_whether_its_page_is_there_or_not(browser):
    browser.post(f"{NEW}/draft", {"texts": {"title": "Call"}, "writer": "page", "number": 5})
    assert make(browser, "Call the bank", {})["status"] == "success"
    assert texts(browser) is None
    # the page that closed meanwhile sends what it was typing: that text, which is saved by now
    left = {"texts": {"title": "Call the bank"}, "writer": "page", "number": 6}
    assert browser.post(f"{NEW}/left", left).status == 200
    assert texts(browser) is None


def test_a_dry_run_that_ends_well_saved_nothing_so_the_draft_stays(browser):
    at = f"{ACME}docs.new"
    browser.post(f"{at}/draft", {"texts": {"title": "A plan"}, "writer": "page", "number": 5})
    assert make(browser, "A plan", {}, "docs.new", dry_run=True)["status"] == "success"
    assert browser.get(f"{at}/typed").json()["typed"]["texts"] == {"title": "A plan"}
    assert make(browser, "A plan", {}, "docs.new")["status"] == "success"
    assert browser.get(f"{at}/typed").json()["typed"]["texts"] is None


def test_a_text_that_was_typed_since_or_elsewhere_stays(browser):
    browser.post(f"{NEW}/draft", {"texts": {"title": "The next"}, "writer": "page", "number": 9})
    assert make(browser, "Call the bank", {})["status"] == "success"
    assert texts(browser) == {"title": "The next"}
    assert make(browser, "Another", {"writer": "another", "number": 1})["status"] == "success"
    assert texts(browser) == {"title": "The next"}


def test_the_same_text_that_was_sent_again_is_saved_too(browser):
    # the page heard no answer to its start, and kept the text on: then the call ended
    browser.post(f"{NEW}/draft", {"texts": {"title": "Call"}, "writer": "page", "number": 9})
    assert make(browser, "Call", {})["status"] == "success"
    typed = browser.get(f"{NEW}/typed").json()["typed"]
    assert (typed["texts"], typed["number"], typed["is_saved"]) == (None, 10, False)


def test_a_call_that_fails_leaves_its_text_as_the_draft_also_one_that_was_not_kept_yet(browser):
    said = make(
        browser, "Call the bank", {"texts": {"title": "Call", "due": "fryday"}}, due="fryday"
    )
    assert said.get("problems") or said["status"] == "failed"
    assert texts(browser) == {"title": "Call", "due": "fryday"}
    make(browser, "Under nothing", {"number": 20}, parent="01JF3ZK8Q2N4V6W8Y0A2C4E6G8")
    assert texts(browser) == {"title": "Under nothing"}


def test_a_console_that_ends_before_it_drops_the_draft_knows_from_history_that_it_is_saved(
    browser, monkeypatch
):
    from toft.console.screens import drafts

    monkeypatch.setattr(drafts.Saves, "saved", lambda self, session: None)  # it ended just there
    assert make(browser, "Call the bank", {})["status"] == "success"
    typed = browser.get(f"{NEW}/typed").json()["typed"]
    assert (typed["texts"], typed["number"], typed["is_saved"]) == (None, 7, True)
    make(browser, "Under nothing", {"number": 20}, parent="01JF3ZK8Q2N4V6W8Y0A2C4E6G8")
    assert texts(browser) == {"title": "Under nothing"}  # that run failed
    assert browser.post(f"{NEW}/draft", {"texts": {"title": "x"}, "writer": "page", "number": 30})
    assert texts(browser) == {"title": "x"}


def test_a_draft_is_told_of_the_call_s_own_run_and_of_none_that_the_call_makes(
    browser, monkeypatch
):
    """Another one may end well in a call that fails, and one who discards the text meanwhile does
    not get it back."""
    from toft.console.screens import drafts

    told, begun = [], drafts.Saves.begun
    monkeypatch.setattr(
        drafts.Saves, "begun", lambda *given: (told.append(given[-1]), begun(*given))
    )
    run_id = make(browser, "Call the bank", {})["run_id"]
    assert browser.get(f"/api/levels/acme/runs/{run_id}").json()["children"]
    assert told == [run_id]


@pytest.mark.parametrize(
    "draft", ["x", {"writer": "page"}, {**WRITING, "save": "work.update"}, {**WRITING, "of": 1}]
)
def test_what_says_no_draft_starts_nothing(browser, draft):
    given = {"params": {"title": "x"}, "once": "o", "draft": draft}
    said = browser.post(START.format("work.create"), given)
    assert (said.status, said.json()["error"]["code"]) == (400, "INVALID_REQUEST")


def test_the_saves_of_one_text_drop_their_draft_too(browser):
    task = make(browser, "Call the bank")["report"]["id"]
    at = {"update": ("work.update", "description"), "describe": ("artifacts.describe", "text")}
    for path, (save, param) in at.items():
        place = f"{ACME}{save}:{task}"
        browser.post(f"{place}/draft", {"texts": {param: path}, "writer": "page", "number": 5})
        to = f"/api/levels/acme/{'tasks' if path == 'update' else 'artifacts'}/{task}/{path}"
        saved = browser.post(to, {param: path, "was": "", "draft": {**WRITING, "of": task}})
        assert saved.status == 200, saved.text
        assert browser.get(f"{place}/typed").json()["typed"]["texts"] is None
        browser.post(f"{place}/draft", {"texts": {param: "more"}, "writer": "page", "number": 20})
        refused = browser.post(
            to, {param: "more", "was": "another", "draft": {**WRITING, "number": 21, "of": task}}
        )
        assert refused.status == 409
        assert browser.get(f"{place}/typed").json()["typed"]["texts"] == {param: "more"}
        browser.post(to, {param: "", "was": path})
