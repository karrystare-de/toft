"""Screens 2 and 3, the Inbox and Quick capture, as their page asks for them (ticket 59): what is
typed is kept until it is captured, in the level it was typed in, and each change has its undo."""

from __future__ import annotations

import json
from typing import Any

import pytest

from toft.console.transfers import SENT
from toft.core.errors import ErrorCategory
from toft.session import Session, TenantCommands

from .conftest import Browser, failed, make_tenants, over_own_sessions

ACME = "/api/levels/acme/"
MINE = "/api/levels/personal/"
A = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"
PNG = b"\x89PNG\r\n\x1a\n" + bytes(40)
DRAFTS = "drafts/inbox.capture/"


def waiting(browser: Browser, at: str = ACME) -> list[str]:
    return [one["name"] for one in browser.get(at + "inbox").json()["captures"]]


def writing(text: str, number: int = 1, **more: Any) -> dict[str, Any]:
    return {"texts": {"text": text, **more}, "was": {}, "writer": "page", "number": number}


def test_the_inbox_is_read_with_recording_off(start):
    dated = {"note": False, "daily log": True, "runbook": False}
    kinds = {"kinds": [{"name": name, "dated": is_} for name, is_ in dated.items()]}
    up = start({"inbox.list": {"captures": [{"id": A}]}, "docs.kinds": kinds})
    said = up.browser.get(ACME + "inbox").json()
    assert (said["captures"], said["waiting"]) == ([{"id": A}], 1)
    assert said["kinds"] == ["note", "runbook"]
    assert up.session("acme").calls == [
        ("read", "inbox.list", {"limit": 500}), ("read", "docs.kinds", {}),
    ]  # fmt: skip


def test_a_full_page_says_how_many_wait_in_all_and_global_only_that(start):
    counts = {"counts": [{"filter": "total", "value": None, "artifacts": 731}]}
    many = {"captures": [{"id": A}] * 500}
    up = start({"inbox.list": many, "artifacts.counts": counts})
    assert up.browser.get(ACME + "inbox").json()["waiting"] == 731
    assert up.browser.get(ACME + "inbox/counts").json()["waiting"] == 731
    assert up.browser.get(MINE + "inbox/counts").json()["waiting"] == 731
    (_, asked) = [call[2] for call in up.session("acme").calls if call[1] == "artifacts.counts"]
    assert asked == {"unsorted": True, "level": "tenant"}
    ((_, op, mine),) = up.session("personal").calls
    assert (op, mine) == ("artifacts.counts", {"unsorted": True, "level": "personal"})


@pytest.mark.parametrize(
    ("target", "body", "operation"),
    [
        ("inbox/capture", {"text": "Call Anna fri", "kind": "task", "keep": ["fri"],
                           "read_on": "2026-12-24", "about": f"run:{A}"}, "inbox.capture"),
        ("inbox/capture", {"text": "none", "once": "a-1"}, "inbox.capture"),
        ("inbox/sort", {"captures": [A], "as_": "problem", "initiative": "none",
                        "dry_run": True}, "inbox.sort"),
        ("inbox/sort", {"captures": [A, A], "suggested": True}, "inbox.sort"),
        ("inbox/sort", {"captures": [A], "as_": "task", "title": "Call Bo", "due": "none",
                        "tags": [""]}, "inbox.sort"),
        ("inbox/delete", {"captures": [A]}, "inbox.delete"),
    ],
)  # fmt: skip
def test_what_changes_something_is_a_dispatch_of_the_words_as_they_are(
    start, target, body, operation
):
    up = start()
    assert up.browser.post(ACME + target, body).status == 200
    assert up.session("acme").calls == [("dispatch", operation, body)]


def test_a_text_is_read_as_it_is_typed_in_no_run_and_in_no_address(start):
    up = start()
    line = {"text": "Reply fri", "kind": "note", "keep": ["fri"], "read_on": "2026-12-22"}
    assert up.browser.post(ACME + "inbox/line", line).status == 200
    assert up.session("acme").calls == [("read", "inbox.read", line)]
    assert up.browser.get(ACME + "inbox/line?text=Reply").status in (400, 404, 405)


