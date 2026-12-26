"""work.search: a task found by the words of its title or its description."""

from __future__ import annotations

import time

import pytest

from .conftest import catalog_file, done, many_more, new, ok, refused, rows, runs


def search(s, text: str, **params) -> list[dict]:
    result = s.dispatch("work.search", text=text, **params)
    assert result.warnings == (), result.warnings
    return ok(result)["tasks"]


def found(s, text: str, **params) -> list[str]:
    return [one["title"] for one in search(s, text, **params)]


def test_a_task_is_found_by_its_title_or_its_description(s):
    new(s, "Call the bank", description="Ask about the customer_ledger\n\nand the fee")
    new(s, "Customer list", due="today")
    new(s, "Buy milk")
    assert found(s, "customer") == ["Customer list", "Call the bank"]  # called so, then says so
    assert found(s, "bank ledger") == ["Call the bank"]  # a word in each
    assert found(s, "ank") == ["Call the bank"]  # a part of a title, as a list has it
    assert found(s, "edge") == [] and found(s, "bank milk") == []
    assert found(s, "ledg") == [] and found(s, "ledg", part=True) == ["Call the bank"]


def test_a_hit_says_what_it_is_and_shows_the_words_in_the_description(s):
    id_ = new(s, "Call the bank", description="Ask about the **big**\nledger", due="18 Dec")
    (hit,) = search(s, "ledger bank")
    assert hit.pop("updated") == ok(s.dispatch("work.show", task=id_))["updated_at"]
    assert hit == {
        "title": "Call the bank",
        "status": "open",
        "due": "2026-12-18",
        "late": True,
        "to_chase": False,
        "priority": "normal",
        "snippet": "Ask about the big **ledger**",
        "tags": [],
        "closed_at": None,
        "level": "tenant",
        "read_only": False,
        "id": id_,
    }
    (hit,) = search(s, "bank")
    assert hit["snippet"] is None


def test_only_a_task_of_ones_own_whose_day_is_over_is_late(s):
    for title, due in (("a", "18 Dec"), ("b", "today"), ("c", "28 Dec"), ("d", "18 Dec")):
        new(s, f"ledger {title}", due=due)
    new(s, "ledger e")
    waits = new(s, "ledger f", due="18 Dec")
    ok(s.dispatch("work.set_status", status="waiting", tasks=[waits]))
    done(s, "ledger d")
    found = {one["title"][-1]: one for one in search(s, "ledger")}
    assert sorted(found) == list("abcdef")
    assert [title for title, one in found.items() if one["late"]] == ["a"]
    assert [title for title, one in found.items() if one["to_chase"]] == ["f"]


def test_what_is_left_to_do_comes_before_what_is_done(s):
    new(s, "a ledger", due="28 Dec")
    new(s, "b ledger", due="22 Dec")
    new(s, "c", description="ledger", due="today")
    new(s, "d ledger")
    done(s, "a ledger", "c")
    assert found(s, "ledger") == ["b ledger", "d ledger", "a ledger", "c"]
    assert [one["status"] for one in search(s, "ledger")] == ["open", "open", "done", "done"]
    assert found(s, "ledger", limit=3) == ["b ledger", "d ledger", "a ledger"]
    assert found(s, "ledger", limit=1) == ["b ledger"]


@pytest.mark.parametrize("typed", ["doi soat don hang", "HANG don soat doi", "đối soát đơn hàng"])
def test_words_are_found_without_their_marks_in_any_order(s, typed):
    new(s, "said", description="Đối soát,\nđơn hàng")
    new(s, "Đối soát đơn hàng")
    new(s, "Đơn hàng", description="đối soát")
    new(s, "other", description="Đối soát")
    hits = {one["title"]: one["snippet"] for one in search(s, typed)}
    assert hits == {
        "said": "**Đối** **soát**, **đơn** **hàng**",
        "Đối soát đơn hàng": None,
        "Đơn hàng": "**đối** **soát**",
    }


def test_what_has_the_marks_as_they_were_typed_comes_first(s):
    new(s, "hill", description="đồi", due="today")
    new(s, "doi")
    new(s, "check", description="đối")
    assert found(s, "đối") == ["check", "doi", "hill"]
    assert found(s, "đối", limit=1) == ["check"]


def test_personal_s_are_found_from_a_tenant_and_marked(s, personal):
    mine = new(personal, "Buy a gift", description="for the customer")
    new(s, "customer")
    hits = search(s, "customer")
    assert [(one["title"], one["level"], one["read_only"]) for one in hits] == [
        ("customer", "tenant", False), ("personal:Buy a gift", "personal", True),
    ]  # fmt: skip
    assert hits[1]["id"] == f"personal:{mine}"
    assert found(s, "customer", level="tenant") == ["customer"]
    assert found(s, "customer", level="personal") == ["personal:Buy a gift"]
    assert found(personal, "customer") == ["Buy a gift"]
    refused(personal.dispatch("work.search", text="x", level="tenant"), "INVALID_PARAMS")


