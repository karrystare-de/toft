"""`Handler.needs_tenant`: an operation that needs a tenant is refused on a Dispatcher without
one (TENANT_REQUIRED); one that does not (the tenant commands) runs there, and an archived
tenant does not refuse it."""

from __future__ import annotations

from dataclasses import replace

from toft.core.config import ModuleConfig
from toft.core.tenant import toft_home
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request


class Write(Handler):
    """Change something in the tenant."""

    name = "a.write"
    module = "a"
    safety_tier = "S1"
    started = 0

    def on_init(self, context) -> None:
        Write.started += 1

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"tenant": self.context.tenant.name})


class Setup(Handler):
    """Change something that needs no tenant, then try a.write as a child."""

    name = "a.setup"
    module = "a"
    safety_tier = "S1"
    needs_tenant = False

    def on_handle(self, request: Request) -> Outcome:
        child = self.context.dispatch("a.write", check=False)
        return Outcome(report={"child": child.errors[0].code if child.errors else "ran"})


SPEC = ModuleSpec("a", ModuleConfig, (Write, Setup))


def test_an_operation_needs_a_tenant_unless_it_says_otherwise():
    assert Handler.needs_tenant is True
    assert (Write.needs_tenant, Setup.needs_tenant) == (True, False)


def test_without_a_tenant_an_operation_that_needs_one_is_refused_and_not_recorded(store):
    Write.started = 0
    d = Dispatcher(None, {}, store)
    d.register(SPEC)
    (e,) = d.dispatch("a.write").errors
    assert e.code == "TENANT_REQUIRED"
    assert "toft --tenant NAME" in e.hint and "toft tenant list" in e.hint
    assert store.events == [] and Write.started == 0  # nothing ran
    assert d.dispatch("a.wrte").errors[0].code == "UNKNOWN_OPERATION"  # that comes first


def test_the_refusal_does_not_read_the_tenant_list():
    """The Dispatcher says how to choose a tenant without opening `tenants.sqlite`: a damaged
    list is not this call's error, and the refusal stays TENANT_REQUIRED."""
    home = toft_home()
    home.mkdir()
    (home / "tenants.sqlite").write_bytes(b"not a database" * 100)
    d = Dispatcher(None, {}, NullRunStore())
    d.register(SPEC)
    (e,) = d.dispatch("a.write").errors
    assert e.code == "TENANT_REQUIRED"
    assert (home / "tenants.sqlite").read_bytes() == b"not a database" * 100


def test_an_operation_that_needs_no_tenant_runs_without_one_and_its_child_is_refused(store):
    d = Dispatcher(None, {}, store)
    d.register(SPEC)
    result = d.dispatch("a.setup")
    assert dict(result.report) == {"child": "TENANT_REQUIRED"}
    # it ran and was recorded; its refused child was not
    assert [event[0] for event in store.events] == ["started", "finished"]
    assert store.started_runs[0]["operation"] == "a.setup"


def test_an_archived_tenant_refuses_only_what_needs_a_tenant(tenant):
    d = Dispatcher(replace(tenant, archived=True), {}, NullRunStore())
    d.register(SPEC)
    assert d.dispatch("a.write").errors[0].code == "TENANT_ARCHIVED"
    # a.setup runs; its child a.write needs the tenant, so it is refused
    assert dict(d.dispatch("a.setup").report) == {"child": "TENANT_ARCHIVED"}


def test_with_a_tenant_an_operation_that_needs_one_runs(tenant):
    d = Dispatcher(tenant, {}, NullRunStore())
    d.register(SPEC)
    assert dict(d.dispatch("a.write").report) == {"tenant": "acme"}