def test_what_is_captured_is_no_draft_and_can_be_taken_back():
    make_tenants("acme")
    with over_own_sessions() as browser:
        typed = writing("Call Anna")
        assert browser.post(ACME + DRAFTS + "draft", typed).json()["kept"] is True
        draft = {**writing("Call Anna", 2), "of": ""}
        made = browser.post(ACME + "inbox/capture", {"text": "Call Anna", "draft": draft}).json()
        assert made["name"] == "Call Anna" and waiting(browser) == ["Call Anna"]
        assert browser.get(ACME + DRAFTS + "typed").json()["typed"]["texts"] is None
        undone = browser.post(f"{ACME}changes/{made['undo']}/undo", {})
        assert undone.status == 200, undone.text
        assert waiting(browser) == []


def test_a_task_about_a_thing_has_a_draft_of_its_own_also_about_one_of_personals():
    make_tenants("acme")
    with over_own_sessions() as browser, Session("personal") as mine:
        rates = mine.dispatch("docs.new", title="Rates").report["id"]
        run = mine.dispatch("docs.new", title="Another").run_id
        browser.post(ACME + DRAFTS + "draft", writing("Call Anna"))
        for of, about in (
            (f"about:personal:{rates}", f"personal:{rates}"),
            (f"about:run:{run}", None),
        ):
            typed = writing("Ask Bo", kind="task", about=[about or "run:x", "run", "Rates"])
            place = f"drafts/inbox.capture:{of}/"
            assert browser.post(ACME + place + "draft", typed).json()["kept"] is True
            assert browser.get(ACME + place + "typed").json()["typed"]["texts"] == typed["texts"]
            body = {"text": "Ask Bo", "kind": "task", "draft": {**typed, "number": 2, "of": of}}
            made = browser.post(ACME + "inbox/capture", {**body, "about": about}).json()
            assert (made["kind"], made.get("about")) == ("task", about)
            assert browser.get(ACME + place + "typed").json()["typed"]["texts"] is None
        assert browser.get(ACME + DRAFTS + "typed").json()["typed"]["texts"] == {
            "text": "Call Anna"
        }


def test_a_capture_that_is_sent_again_finds_the_first_and_its_draft_is_gone():
    make_tenants("acme")
    with over_own_sessions() as browser:
        of = "sent:0b9f5c1e-6a55-4c7e-9d1e-2f3a4b5c6d7e"
        place = f"drafts/inbox.capture:{of}/"
        body = {"text": "Call Anna", "once": of.removeprefix("sent:")}

        def send(number: int) -> dict[str, Any]:
            draft = {**writing("Call Anna", number), "of": of}
            return browser.post(ACME + "inbox/capture", {**body, "draft": draft}).json()

        first = send(2)
        # nobody heard that it was captured, so its page keeps the text again, and sends it again
        assert browser.post(ACME + place + "draft", writing("Call Anna", 4)).json()["kept"] is True
        assert [one["of"] for one in browser.get(ACME + "inbox/left").json()["left"]] == [of]
        again = send(6)
        assert (again["id"], again["already"], "runs_made" in again) == (first["id"], True, False)
        assert waiting(browser) == ["Call Anna"]
        assert browser.get(ACME + "inbox/left").json()["left"] == []


def test_what_was_sent_and_not_captured_is_listed_for_the_next_page():
    make_tenants("acme")
    with over_own_sessions() as browser:
        browser.post(ACME + DRAFTS + "draft", writing("In the box"))
        for of in ("sent:b", "sent:a", "about:run:x"):
            typed = writing(f"Of {of}", kind="task", read_on="2026-12-24")
            browser.post(f"{ACME}drafts/inbox.capture:{of}/draft", typed)
        left = browser.get(ACME + "inbox/left").json()["left"]
        assert [(one["of"], one["save"]) for one in left] == [
            ("sent:b", "inbox.capture"), ("sent:a", "inbox.capture"),
        ]  # fmt: skip
        assert left[0]["texts"] == {"text": "Of sent:b", "kind": "task", "read_on": "2026-12-24"}
        assert browser.get(MINE + "inbox/left").json()["left"] == []


