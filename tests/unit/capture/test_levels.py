"""Which level the window begins in, and which it offers."""

from __future__ import annotations

import pytest

from toft.capture.levels import INKS, first_level, levels_of
from toft.core.errors import HandlerError
from toft.core.tenant import toft_home, worked_in
from toft.session import TenantCommands


def tenant(operation: str, name: str) -> None:
    commands = TenantCommands()
    try:
        commands.dispatch(f"tenant.{operation}", name=name).raise_for_error()
    finally:
        commands.close()


@pytest.fixture
def three():
    for name in ("acme", "northwind", "oldco"):
        tenant("create", name)
    tenant("archive", "oldco")


def begins(asked: str | None = None) -> str:
    return first_level(toft_home(), levels_of(toft_home()), asked).name


def test_every_level_has_its_number_and_its_colour(three):
    levels = levels_of(toft_home())
    assert [(one.name, one.number, one.archived) for one in levels] == [
        ("personal", 1, False),
        ("acme", 2, False),
        ("northwind", 3, False),
        ("oldco", 4, True),
    ]
    assert [one.ink for one in levels] == [INKS[c] for c in ("personal", "blue", "brown", "teal")]
    assert [one.label for one in levels][:2] == ["Personal", "acme"]


def test_it_begins_in_the_level_last_worked_in(three):
    for name in ("acme", "northwind", "personal"):
        worked_in(toft_home(), name)
        assert begins() == name


def test_one_that_is_archived_since_is_passed_over(three):
    for name in ("acme", "oldco", "gone-by-now"):
        worked_in(toft_home(), name)
    assert begins() == "acme"


def test_when_nothing_says_where_one_worked_it_is_the_only_employer_else_personal(three):
    assert begins() == "personal"
    tenant("archive", "northwind")
    assert begins() == "acme"


def test_one_can_be_asked_for_and_an_archived_one_is_still_named(three):
    worked_in(toft_home(), "acme")
    assert [begins("northwind"), begins("oldco")] == ["northwind", "oldco"]
    with pytest.raises(HandlerError) as refused:
        begins("acmee")
    assert refused.value.code == "TENANT_NOT_FOUND"


def test_toft_tenant_holds_it_to_that_one(three, monkeypatch):
    worked_in(toft_home(), "acme")
    monkeypatch.setenv("TOFT_TENANT", "northwind")
    assert [one.name for one in levels_of(toft_home())] == ["northwind"]
    assert begins() == "northwind"
    with pytest.raises(HandlerError) as refused:
        begins("acme")
    assert refused.value.code == "TENANT_LOCKED"


def test_with_no_level_at_all_it_says_how_to_make_one():
    with pytest.raises(HandlerError) as refused:
        begins()
    assert "toft tenant create" in str(refused.value.hint)
