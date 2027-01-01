"""What the artifacts tests share: the tenants acme and beta (and personal), toft's modules
with two stand-ins registered beside them, and a session in acme.

- `maker` declares the artifact types `report`, `note` and `entry` (whose names may be shared),
  `other` declares `report`, and `writer` `document`, `template` and `initiative`, as docs does. A
  `report` has a stage, and of the documents a `design` has one;
  `<module>.call` child-dispatches any operation (`op`, `args`), so its caller is real. `writer`
  says where a document or a template is, as `THINGS` has it by the artifact's id, or by the
  template's name.
- `maker.touch` reports the artifacts it is given as touched (`ids`), as an operation that
  reads or writes them does: an S0 read, so it also runs at personal from a tenant session.

`ok(result)` gives a success's report; `err(result, code)` a failure's first error, which must
have a hint; `as_(s, who, op, **args)` runs `op` as module `who`; `reg(s, name)` registers a
`report` as maker and gives its id."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest

import toft
from toft import modules
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import (
    Handler,
    ModuleSpec,
    Outcome,
    Request,
    Staged,
    Where,
    Whereabouts,
    WhereaboutsParams,
)
from toft.session import Session

MARKER = "hunter2-marker-secret"  # a secret: it must reach no byte of a catalog


@dataclass(frozen=True, kw_only=True)
class CallParams(Params):
    op: str = field(metadata={"help": "Operation."})
    # the operation's run keeps what the operation's params keep: this one keeps none
    args: dict[str, Any] = field(
        default_factory=dict, metadata={"help": "Its params.", "unrecorded": True}
    )


@dataclass(frozen=True, kw_only=True)
class TouchParams(Params):
    ids: list[str] = field(default_factory=list, metadata={"help": "What it touched."})


def stand_in(
    name: str,
    types: tuple[str, ...],
    shared: tuple[str, ...] = (),
    stages: dict[str, Staged] | None = None,
) -> ModuleSpec:
    """A module whose `<name>.call` child-dispatches an operation, so `caller` is real."""

    class Call(Handler):
        module = name
        params_cls = CallParams
        safety_tier = "S1"

        def on_handle(self, request: Request) -> Outcome:
            p = request.params
            result = self.context.dispatch(p.op, **p.args)
            return Outcome(report=result.report, warnings=result.warnings)

    class Touch(Handler):
        module = name
        params_cls = TouchParams
        safety_tier = "S0"

        def on_handle(self, request: Request) -> Outcome:
            return Outcome(artifacts=tuple(request.params.ids))

    Call.name, Touch.name = f"{name}.call", f"{name}.touch"
    return ModuleSpec(
        name, ModuleConfig, (Call, Touch), artifact_types=types, shared_names=shared,
        stages=stages or {},
    )  # fmt: skip


MAKER = stand_in(
    "maker", ("report", "note", "entry"), shared=("entry",), stages={"report": Staged()}
)
OTHER = stand_in("other", ("report",), stages={"report": Staged()})
WRITER = stand_in(
    "writer",
    ("document", "library_file", "template", "initiative"),
    stages={"document": Staged(kinds=("design",))},
)
THINGS: dict[str, Whereabouts | None] = {}  # None: the module can't read its trash


class WhereIs(Handler):
    name = "writer.whereabouts"
    module = "writer"
    params_cls = WhereaboutsParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        p: WhereaboutsParams = request.params
        at = {one: THINGS.get(one, Whereabouts(Where.THERE)) for one in (*p.ids, *p.names)}
        if None in at.values():
            raise HandlerError(
                ErrorCategory.INTERNAL, "CATALOG_CORRUPT", "it is damaged", "Mend it."
            )
        return Outcome(report=p.told(at.__getitem__, at.__getitem__))


WRITER = replace(
    WRITER,
    handlers=(*WRITER.handlers, WhereIs),
    whereabouts=dict.fromkeys(("document", "template"), WhereIs.name),
)


@pytest.fixture(autouse=True)
def stand_ins(monkeypatch) -> None:
    monkeypatch.setattr(
        modules, "MODULES", (*modules.MANAGING, MAKER, OTHER, WRITER), raising=False
    )
    THINGS.clear()


@pytest.fixture
def home(create) -> Path:
    """TOFT_HOME with the tenants acme and beta (and personal)."""
    return create("acme", "beta")


@pytest.fixture
def s(home) -> Iterator[Session]:
    """A session in acme, current."""
    with toft.init(tenant="acme") as session:
        yield session


def ok(result: ExecutionResult) -> dict[str, Any]:
    assert result.status is Status.SUCCESS, result.errors
    return dict(result.report)


def err(result: ExecutionResult, code: str) -> Issue:
    assert result.status is Status.FAILED, result.report
    assert result.errors[0].code == code, result.errors
    assert result.errors[0].hint  # every refusal says how to fix it
    return result.errors[0]


def as_(s: Session, who: str, op: str, **args: Any) -> ExecutionResult:
    return s.dispatch(f"{who}.call", op=op, args=args)


def reg(s: Session, name: str, type_: str = "report", who: str = "maker", **kw: Any) -> str:
    return str(ok(as_(s, who, "artifacts.register", type=type_, name=name, **kw))["id"])


def catalog_bytes(home: Path, tenant: str = "acme", name: str = "artifacts") -> bytes:
    """Every byte of a tenant's catalog, its WAL files too."""
    folder = home / "tenants" / tenant / "catalogs"
    return b"".join(p.read_bytes() for p in sorted(folder.glob(f"{name}.sqlite*")))