def test_a_refused_capture_is_still_the_draft(start):
    make_tenants("acme")
    with over_own_sessions() as browser:
        browser.post(ACME + DRAFTS + "draft", writing("Call Anna"))
        with TenantCommands() as commands:
            commands.dispatch("tenant.archive", name="acme").raise_for_error()
        draft = {**writing("Call Anna", 2), "of": ""}
        said = browser.post(ACME + "inbox/capture", {"text": "Call Anna", "draft": draft})
        assert said.status != 200 and said.error["code"] == "TENANT_ARCHIVED"
        assert browser.get(ACME + DRAFTS + "typed").json()["typed"]["texts"] == {
            "text": "Call Anna"
        }
    # the console was ended, and another one starts
    with over_own_sessions() as again:
        assert again.get(ACME + DRAFTS + "typed").json()["typed"]["texts"] == {"text": "Call Anna"}
        assert waiting(again, MINE) == []


def test_a_picture_is_kept_under_its_name_with_what_was_typed():
    make_tenants("acme")
    with over_own_sessions() as browser:
        browser.post(ACME + DRAFTS + "draft", writing("The slot's plan"))
        name = "2026-12-21 09.41.png"
        head = {"name": name, "text": "The slot's plan"}
        head["draft"] = {**writing("The slot's plan", 2), "of": ""}  # type: ignore[assignment]
        body = json.dumps(head).encode() + b"\n" + PNG
        made = browser.ask("POST", ACME + "inbox/file", body, content_type=SENT)
        assert made.status == 200, made.text
        assert waiting(browser) == [name]
        assert browser.get(ACME + DRAFTS + "typed").json()["typed"]["texts"] is None
        about = browser.get(f"{ACME}library/{made.json()['id']}").json()
        assert "The slot's plan" in json.dumps(about, ensure_ascii=False)


def test_what_was_typed_for_a_file_that_is_there_already_is_still_the_draft():
    make_tenants("acme")
    with over_own_sessions() as browser:

        def send(number: int, text: str) -> dict[str, Any]:
            head = {"name": "plan.png", "text": text, "draft": {**writing(text, number), "of": ""}}
            body = json.dumps(head).encode() + b"\n" + PNG
            return browser.ask("POST", ACME + "inbox/file", body, content_type=SENT).json()

        assert send(1, "The slot's plan")["added"] is True
        browser.post(ACME + DRAFTS + "draft", writing("Seen by Anna", 5))
        assert send(6, "Seen by Anna")["added"] is False
        now = browser.get(ACME + DRAFTS + "typed").json()["typed"]
        assert now["texts"] == {"text": "Seen by Anna"}


def test_each_level_has_its_own_box_and_inbox():
    make_tenants("acme")
    with over_own_sessions() as browser:
        browser.post(ACME + DRAFTS + "draft", writing("Of the tenant"))
        assert browser.get(MINE + DRAFTS + "typed").json()["typed"]["texts"] is None
        browser.post(MINE + "inbox/capture", {"text": "Of the owner"})
        assert (waiting(browser), waiting(browser, MINE)) == ([], ["Of the owner"])


def test_a_line_for_the_log_can_be_taken_back_too():
    make_tenants("acme")
    with over_own_sessions() as browser:
        browser.post(ACME + "inbox/capture", {"text": "First", "kind": "log"})
        second = browser.post(ACME + "inbox/capture", {"text": "Second", "kind": "log"}).json()
        # what the page is told for its Undo, also of a line in a log that was there
        assert [one["run_id"] for one in second["runs_made"]] == [second["undo"]]
        assert browser.post(f"{ACME}changes/{second['undo']}/undo", {}).status == 200
        with Session("acme") as s:
            text = s.dispatch("docs.show", doc=second["id"]).raise_for_error().report["text"]
        assert "First" in text and "Second" not in text


def test_a_refusal_says_why(start):
    no = failed("inbox.capture", "SECRET_IN_TEXT", ErrorCategory.INVALID_INPUT, "it has one", "No.")
    up = start({"inbox.capture": no})
    error = up.browser.post(ACME + "inbox/capture", {"text": "x"}).error
    assert (error["code"], error["hint"]) == ("SECRET_IN_TEXT", "No.")
