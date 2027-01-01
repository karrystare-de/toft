"""`Registry` by itself: what is registered, which spec is refused, and what an unknown name is
told. Each rule's own cases are in `test_register.py`, `test_tally.py` and `test_connectors.py`,
through the Dispatcher."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from toft.core.config import ConnectorConfig, ModuleConfig
from toft.core.params import Params
from toft.dispatch import (
    Grants,
    Handler,
    HandlerError,
    ModuleSpec,
    NameSource,
    Outcome,
    Request,
    Shortcut,
    Tallied,
    connector_schema_handler,
)
from toft.dispatch._registry import Registry
from toft.dispatch.grants import IN_MAIN, CallRules


class Lock:
    """The lock a registry is given, which counts how often it is taken. Like the Dispatcher's it
    may be taken by who has it."""

    taken = 0

    def __enter__(self) -> None:
        self.taken += 1

    def __exit__(self, *exc_info: object) -> None:
        pass


def registry(
    *specs: ModuleSpec,
    configs: dict[str, ModuleConfig] | None = None,
    rules: CallRules = IN_MAIN,
    lock: Lock | None = None,
) -> Registry:
    made = Registry(configs or {}, rules=rules, lock=lock or Lock())
    for spec in specs:
        made.register(spec)
    return made


def op(name: str, **declared: object) -> type[Handler]:
    """A handler named `name`, of the module that the name begins with unless it is `declared`."""

    def on_handle(self: Handler, request: Request) -> Outcome:
        return Outcome()

    body = {
        "__doc__": f"What {name} does.", "name": name, "module": name.partition(".")[0],
        "safety_tier": "S0", "on_handle": on_handle,
    }  # fmt: skip
    return type("Op", (Handler,), body | declared)


def module(name: str, *handlers: type[Handler], **said: object) -> ModuleSpec:
    return ModuleSpec(name, ModuleConfig, handlers, **said)


@dataclass(frozen=True, kw_only=True)
class Settings(ConnectorConfig):
    fetch_rows: int = 100


@dataclass(frozen=True, kw_only=True)
class NeedsHost(ConnectorConfig):
    host: str


@dataclass(frozen=True, kw_only=True)
class WordParams(Params):
    json: str = ""


@dataclass(frozen=True, kw_only=True)
class DropParams(Params):
    name: str = field(default="", metadata={"deletes_for_good": ("drop",)})


def newest(dispatch: object, complete: str) -> str:
    return "newest"


ECHO, WRITE = op("a.echo"), op("a.write", safety_tier="S1", hidden=True)
A = module("a", ECHO, WRITE)
LAST = {"@last": Shortcut({"table"}, newest)}
# one module that has all that no second one may have
FIRST = module(
    "first",
    op("first.list"),
    connector_schema_handler("first"),
    executor=lambda context: None,
    names={"thing": NameSource("first.list", key="things")},
    shortcuts=LAST,
    connector_configs={"oracle": Settings},
)


# -- what is registered ------------------------------------------------------------------------


def test_it_gives_what_was_registered():
    held = registry(FIRST, A)
    assert held.modules() == [FIRST, A]  # in the order they came
    assert held.spec("a") is A and held.executor_module() == "first"
    assert held.handler("a.echo") is ECHO and held.find("a.write") is WRITE
    listed = {o.name: o for o in held.operations()}
    assert list(listed) == ["a.echo", "a.write", "first.connector_schema", "first.list"]
    assert listed["a.echo"].help == "What a.echo does." and listed["a.write"].hidden


def test_an_empty_one_has_nothing():
    held = registry()
    assert held.modules() == [] and held.operations() == []
    assert held.executor_module() is None and held.find("a.echo") is None


def test_what_it_gives_is_no_way_into_it():
    held = registry(A)
    held.modules().clear()
    held.operations().clear()
    assert held.modules() == [A] and len(held.operations()) == 2


# -- a name that is not registered -------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "hint"),
    [
        ("a.ehco", "Did you mean `a.echo`? Operations in `a`: a.echo, a.write."),
        ("a.zzzz", "Operations in `a`: a.echo, a.write."),
        ("ehco", "Did you mean `a.echo`? Modules: a, bare."),
        ("storage.write_parquet", "storage.write_parquet moved: use files.write "
                                  "(s.files.write(table, ...))"),
    ],
)  # fmt: skip
def test_an_unknown_operation_is_told_what_is_near(name, hint):
    with pytest.raises(HandlerError) as refused:
        registry(A, module("bare")).handler(name)
    assert refused.value.code == "UNKNOWN_OPERATION"
    assert refused.value.message == f"unknown operation {name!r}"
    assert refused.value.hint == hint


def test_an_unknown_operation_of_none_says_that_there_is_no_module():
    with pytest.raises(HandlerError) as refused:
        registry().handler("a.echo")
    assert refused.value.hint == "Modules: (none registered)."


def test_an_unknown_module_is_told_what_is_near():
    with pytest.raises(HandlerError) as refused:
        registry(A, module("lookups")).spec("lokups")
    assert refused.value.code == "UNKNOWN_MODULE"
    assert refused.value.hint == "Did you mean `lookups`? Modules: a, lookups."


# -- in a runtime ------------------------------------------------------------------------------


IN_RUNTIME = Grants("a.echo", "RUN", "temp/RUN")


def test_in_a_runtime_an_unknown_operation_was_not_granted():
    """It has only what its ticket needs, so it can't say what there is."""
    with pytest.raises(HandlerError) as refused:
        registry(A, rules=IN_RUNTIME).handler("a.ehco")
    assert refused.value.code == "NOT_GRANTED"
    assert "a.echo" not in f"{refused.value.message} {refused.value.hint}"


