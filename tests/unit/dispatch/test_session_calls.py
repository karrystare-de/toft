"""What a session runs for itself: `Dispatcher.session_id` names the session, and
`Dispatcher.session_call` runs a child-only operation with the caller `session`. A read-only
tenant (personal, read from a tenant session) refuses S1 and S2 with PERSONAL_READ_ONLY."""

from __future__ import annotations

from dataclasses import replace

from toft.contracts import ErrorCategory
from toft.core.config import ModuleConfig
from toft.dispatch import (
    SESSION_CALLER,
    Dispatcher,
    Handler,
    ModuleSpec,
    NullRunStore,
    Outcome,
    Request,
)

ULID_CHARS = set("0123456789ABCDEFGHJKMNPQRSTVWXYZ")


class Note(Handler):
    """What a session runs for itself: says who called it and which session it is in."""

    name = "s.note"
    module = "s"
    safety_tier = "S0"
    hidden = True
    child_only = True
    session_runs = True

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(
            report={"caller": request.caller, "session": self.context.dispatcher.session_id}
        )


class Answer(Note):
    """What a module asks (a secret, say): child-only, and never the session's own."""

    name = "s.answer"
    session_runs = False


class Look(Handler):
    """Reads something."""

    name = "s.look"
    module = "s"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"ran": True})


class Change(Look):
    """Changes something."""

    name = "s.change"
    safety_tier = "S1"


class Drop(Look):
    """Changes something for good."""

    name = "s.drop"
    safety_tier = "S2"


class Setup(Look):
    """Needs no tenant, and could change something: refused on a read-only tenant too."""

    name = "s.setup"
    safety_tier = "S1"
    needs_tenant = False


class ReadsThenChanges(Look):
    """Reads, then tries to change something as a child."""

    name = "s.reads"

    def on_handle(self, request: Request) -> Outcome:
        child = self.context.dispatch("s.change", check=False)
        return Outcome(report={"child": child.errors[0].code if child.errors else "ran"})


SPEC = ModuleSpec("s", ModuleConfig, (Note, Answer, Look, Change, Drop, Setup, ReadsThenChanges))


def dispatcher(tenant, store=None, **kwargs) -> Dispatcher:
    d = Dispatcher(tenant, {}, store or NullRunStore(), **kwargs)
    d.register(SPEC)
    return d


def test_a_dispatcher_is_named_by_the_session_it_is_given_or_by_its_own_id(tenant):
    given = "01JFAKESESSI0N0000000000AB"
    assert dispatcher(tenant, session_id=given).session_id == given
    own, other = dispatcher(tenant).session_id, dispatcher(tenant).session_id
    assert own != other
    assert len(own) == 26 and set(own) <= ULID_CHARS


def test_a_session_call_runs_a_child_only_operation_as_the_session(tenant, store):
    d = dispatcher(tenant, store, session_id="01JFAKESESSI0N0000000000AB")
    result = d.session_call("s.note")
    assert result.ok
    assert dict(result.report) == {"caller": SESSION_CALLER, "session": d.session_id}
    assert store.started_runs[0]["caller"] == SESSION_CALLER
    assert store.started_runs[0]["parent_run_id"] is None
    assert d.dispatch("s.note").errors[0].code == "CHILD_ONLY"  # only the session runs it


def test_a_session_call_refuses_a_child_only_operation_the_session_does_not_run(tenant, store):
    """`session_call` has no parent call: only what the session runs for itself
    (`session_runs`) runs there. Any other child-only operation (the vault's secret, say)
    needs a module's handler as its caller, whichever way a notebook reaches the Dispatcher."""
    d = dispatcher(tenant, store)
    (e,) = d.session_call("s.answer").errors
    assert (e.code, e.category) == ("CHILD_ONLY", ErrorCategory.PERMISSION)
    assert "s.answer" in e.message and e.hint
    assert store.events == []  # refused before anything ran: not recorded


def test_a_session_call_refuses_what_is_not_child_only_and_never_raises(tenant, store):
    d = dispatcher(tenant, store)
    (e,) = d.session_call("s.look").errors
    assert (e.code, e.category) == ("NOT_CHILD_ONLY", ErrorCategory.INTERNAL)
    assert "s.look" in e.message and "dispatch" in e.hint
    assert store.events == []  # refused before anything ran: not recorded
    assert d.session_call("s.nope").errors[0].code == "UNKNOWN_OPERATION"
    d.close()
    assert d.session_call("s.note").errors[0].code == "DISPATCHER_CLOSED"


def test_a_read_only_tenant_runs_s0_and_refuses_s1_and_s2(tenant, store):
    personal = replace(tenant, name="personal", read_only=True)
    d = dispatcher(personal, store)
    assert d.dispatch("s.look").ok
    for operation in ("s.change", "s.drop"):
        (e,) = d.dispatch(operation).errors
        assert (e.code, e.category) == ("PERSONAL_READ_ONLY", ErrorCategory.PERMISSION)
        assert operation in e.message and "promote" in e.hint
    assert [event[2] for event in store.events if event[0] == "started"] == ["s.look"]


def test_a_child_that_would_change_a_read_only_tenant_is_refused_too(tenant):
    d = dispatcher(replace(tenant, name="personal", read_only=True))
    assert dict(d.dispatch("s.reads").report) == {"child": "PERSONAL_READ_ONLY"}
    assert dict(dispatcher(tenant).dispatch("s.reads").report) == {"child": "ran"}


def test_read_only_refuses_what_needs_no_tenant_too(tenant):
    """A handler that needs no tenant still gets the read-only context: it may not change it."""
    d = dispatcher(replace(tenant, name="personal", read_only=True))
    assert d.dispatch("s.setup").errors[0].code == "PERSONAL_READ_ONLY"
    assert dispatcher(tenant).dispatch("s.setup").ok
    assert dispatcher(None).dispatch("s.setup").ok
