"""`Dispatcher.register`: what a module and its handlers must declare, and each refusal."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from toft.core import params
from toft.core.config import Config, ModuleConfig
from toft.core.params import Params
from toft.dispatch import (
    CLI_COMMANDS,
    RUNTIMES_FOLDER,
    Dispatcher,
    Handler,
    HandlerError,
    ModuleSpec,
    NameSource,
    NullRunStore,
    Outcome,
    Request,
    Shortcut,
    dispatcher,
    is_doctor,
)


class Echo(Handler):
    """Echo."""

    name = "a.echo"
    module = "a"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()


class Write(Handler):
    """Write."""

    name = "a.write"
    module = "a"
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()


def handler(name: str = "y.x", module: str = "y", **attrs: object) -> type[Handler]:
    """A handler class with the given attributes (a bad one, for most tests here)."""

    def on_handle(self: Handler, request: Request) -> Outcome:
        return Outcome()

    body = {"__doc__": "x", "name": name, "module": module, "safety_tier": "S0"}
    return type("Op", (Handler,), {**body, **attrs, "on_handle": on_handle})


def refused(spec: ModuleSpec, code: str, d: Dispatcher | None = None) -> HandlerError:
    d = d or Dispatcher(None, {}, NullRunStore())
    with pytest.raises(HandlerError) as e:
        d.register(spec)
    assert e.value.code == code
    assert e.value.hint  # QoL: every refusal says how to fix it
    return e.value


def test_register_takes_a_module_and_its_handlers():
    d = Dispatcher(None, {}, NullRunStore())
    spec = ModuleSpec("a", ModuleConfig, (Echo, Write))
    d.register(spec)
    assert d.modules() == [spec]


def test_a_handler_is_checked_once_and_a_bad_one_refused_each_time(monkeypatch):
    """Each session registers toft's hundreds of handlers more than once, so what is found of a
    class is kept."""
    checked: list[str] = []
    monkeypatch.setattr(dispatcher, "refuse_reserved_params", lambda name, _: checked.append(name))
    good = ModuleSpec("y", ModuleConfig, (handler(),))
    for _ in range(3):
        Dispatcher(None, {}, NullRunStore()).register(good)
    assert checked == ["y.x"]
    bad = ModuleSpec("y", ModuleConfig, (handler(runs_in="cloud"),))
    for _ in range(3):
        refused(bad, "INVALID_RUNS_IN")
    # a class is checked again for another module: it says which one it is of
    refused(ModuleSpec("z", ModuleConfig, good.handlers), "HANDLER_MODULE_MISMATCH")


def test_another_runs_in_is_refused():
    e = refused(ModuleSpec("y", ModuleConfig, (handler(runs_in="cloud"),)), "INVALID_RUNS_IN")
    assert "'cloud'" in e.message and "main, runtime" in e.hint


@pytest.mark.parametrize("tier", ["S9", "s0", None])
def test_an_unknown_safety_tier_is_refused(tier):
    e = refused(ModuleSpec("y", ModuleConfig, (handler(safety_tier=tier),)), "INVALID_SAFETY_TIER")
    assert "S0, S1, S2" in e.hint


@pytest.mark.parametrize("fact", [{"safety_tier": "S1"}, {"runs_in": "runtime"}])
def test_one_that_says_it_only_reads_is_s0_and_runs_in_main(fact):
    """It may run with recording off, so what changes something or starts a job can't say so."""
    reads = {"safety_tier": "S0", "reads_only": True}
    e = refused(ModuleSpec("y", ModuleConfig, (handler(**reads | fact),)), "INVALID_READS_ONLY")
    assert "S0" in e.message and "main" in e.message
    Dispatcher(None, {}, NullRunStore()).register(
        ModuleSpec("y", ModuleConfig, (handler(**reads),))
    )