def test_some_of_them_alone_are_looked_among(s, personal):
    mine = new(personal, "ledger of mine")
    ids = [new(s, f"ledger {n}", due="today") for n in range(3)]
    done(s, "ledger 2")
    assert found(s, "ledger", ids=ids[2:], limit=1) == ["ledger 2"]
    assert found(s, "ledger", ids=[ids[1], f"personal:{mine}"]) == [
        "ledger 1", "personal:ledger of mine",
    ]  # fmt: skip
    assert found(s, "ledger", ids=[mine, f"personal:{ids[0]}"]) == []  # as this level names them
    assert found(s, "ledger", ids=[]) == [] and found(personal, "ledger", ids=[mine])


def test_an_older_personal_catalog_is_a_warning_and_the_tenant_s_own_are_found(s, personal):
    new(personal, "customer")
    new(s, "customer too")
    rows("PRAGMA user_version = 0", level="personal")
    result = s.dispatch("work.search", text="customer")
    assert [one["title"] for one in ok(result)["tasks"]] == ["customer too"]
    (warning,) = result.warnings
    assert warning.message.startswith("personal's tasks are left out: ") and warning.hint
    refused(s.dispatch("work.search", text="customer", level="personal"), warning.code)


def test_what_was_put_away_is_not_found(s):
    away = new(s, "ledger", description="ledger")
    ok(s.dispatch("artifacts.set_status", id=away, status="archived"))
    assert found(s, "ledger") == []


def test_a_subtask_is_found_as_itself(s):
    parent = new(s, "Move")
    new(s, "Boxes", parent=parent, description="forty of them")
    assert found(s, "forty") == ["Boxes"]


@pytest.mark.parametrize(
    "typed",
    ['"customer_id"', "customer_id,", "[customer_id]", "(customer_id)", '"customer_id',
     "customer_id*", '"customer_id" bank'],
)  # fmt: skip
def test_a_word_that_was_copied_with_its_signs_is_found_without_them(s, typed):
    new(s, "a bank", description="which customer_id is it?")
    new(s, "bank: the customer_id")
    new(s, "bank", description="customers, id")
    assert found(s, typed) == ["bank: the customer_id", "a bank"]


def test_a_sign_that_belongs_to_a_word_is_looked_for_in_a_title(s):
    new(s, "Port the C# job")
    new(s, "Cut 50% of the cost")
    assert found(s, "C#") == ["Port the C# job"] and found(s, "50%") == ["Cut 50% of the cost"]


@pytest.mark.parametrize("text", ['"', "%", "_", "'", "NEAR(a b)", "a*", "[x]", "\\", ".*"])
def test_a_search_text_is_only_text(s, text):
    new(s, "one", description="two three")
    assert found(s, text) == []


def test_a_search_for_nothing_is_refused_and_a_level_with_no_task_has_none(s):
    refused(s.dispatch("work.search", text=" \x00 "), "INVALID_PARAMS")
    refused(s.dispatch("work.search", text="x", limit=0), "INVALID_PARAMS")
    assert found(s, "x") == [] and not catalog_file().exists()


def test_what_was_typed_and_found_is_in_no_run(s):
    new(s, "bank", description="says secret-word-88")
    new(s, "typed-title-88")
    ok(s.dispatch("work.search", text="typed-title-88"))
    ok(s.dispatch("work.search", text="secret-word-88 zzyzx-typed-88"))
    refused(s.dispatch("work.search", text="zzyzx-typed-88", limit=0), "INVALID_PARAMS")
    assert {operation for operation, _ in runs()} == {"work.create", "artifacts.register"}
    for word in ("typed-title-88", "secret-word-88", "zzyzx-typed-88"):
        assert word not in repr(rows("SELECT * FROM runs", module="runs"))


def test_ten_thousand_tasks_are_searched_in_the_time_a_list_takes(s):
    new(s, "Task 0", description="Đối soát " * 20)
    many_more(10_000, "iif(i % 5, 'done', 'open')")
    rows("UPDATE tasks SET description = 'Đối soát số ' || rowid || ' ' || ?", "chữ " * 40)
    start = time.perf_counter()
    assert len(found(s, "soat")) == 20
    assert found(s, "zzyzx") == []
    assert time.perf_counter() - start < 10
