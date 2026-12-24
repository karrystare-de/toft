"""A promote writes in personal from a tenant's session: it and a restore of personal never meet."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

from toft.contracts import ExecutionResult
from toft.core import level_swap
from toft.session import Session
from toft_query.handlers import Save

from .conftest import back_up, failed, ok, restore, session


@pytest.fixture
def personal(s) -> Any:
    with session("personal") as opened:
        yield opened


@pytest.fixture
def name(s, personal) -> str:
    """A backup of personal, made before the tenant wrote its query."""
    ok(personal.dispatch("query.save", name="mine", sql="SELECT 1", engine="sqlite"))
    made = back_up(personal)
    ok(s.dispatch("query.save", name="orders", sql="SELECT 2", engine="sqlite"))
    return made


def promote(s: Session, **params: Any) -> ExecutionResult:
    return s.dispatch("tenant.promote", items=["query:orders"], **params)


def queries(personal: Session) -> list[str]:
    return sorted(q["name"] for q in ok(personal.dispatch("query.list"))["queries"])


@pytest.mark.parametrize("confirm", [False, True])
def test_a_promote_waits_for_a_restore_of_personal_and_then_is_refused(
    s, personal, name, monkeypatch, confirm
):
    monkeypatch.setattr(level_swap, "WAIT_S", 0.2)
    real, got = level_swap.Restore.swap, []

    def swap(self: Any, *args: Any, **more: Any) -> None:
        with ThreadPoolExecutor(1) as other:  # not the restorer's own call
            got.append(other.submit(promote, s, confirm=confirm).result())
        real(self, *args, **more)

    monkeypatch.setattr(level_swap.Restore, "swap", swap)
    ok(restore(personal, name))
    error = failed(got[0], "LEVEL_BEING_RESTORED")
    assert "personal" in error.message and "restore" in error.hint
    assert queries(personal) == ["mine"]
    ok(promote(s, confirm=True))
    assert queries(personal) == ["mine", "orders"]


@pytest.mark.parametrize("confirm", [False, True])
def test_personal_is_not_restored_while_a_promote_is_in_it(s, personal, name, monkeypatch, confirm):
    real, got = Save.on_handle, []

    def save(self: Any, request: Any) -> Any:
        if not got and request.params.dry_run is not confirm:
            got.append(restore(personal, name))
        return real(self, request)

    monkeypatch.setattr(Save, "on_handle", save)
    ok(promote(s, confirm=confirm))
    error = failed(got[0], "LEVEL_IN_USE")
    assert "Then restore again." in error.hint
    assert queries(personal) == (["mine", "orders"] if confirm else ["mine"])