def test_only_the_tenants_module_says_that_it_never_changes_its_tenant():
    """An archived tenant runs such an operation, whatever its tier."""
    e = refused(
        ModuleSpec("y", ModuleConfig, (handler(changes_tenant=False),)), "INVALID_CHANGES_TENANT"
    )
    assert "changes_tenant" in e.hint


@dataclass(frozen=True, kw_only=True)
class Named(Params):
    name: str


@dataclass(frozen=True, kw_only=True)
class NamedOrDry(Named):
    dry_run: bool = False


@dataclass(frozen=True, kw_only=True)
class ByValue(Params):
    act: str = field(
        default="show", metadata={"asks_first": {"drop": "Gone."}, "deletes_for_good": ("drop",)}
    )


@pytest.mark.parametrize(
    "said",
    [
        {"params_cls": Named, "asks_first": "It is gone.", "deletes_for_good": ()},
        {"params_cls": NamedOrDry, "deletes_for_good": ()},  # it does not say what is lost
        {"params_cls": ByValue},
    ],
)
def test_what_deletes_for_good_can_say_first_what_would_go(said):
    """A terminal shows its dry run above the question, and asks with its sentence."""
    e = refused(ModuleSpec("y", ModuleConfig, (handler(**said),)), "INVALID_DELETES_FOR_GOOD")
    assert "dry_run" in e.hint and "asks_first" in e.hint
    whole = {"params_cls": NamedOrDry, "asks_first": "It is gone.", "deletes_for_good": ()}
    Dispatcher(None, {}, NullRunStore()).register(
        ModuleSpec("y", ModuleConfig, (handler(**whole),))
    )


def test_a_handler_of_another_module_is_refused():
    e = refused(ModuleSpec("z", ModuleConfig, (Echo,)), "HANDLER_MODULE_MISMATCH")
    assert "module = 'z'" in e.hint


def test_a_second_module_of_one_name_is_refused():
    d = Dispatcher(None, {}, NullRunStore())
    d.register(ModuleSpec("a", ModuleConfig, (Echo,)))
    refused(ModuleSpec("a", ModuleConfig, (Write,)), "MODULE_EXISTS", d)


def test_a_second_operation_of_one_name_is_refused():
    twice = ModuleSpec("a", ModuleConfig, (Echo, handler("a.echo", "a")))
    e = refused(twice, "OPERATION_EXISTS")
    assert "a.echo" in e.message
    # another module can't take the name: its own name must start with its module
    d = Dispatcher(None, {}, NullRunStore())
    d.register(ModuleSpec("a", ModuleConfig, (Echo,)))
    refused(ModuleSpec("b", ModuleConfig, (handler("a.echo", "b"),)), "HANDLER_NAME_INVALID", d)


def test_a_refused_module_registers_nothing():
    d = Dispatcher(None, {}, NullRunStore())
    refused(
        ModuleSpec("a", ModuleConfig, (Echo, handler("a.bad", "a", runs_in="x"))),
        "INVALID_RUNS_IN",
        d,
    )
    d.register(ModuleSpec("a", ModuleConfig, (Echo,)))  # neither `a` nor `a.echo` was kept
    assert [m.name for m in d.modules()] == ["a"]


def test_a_module_names_the_complete_types_it_lists():
    d = Dispatcher(None, {}, NullRunStore())
    listed = NameSource("a.echo", key="echoes", where={"status": "active"})
    d.register(ModuleSpec("a", ModuleConfig, (Echo,), names={"echo": listed}))
    (spec,) = d.modules()
    assert spec.names["echo"] == listed and dict(listed.where) == {"status": "active"}
    with pytest.raises(TypeError):
        spec.names["other"] = listed  # read-only, like connector_configs


def test_a_name_source_runs_with_no_params_unless_it_names_the_fields_it_needs():
    assert NameSource("a.echo", key="x").given == ()
    tasks = NameSource("a.tasks", key="tasks", given=("scope",))
    d = Dispatcher(None, {}, NullRunStore())
    d.register(ModuleSpec("a", ModuleConfig, (Echo,), names={"task": tasks}))
    (spec,) = d.modules()
    assert spec.names["task"].given == ("scope",)
    with pytest.raises(AttributeError):
        tasks.given = ()  # type: ignore[misc]  # frozen


