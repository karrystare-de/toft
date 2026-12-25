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
    assert up.browser.get(f"{ACME}{place}/typed").json()["typed"] == {"texts": None}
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
