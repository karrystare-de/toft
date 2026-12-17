"""Shared checks for the contracts' tests. A test marks a secret with `SECRET-MARKER`: no
refusal may say it, nor any error chained to it."""

from __future__ import annotations

import traceback
from collections.abc import Callable

import pytest

from toft.core.errors import HandlerError

SECRET = "SECRET-MARKER"


def _chain_text(error: BaseException) -> str:
    text = ""
    seen: BaseException | None = error
    while seen is not None:
        text += "".join(traceback.format_exception_only(seen)) + repr(seen.args)
        seen = seen.__cause__ or seen.__context__
    return text


@pytest.fixture
def chain_text() -> Callable[[BaseException], str]:
    """Everything an error and the errors chained to it say."""
    return _chain_text


@pytest.fixture
def refusal() -> Callable[[Callable[[], object]], HandlerError]:
    """Run a call that must raise a `HandlerError`, check that nothing it or its chain says
    holds the secret marker, and give the error back."""

    def refuse(call: Callable[[], object]) -> HandlerError:
        with pytest.raises(HandlerError) as caught:
            call()
        error = caught.value
        assert SECRET not in f"{error.message} {error.hint} {_chain_text(error)}"
        return error

    return refuse