def test_a_name_source_passes_the_params_it_names_read_only():
    profiles = NameSource("a.find", key="found", params={"type": "profile"})
    assert NameSource("a.echo", key="x").params == {}
    assert dict(profiles.params) == {"type": "profile"}
    with pytest.raises(TypeError):
        profiles.params["type"] = "other"  # type: ignore[index]  # read-only, like where


def test_a_second_module_naming_one_complete_type_is_refused():
    d = Dispatcher(None, {}, NullRunStore())
    source = NameSource("a.echo", key="x")
    d.register(ModuleSpec("a", ModuleConfig, (Echo,), names={"echo": source}))
    twice = ModuleSpec("b", ModuleConfig, (), names={"echo": NameSource("b.list", key="x")})
    e = refused(twice, "NAME_SOURCE_EXISTS", d)
    assert "'echo'" in e.message and "`a`" in e.hint
    assert [m.name for m in d.modules()] == ["a"]


def newest(dispatch, complete: str) -> str:
    return "newest"


def test_a_module_fills_the_shortcuts_it_keeps_the_names_of():
    d = Dispatcher(None, {}, NullRunStore())
    last = Shortcut({"table"}, newest)
    d.register(ModuleSpec("a", ModuleConfig, (Echo,), shortcuts={"@last": last}))
    (spec,) = d.modules()
    assert spec.shortcuts["@last"].types == frozenset({"table"})
    with pytest.raises(TypeError):
        spec.shortcuts["@last-run"] = last  # read-only, like names


def test_a_shortcut_toft_does_not_have_is_refused():
    e = refused(
        ModuleSpec("a", ModuleConfig, (), shortcuts={"@newest": Shortcut({"t"}, newest)}),
        "SHORTCUT_UNKNOWN",
    )
    assert "'@newest'" in e.message and "@last, @last-run" in e.hint


def test_a_second_module_filling_one_shortcut_is_refused():
    d = Dispatcher(None, {}, NullRunStore())
    d.register(ModuleSpec("a", ModuleConfig, (), shortcuts={"@last": Shortcut({"t"}, newest)}))
    twice = ModuleSpec("b", ModuleConfig, (), shortcuts={"@last": Shortcut({"u"}, newest)})
    e = refused(twice, "SHORTCUT_EXISTS", d)
    assert "@last" in e.message and "`a`" in e.hint
    assert [m.name for m in d.modules()] == ["a"]


def test_no_module_may_be_named_session():
    e = refused(ModuleSpec("session", ModuleConfig, ()), "MODULE_NAME_RESERVED")
    assert "session" in e.message


@pytest.mark.parametrize("name", CLI_COMMANDS)
def test_no_module_may_take_the_name_of_a_command_of_toft_s_own(name):
    """`toft completion`, `toft doctor` and `toft console` sit beside the modules' command
    groups: a module of that name would make every command fail to parse."""
    e = refused(ModuleSpec(name, ModuleConfig, ()), "MODULE_NAME_RESERVED")
    assert f"toft {name}" in e.message and "another name" in e.hint
    assert set(CLI_COMMANDS) == {
        "completion", "doctor", "console", "use", "today", "capture", "log",
    }  # fmt: skip


@pytest.mark.parametrize(
    ("name", "scope"), [("runtimes", None), ("notes", "runtimes"), ("notes", "runtimes/x")]
)
def test_no_module_keeps_its_scope_at_or_in_the_runtimes_folder(name, scope):
    """`runtimes/` holds the runtimes and the package store, and is no scope: a module's own
    scope there would take the name the runtimes module makes them under."""
    spec = ModuleSpec(name, ModuleConfig, (), owns_scope=True, scope=scope)
    e = refused(spec, "MODULE_SCOPE_RESERVED")
    assert RUNTIMES_FOLDER == "runtimes" and "'runtimes'" in e.message
    assert "scope=" in e.hint