def test_in_a_runtime_who_says_the_days_may_be_missing():
    """There an operation of main's is a stand-in, and no screen asks for a day."""
    days = module("b", op("b.load", days_by="b.days"))
    assert registry(days, rules=IN_RUNTIME).modules() == [days]
    with pytest.raises(HandlerError, match="days said by 'b.days'"):
        registry(days)


# -- what is refused ---------------------------------------------------------------------------


REFUSED = {
    "MODULE_EXISTS": module("first"),
    "MODULE_NAME_RESERVED": module("session"),
    "MODULE_SCOPE_RESERVED": module("b", owns_scope=True, scope="runtimes/b"),
    "EXECUTOR_EXISTS": module("b", executor=lambda context: None),
    "NAME_SOURCE_EXISTS": module("b", names={"thing": NameSource("b.list", key="things")}),
    "SHORTCUT_UNKNOWN": module("b", shortcuts={"@newest": LAST["@last"]}),
    "SHORTCUT_EXISTS": module("b", shortcuts=LAST),
    "INVALID_CONFIG": ModuleSpec("odd", Settings, ()),  # type: ignore[arg-type]
    "HANDLER_MODULE_MISMATCH": module("b", op("b.good"), op("b.bad", module="a")),
    "HANDLER_NAME_INVALID": module("b", op("b.good"), op("b.Bad")),
    "INVALID_SAFETY_TIER": module("b", op("b.good"), op("b.bad", safety_tier="S3")),
    "INVALID_RUNS_IN": module("b", op("b.good"), op("b.bad", runs_in="cloud")),
    "INVALID_READS_ONLY": module("b", op("b.good"), op("b.bad", reads_only=True, safety_tier="S1")),
    "INVALID_CHANGES_TENANT": module("b", op("b.good"), op("b.bad", changes_tenant=False)),
    "INVALID_PLANNED_IN_MAIN": module("b", op("b.good"), op("b.bad", may_be_job=True)),
    "PARAM_NAME_RESERVED": module("b", op("b.good"), op("b.bad", params_cls=WordParams)),
    "INVALID_DELETES_FOR_GOOD": module("b", op("b.good"), op("b.bad", params_cls=DropParams)),
    "OPERATION_EXISTS": module("b", op("b.good"), op("b.good")),
    # and what is asked of the module as a whole, once each of its handlers passed
    "DOCTOR_INVALID": module("b", op("b.doctor", hidden=True)),
    "INVALID_ENDS_WITH": module("b", op("b.run", planned_in_main=True, ends_with="b.end")),
    "INVALID_TALLY": module("b", op("b.tally"), tally=Tallied("b.tally")),
    "INVALID_DAYS_BY": module("b", op("b.load", days_by="b.load")),
    "CONNECTOR_SCHEMA_MISSING": module("b", op("b.good"), connector_configs={"b": Settings}),
    "CONNECTOR_FIELD_WITHOUT_DEFAULT": module(
        "b", connector_schema_handler("b"), connector_configs={"b": NeedsHost}
    ),
    "PLATFORM_EXISTS": module(
        "b", connector_schema_handler("b"), connector_configs={"oracle": Settings}
    ),
}


@pytest.mark.parametrize("code", REFUSED)
def test_a_refused_module_leaves_nothing_of_it(code):
    """Whichever rule refuses it, the first or the last that is asked."""
    held = registry(FIRST, configs={"odd": ModuleConfig()})
    operations = held.operations()
    for _ in range(2):  # a second try is told the same
        with pytest.raises(HandlerError) as refused:
            held.register(REFUSED[code])
        assert refused.value.code == code and refused.value.hint
    assert held.modules() == [FIRST] and held.operations() == operations
    assert held.find("b.good") is None
    held.register(module("b", op("b.good")))  # so neither the name nor the operation is taken


@pytest.mark.parametrize(
    ("twice_wrong", "code"),
    [
        # the spec itself before its handlers, and the handlers before the module as a whole
        (module("session", op("session.Bad")), "MODULE_NAME_RESERVED"),
        (module("b", op("b.doctor", hidden=True), op("b.Bad")), "HANDLER_NAME_INVALID"),
        (module("first", owns_scope=True, scope="runtimes"), "MODULE_SCOPE_RESERVED"),
        (module("b", connector_configs={"oracle": Settings}), "CONNECTOR_SCHEMA_MISSING"),
    ],
)
def test_of_two_faults_the_first_is_told(twice_wrong, code):
    with pytest.raises(HandlerError) as refused:
        registry(FIRST).register(twice_wrong)
    assert refused.value.code == code


@pytest.mark.parametrize(
    ("name", "hint"),
    [
        ("first", "Register each module once per Dispatcher."),
        ("session", "`session` is the caller of what a session runs for itself (its temp sweep); "
                    "give the module another name."),
    ],
)  # fmt: skip
def test_a_name_that_no_module_may_take_says_why(name, hint):
    with pytest.raises(HandlerError) as refused:
        registry(FIRST).register(module(name))
    assert refused.value.hint == hint


# -- its lock ----------------------------------------------------------------------------------


def test_it_takes_the_lock_it_was_given():
    lock = Lock()
    held = registry(lock=lock)
    for ask in (
        lambda: held.register(A), held.modules, held.operations, held.executor_module,
        lambda: held.handler("a.echo"), lambda: held.spec("a"),
    ):  # fmt: skip
        before = lock.taken
        ask()
        assert lock.taken > before


def test_a_look_takes_no_lock():
    """Who looks may hold a catalog's lock, and whoever has this one may wait for that."""
    lock = Lock()
    held = registry(A, lock=lock)
    before = lock.taken
    assert held.find("a.echo") is ECHO and held.find("a.ehco") is None
    assert lock.taken == before
