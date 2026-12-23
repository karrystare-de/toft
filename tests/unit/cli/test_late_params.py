"""Commands made from operations with `LateParams` (a kit's script holds them): help, groups
and completion list them unread; naming one reads its own params, and one whose params can't
be read says why, in its help and when it is run."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from toft import modules
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Handler, LateParams, ModuleSpec, Outcome
from toft.modules import MANAGING


@dataclass(frozen=True, kw_only=True)
class PaintParams(Params):
    colour: str = field(metadata={"help": "Its colour.", "positional": True})
    coats: int = field(default=1, metadata={"help": "How many."})


@pytest.fixture
def reads(monkeypatch) -> list[str]:
    """The kits whose params were read, in a module of two such kits and one operation that
    has its own."""
    read: list[str] = []

    def params_of(name: str) -> LateParams:
        def load() -> type[Params]:
            read.append(name)
            if name == "broken":
                raise HandlerError(
                    ErrorCategory.UNSUPPORTED, "KIT_NOT_READY", "broken has no interface", "Wait."
                )
            return PaintParams

        return LateParams(load)

    def on_handle(self, request):
        return Outcome(report={"colour": request.params.colour, "coats": request.params.coats})

    def kit(name: str, params) -> type[Handler]:
        given = {"name": f"kits.{name}", "module": "kits", "safety_tier": "S0"}
        given |= {"needs_tenant": False, "params_cls": params, "on_handle": on_handle}
        return type("Kit", (Handler,), {"__doc__": f"Use {name}.", **given})

    kits = (kit("paint", params_of("paint")), kit("broken", params_of("broken")))
    spec = ModuleSpec("kits", ModuleConfig, (*kits, kit("own", PaintParams)))
    monkeypatch.setattr(modules, "MODULES", (*MANAGING, spec), raising=False)
    return read


def test_help_groups_and_completion_read_no_late_params(run, reads, capsys):
    with pytest.raises(SystemExit):
        run("--help")
    out = capsys.readouterr().out
    assert "own and 2 more" in " ".join(out.split())  # its own, then how many kits it has

    with pytest.raises(SystemExit):
        run("kits", "--help")
    out = capsys.readouterr().out
    assert "Use paint." in out and "Use broken." in out

    assert run("tenant", "list")[0] == 0
    _, out, _ = run("_complete", "kits", "")
    assert {"paint", "broken", "own"} <= set(out.split())
    assert reads == []


def test_naming_an_operation_reads_its_own_params_only(run, reads, capsys):
    with pytest.raises(SystemExit):
        run("kits", "paint", "--help")
    assert "Its colour." in capsys.readouterr().out and set(reads) == {"paint"}

    code, out, err = run("kits", "paint", "red", "--coats", "2")
    assert (code, set(reads)) == (0, {"paint"}), err
    assert "red" in out and "2" in out

    _, out, _ = run("_complete", "kits", "paint", "--co")
    assert "--coats" in out and set(reads) == {"paint"}

    code, _, err = run("kits", "paint", "red", "--coat", "2")
    assert code == 2 and "Did you mean `--coats`?" in err


def test_one_whose_params_cannot_be_read_says_why(run, reads, capsys):
    with pytest.raises(SystemExit) as stopped:
        run("kits", "broken", "--help")
    out = " ".join(capsys.readouterr().out.split())
    assert stopped.value.code == 0
    assert "Use broken." in out and "broken has no interface. Wait." in out

    # the words it can't know yet are not called unknown flags, nor shown
    code, out, err = run("kits", "broken", "secret-word", "--colour", "red")
    assert code != 0 and "KIT_NOT_READY" in err and "Wait." in err
    assert "secret-word" not in out + err
    code, out, _ = run("--json", "kits", "broken")
    assert code != 0 and '"KIT_NOT_READY"' in out