@pytest.mark.parametrize("scope", ["runtimes-2", "my-runtimes", "runtime"])
def test_a_scope_named_like_the_runtimes_folder_registers(scope):
    d = Dispatcher(None, {}, NullRunStore())
    d.register(ModuleSpec("notes", ModuleConfig, (), owns_scope=True, scope=scope))
    d.register(ModuleSpec("runtimes", ModuleConfig, ()))  # owning no scope, it registers too
    assert [m.name for m in d.modules()] == ["notes", "runtimes"]


@dataclass(frozen=True, kw_only=True)
class Opts(Config):
    pretty: bool = False


@dataclass(frozen=True, kw_only=True)
class TenantParams(Params):
    tenant: str


@dataclass(frozen=True, kw_only=True)
class VersionParams(Params):
    version_: int = 1  # `version_` is --version on the CLI


@dataclass(frozen=True, kw_only=True)
class FineParams(Params):
    json: Opts | dict = field(default_factory=dict)  # an option block: --json-opts
    help: str = field(default="", metadata={"internal": True})  # never on the CLI


@pytest.mark.parametrize(
    ("params_cls", "flag"), [(TenantParams, "--tenant"), (VersionParams, "--version")]
)
def test_a_param_named_like_a_global_flag_is_refused(params_cls, flag):
    spec = ModuleSpec("y", ModuleConfig, (handler(params_cls=params_cls),))
    e = refused(spec, "PARAM_NAME_RESERVED")
    assert flag in e.message and "Rename" in e.hint


def test_a_params_class_is_searched_for_global_flags_once_in_a_process(monkeypatch):
    """Every session registers every module, in a Dispatcher of its own: what depends on the
    class alone is not worked out again. A class that is refused is refused each time."""

    @dataclass(frozen=True, kw_only=True)
    class Asked(Params):
        name: str

    looked = []
    real = params.describe
    monkeypatch.setattr(params, "describe", lambda cls: looked.append(cls) or real(cls))
    for _ in range(3):
        d = Dispatcher(None, {}, NullRunStore())
        d.register(ModuleSpec("y", ModuleConfig, (handler(params_cls=Asked),)))
    assert looked == [Asked]
    bad = ModuleSpec("y", ModuleConfig, (handler(params_cls=TenantParams),))
    first, again = (refused(bad, "PARAM_NAME_RESERVED") for _ in range(2))
    assert first is not again and first.message == again.message


def test_an_option_block_or_an_internal_field_may_take_a_global_flags_name():
    d = Dispatcher(None, {}, NullRunStore())
    d.register(ModuleSpec("y", ModuleConfig, (handler(params_cls=FineParams),)))


@dataclass(frozen=True, kw_only=True)
class AConfig(ModuleConfig):
    depth: int = 1


def test_a_config_of_another_class_is_refused():
    d = Dispatcher(None, {"a": ModuleConfig()}, NullRunStore())
    e = refused(ModuleSpec("a", AConfig, (Echo,)), "INVALID_CONFIG", d)
    assert "AConfig" in e.hint


@dataclass(frozen=True, kw_only=True)
class ValueParams(Params):
    value: int


@dataclass(frozen=True, kw_only=True)
class CheckParams(Params):
    check: bool = False


@dataclass(frozen=True, kw_only=True)
class FromCliParams(Params):
    from_cli: str = ""


@dataclass(frozen=True, kw_only=True)
class InternalValueParams(Params):
    value: str = field(default="", metadata={"internal": True})  # a child can't pass it either


