"""`vault.holds_secret`: whether a text has one of the level's secrets in it, asked by the query
module of what was typed for a query's binds. It says yes or no, and nothing else."""

from __future__ import annotations

from dataclasses import replace
from functools import partial

import pytest

from toft import modules
from toft.testing import add_profile

from .conftest import SECRET, Ask, RefusingSecrets, ask, failed, no_leak, ok, session

OP = "vault.holds_secret"
HINT = "toft vault list"


class AsQuery(Ask):
    """The asker, in the query module."""

    name = "query.call"
    module = "query"


QUERY_ASKS = tuple(
    replace(m, handlers=(*m.handlers, AsQuery)) if m.name == "query" else m for m in modules.MODULES
)
session = partial(session, specs=QUERY_ASKS)


@pytest.fixture
def s():
    with session() as opened:
        yield opened


def holds(s, *texts: str):
    return s.dispatch("query.call", texts, op=OP)


def test_each_text_is_told_whether_a_secret_is_in_it(s):
    add_profile(s, "erp", "echo", secret=SECRET)
    add_profile(s, "open", "echo")
    res = holds(s, "EU", SECRET, f"a {SECRET} b", SECRET[:-1])
    assert ok(res) == {"holds": [False, True, True, False]}
    no_leak(res, s)


def test_a_level_with_no_profile_or_no_secret_has_none_in_any_text(s):
    assert ok(holds(s, "EU", "")) == {"holds": [False, False]}
    add_profile(s, "open", "echo")
    assert ok(holds(s, "EU")) == {"holds": [False]}


def test_a_keyring_that_will_not_tell_fails_the_call():
    """Who asked keeps nothing then: a text that nobody looked at may hold one."""
    with session(secrets=RefusingSecrets("get")) as s:
        add_profile(s, "erp", "echo", secret=SECRET)
        res = holds(s, f"x{SECRET}")
        failed(res, "KEYRING_UNAVAILABLE")
        no_leak(res, s)


def test_nobody_but_the_query_module_may_ask(s):
    add_profile(s, "erp", "echo", secret=SECRET)
    assert HINT in (failed(ask(s, OP, ("EU",)), "NOT_FOR_CALLER").hint or "")
    failed(s.dispatch(OP, ("EU",)), "CHILD_ONLY")


def test_what_is_no_text_is_refused(s):
    for given in (None, "EU", ("EU", 7)):
        failed(s.dispatch("query.call", given, op=OP), "INVALID_PARAMS")
