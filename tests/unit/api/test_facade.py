"""Facades: one per command group, whose methods have real keyword-only signatures and the
fields' help as their docstring, so Jupyter's `?` and Tab work; and the error a failed call
raises."""

from __future__ import annotations

import _thread
import inspect
import pickle
import queue
import sys
import warnings
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Literal

import pytest

from toft.api import Facade, Item, OperationError, Rows, command_groups, method_name, raise_or_warn
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError, Place
from toft.core.params import Params
from toft.dispatch import (
    Dispatcher,
    Handler,
    LateParams,
    ModuleSpec,
    NullRunStore,
    Outcome,
    Request,
)


@dataclass(frozen=True, kw_only=True)
class SayParams(Params):
    text: str = field(metadata={"help": "What to say.", "positional": True})
    times: int = field(default=1, metadata={"help": "How often."})
    mode: Literal["loud", "soft"] = field(default="soft", metadata={"help": "How."})
    token: str = field(default="", metadata={"help": "A token.", "secret": True})
    hidden_note: str = field(default="", metadata={"internal": True})


def _op(op: str, params: type[Params] = Params, **attrs: object) -> type[Handler]:
    def on_handle(self: Handler, request: Request) -> Outcome:
        return Outcome()

    body = {
        "__doc__": f"Do {op}.\n\n    More about it.",
        "name": f"kw.{op}",
        "module": "kw",
        "params_cls": params,
        "safety_tier": "S0",
        "on_handle": on_handle,
    }
    return type("Op", (Handler,), {**body, **attrs})


SAY = _op("say", SayParams)
KW = ModuleSpec(
    "kw",
    ModuleConfig,
    (
        SAY,
        *(_op(o) for o in ("import", "class", "list")),
        _op("secret", hidden=True),
        _op("helper", child_only=True),
    ),
)
with Dispatcher(None, {}, NullRunStore()) as _dispatcher:
    _dispatcher.register(KW)
    OPS = _dispatcher.operations()


def made(run=lambda op, **params: (op, params)) -> dict[str, Facade]:
    return {g: Facade(g, ops.values(), run) for g, ops in command_groups(OPS).items()}


def test_command_groups_hold_the_operations_a_person_calls_by_group_and_name():
    groups = command_groups(OPS)
    assert list(groups) == ["kw"] and sorted(groups["kw"]) == ["class", "import", "list", "say"]
    assert groups["kw"]["say"].name == "kw.say"
    assert command_groups(OPS, needs_tenant=False) == {}  # every kw operation needs a tenant


def test_a_method_has_a_real_keyword_only_signature_from_its_params():
    say = made()["kw"].say
    sig = inspect.signature(say)
    assert list(sig.parameters) == ["text", "times", "mode", "token"]  # internal: left out
    assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in sig.parameters.values())
    assert sig.parameters["text"].default is inspect.Parameter.empty
    assert sig.parameters["times"].default == 1
    assert sig.parameters["mode"].annotation == Literal["loud", "soft"]
    assert sig.return_annotation == Item | Rows


def test_a_method_s_docstring_is_its_help_and_every_field_s_help():
    say = made()["kw"].say
    assert say.__name__ == "say" and say.__qualname__ == "say"
    assert say.__doc__.startswith("Do say.")
    assert "text: What to say." in say.__doc__
    assert "times: How often. (default: 1)" in say.__doc__
    assert "mode: How. (default: 'soft')" in say.__doc__


def test_a_method_runs_its_operation_with_the_params_given():
    assert made()["kw"].say(text="hi", times=2) == ("kw.say", {"text": "hi", "times": 2})


def test_a_keyword_operation_gets_a_trailing_underscore_and_the_cli_keeps_its_name():
    kw = made()["kw"]
    assert {"import_", "class_", "list", "say"} <= set(dir(kw))
    assert kw.import_.__name__ == "import_" and kw.class_.__name__ == "class_"
    assert kw.import_() == ("kw.import", {}) and kw.list() == ("kw.list", {})
    assert method_name("vault.import") == "import_" and method_name("vault.list") == "list"
    with pytest.raises(AttributeError, match=r"Python keyword: call kw\.import_\(\)"):
        getattr(kw, "import")
    assert "import_()" in repr(kw)


def test_hidden_and_child_only_operations_have_no_method():
    kw = made()["kw"]
    assert "secret" not in dir(kw) and "helper" not in dir(kw)
    with pytest.raises(AttributeError):
        kw.secret  # noqa: B018


def test_an_unknown_method_names_the_closest_one_and_every_operation():
    with pytest.raises(AttributeError) as e:
        made()["kw"].sya  # noqa: B018
    assert "Did you mean `say`?" in str(e.value) and "Operations: class_, import_" in str(e.value)


def test_a_facade_lists_its_operations_with_their_signatures_and_help():
    shown = repr(made()["kw"])
    assert shown.splitlines()[0] == "kw:"
    assert "  say(*, text: str, times: int = 1, mode: Literal['loud', 'soft'] = 'soft'" in shown
    assert shown.splitlines()[-1].endswith(")  Do say.")