@pytest.mark.parametrize(
    ("params_cls", "name"),
    [
        (ValueParams, "value"),
        (CheckParams, "check"),
        (FromCliParams, "from_cli"),
        (InternalValueParams, "value"),
    ],
)
def test_a_param_named_like_a_keyword_of_dispatch_is_refused(params_cls, name):
    """`dispatch(op, value=..., from_cli=...)` and `context.dispatch(op, value=..., check=...)`
    take these themselves: such a param could never be passed."""
    e = refused(
        ModuleSpec("y", ModuleConfig, (handler(params_cls=params_cls),)), "PARAM_NAME_RESERVED"
    )
    assert f"`{name}`" in e.message and "Rename" in e.hint
    assert "value, check, from_cli" in e.hint


@pytest.mark.parametrize(
    ("name", "said"),
    [
        ("b.x", "`y.x`"),  # another module's prefix: the fix keeps the operation
        ("nodot", "`y.<operation>`"),
        ("y.", "`y.<operation>`"),
        ("y.x.z", "`y.<operation>`"),
        ("y.Fetch-All", "`y.<operation>`"),
        (5, "`y.<operation>`"),
    ],
)
def test_a_name_that_is_not_module_dot_operation_is_refused(name, said):
    e = refused(ModuleSpec("y", ModuleConfig, (handler(name=name),)), "HANDLER_NAME_INVALID")
    assert said in e.hint and "lower-case letters, digits and `_`" in e.hint


def test_a_handler_without_a_name_is_refused():
    class Nameless(Handler):
        """x"""

        module = "y"
        safety_tier = "S0"

        def on_handle(self, request: Request) -> Outcome:
            return Outcome()

    e = refused(ModuleSpec("y", ModuleConfig, (Nameless,)), "HANDLER_NAME_INVALID")
    assert "Nameless has no name" in e.message


def test_a_good_name_takes_digits_and_underscores():
    d = Dispatcher(None, {}, NullRunStore())
    d.register(ModuleSpec("y", ModuleConfig, (handler(name="y.fetch_all2"),)))


# -- the module's doctor: what `toft doctor` runs ----------------------------------------------


@dataclass(frozen=True, kw_only=True)
class DoctorParams(Params):
    repair: bool = field(default=False, metadata={"help": "Fix what it finds."})


@dataclass(frozen=True, kw_only=True)
class NeedsParams(Params):
    name: str = field(metadata={"help": "A name."})


def test_a_modules_doctor_is_its_operation_named_doctor():
    """Nothing names it: `toft doctor` runs every `<module>.doctor`."""
    doc = handler("a.doctor", "a", params_cls=DoctorParams)
    d = Dispatcher(None, {}, NullRunStore())
    d.register(ModuleSpec("a", ModuleConfig, (Echo, doc)))
    assert [o.name for o in d.operations() if is_doctor(o)] == ["a.doctor"]
    assert not hasattr(ModuleSpec("b", ModuleConfig, ()), "doctor")


@pytest.mark.parametrize(
    ("attrs", "why"),
    [
        ({"safety_tier": "S1"}, "S0"),
        ({"runs_in": "runtime"}, "main"),
        ({"child_only": True}, "child-only"),
        ({"hidden": True}, "hidden"),
        ({"params_cls": NeedsParams}, "`name`"),
    ],
)
def test_a_doctor_toft_doctor_could_not_run_as_is_is_refused(attrs, why):
    """`toft doctor` runs each doctor with no params, in main and offline, in an archived
    tenant too: a doctor is S0, runs in main, is on the CLI, and every param has a default."""
    doc = handler("a.doctor", "a", **attrs)
    d = Dispatcher(None, {}, NullRunStore())
    e = refused(ModuleSpec("a", ModuleConfig, (doc,)), "DOCTOR_INVALID", d)
    assert "a.doctor" in e.message and why in e.message and "--repair" in e.hint
    assert d.modules() == []
    # an operation named doctor of another module's name is no doctor of this one
    d.register(ModuleSpec("b", ModuleConfig, (handler("b.doctors", "b", **attrs),)))