def test_a_failed_call_raises_an_error_that_carries_code_message_hint_and_result():
    failed = ExecutionResult(
        run_id="R1",
        operation="kw.say",
        status=Status.FAILED,
        errors=(
            Issue(
                "NOPE", "it failed", "Do it right.", ErrorCategory.NOT_FOUND, Place(3, 8, 5), "due"
            ),
        ),
    )
    with pytest.raises(OperationError) as e:
        raise_or_warn(failed, stacklevel=1)
    error = e.value
    assert isinstance(error, HandlerError)
    assert (error.code, error.message, error.hint) == ("NOPE", "it failed", "Do it right.")
    assert error.category is ErrorCategory.NOT_FOUND and error.result is failed
    assert str(error) == "NOPE: it failed\nhint: Do it right."  # a notebook shows the fix
    assert (error.at, error.param) == (Place(3, 8, 5), "due")
    assert pickle.loads(pickle.dumps(error)).code == "NOPE"


WARNED = ExecutionResult(
    run_id="R1",
    operation="kw.say",
    status=Status.SUCCESS,
    warnings=(Issue("CAREFUL", "look out", "Look first."),),
)


def test_a_call_s_warnings_are_python_warnings_with_their_hint():
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        assert raise_or_warn(WARNED, stacklevel=1) is WARNED
    assert [str(w.message) for w in seen] == ["CAREFUL: look out (hint: Look first.)"]


@pytest.mark.parametrize(
    ("module", "shown_at"),
    [
        ("toft.session", "the test"),
        ("toft_fake", "the test"),
        ("toft_fake.facade", "the test"),
        ("toft_report", "itself"),  # a person's own, however it is called
        ("toftology", "itself"),
        ("__main__", "itself"),
    ],
)
def test_a_warning_is_shown_at_the_first_line_that_is_not_toft_s(monkeypatch, module, shown_at):
    monkeypatch.setitem(sys.modules, "toft_fake", SimpleNamespace(MODULE=KW))  # a plugin
    monkeypatch.setitem(sys.modules, "toft_report", SimpleNamespace())
    code = compile("def call(): return raise_or_warn(WARNED, stacklevel=1)", "itself", "exec")
    space = {"__name__": module, "raise_or_warn": raise_or_warn, "WARNED": WARNED}
    exec(code, space)
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        space["call"]()
    assert [w.filename for w in seen] == [__file__ if shown_at == "the test" else "itself"]


@pytest.mark.parametrize("stacklevel", [1, 2, 3, 9])
def test_a_call_with_nothing_in_python_above_it_keeps_its_result(stacklevel):
    """As from `atexit`, or a thread `_thread` starts: a facade's method is the first frame."""
    given: queue.SimpleQueue[object] = queue.SimpleQueue()

    def method() -> None:
        try:
            given.put(raise_or_warn(WARNED, stacklevel=stacklevel))
        except BaseException as exc:
            given.put(exc)

    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        _thread.start_new_thread(method, ())
        assert given.get(timeout=30) is WARNED
    assert [str(w.message) for w in seen] == ["CAREFUL: look out (hint: Look first.)"]


def test_a_name_that_is_nothing_is_looked_for_among_those_of_the_module_s_face_too():
    """`other` is what a module's own face asks for a name it lacks: one list, one suggestion."""
    kw = made()["kw"]
    with pytest.raises(AttributeError) as e:
        kw.other("Mkae", {"Make", "say"})
    assert str(e.value) == (
        "kw has no operation 'Mkae'. Did you mean `Make`? Names: Make, class_, import_, list, say."
    )
    with pytest.raises(AttributeError, match="Operations: class_, import_, list, say.$"):
        _ = kw.sya
    with pytest.raises(AttributeError, match="^none has no operation 'say'.$"):
        _ = Facade("none", (), lambda *a: a).say
    with pytest.raises(AttributeError, match="call kw.class_()"):
        kw.other("class", {"Make"})


def test_a_module_s_own_records_are_shown_as_an_operation_s_are():
    rows = made()["kw"].as_rows([{"a": 1, "b": None}], {"a": int, "b": str})
    assert type(rows) is Rows and list(rows) == [{"a": 1, "b": None}]
    assert rows.to_arrow().schema.field("b").type == "string"


def _late(params: type[Params] | HandlerError, reads: list[str]) -> Facade:
    def load() -> type[Params]:
        reads.append("read")
        if isinstance(params, HandlerError):
            raise params
        return params

    kit = _op("kit", LateParams(load))  # type: ignore[arg-type]
    with Dispatcher(None, {}, NullRunStore()) as d:
        d.register(ModuleSpec("kw", ModuleConfig, (kit, _op("list"))))
        return Facade("kw", d.operations(), lambda operation, **params: (operation, params))


def test_a_late_operation_is_listed_and_called_without_its_params_being_read():
    """Its call goes to the session, which reads them; Tab and the group's repr never do."""
    reads: list[str] = []
    kw = _late(SayParams, reads)

    assert dir(kw) == ["kit", "list"]
    assert "kit(...)  Do kit." in repr(kw)
    assert kw.kit(text="hi") == ("kw.kit", {"text": "hi"})
    assert (kw.kit.__name__, reads) == ("kit", [])


def test_a_late_operations_help_reads_its_params():
    reads: list[str] = []
    kit = _late(SayParams, reads).kit

    assert list(inspect.signature(kit).parameters) == ["text", "times", "mode", "token"]
    assert "text: What to say." in (inspect.getdoc(kit) or "")
    assert reads == ["read"]


def test_a_late_operation_whose_params_cannot_be_read_says_so_in_its_help():
    refused = HandlerError(ErrorCategory.UNSUPPORTED, "KIT_NOT_READY", "no interface", "Wait.")
    kit = _late(refused, []).kit

    assert inspect.getdoc(kit) == "Do kit.\n\nno interface. Wait."
    assert str(inspect.signature(kit)) == "(**params)"
