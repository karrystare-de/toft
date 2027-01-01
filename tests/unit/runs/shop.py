"""A made-up module, `shop`, whose operations take every kind of param history keeps in part,
for the tests of a re-run and of a preset. What each call got is in `SEEN`."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from toft import modules
from toft.contracts import ErrorCategory, Issue
from toft.core.config import Config, ModuleConfig
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import Outside, OutsidePath
from toft.dispatch import Handler, ModuleSpec, Outcome, Request, Returns

SEEN: list[tuple[str, Any]] = []
CALLERS: list[str | None] = []  # who made each: None for the owner


@dataclass(frozen=True, kw_only=True)
class Login(Config):
    user: str = "app"
    password: str | None = None


@dataclass(frozen=True, kw_only=True)
class OrderParams(Params):
    name: str = field(metadata={"help": "What to order.", "positional": True})
    count: int = field(default=1, metadata={"help": "How many."})
    note: str | None = field(default=None, metadata={"help": "A note."})
    sizes: tuple[int, ...] = field(default=(), metadata={"help": "The sizes."})
    token: str | None = field(default=None, metadata={"help": "A secret.", "secret": True})
    binds: Mapping[str, Any] = field(default_factory=dict, metadata={"help": "Bound values."})
    tags: tuple[str, ...] = field(default=(), metadata={"help": "Tags.", "unrecorded": True})
    settings: Mapping[str, Any] = field(
        default_factory=dict, metadata={"help": "Settings.", "names_only": True}
    )
    login: Login | dict[str, Any] | None = field(default=None, metadata={"help": "A login."})
    file: OutsidePath | None = field(
        default=None, metadata={"help": "A file.", "outside": Outside()}
    )
    if_exists: Literal["fail", "overwrite"] = field(
        default="fail",
        metadata={
            "help": "What to do with one that is there.",
            "asks_first": {"overwrite": "The order that is there is replaced."},
        },
    )
    dry_run: bool = field(default=False, metadata={"help": "Only say what it would do."})
    confirm: bool = field(default=False, metadata={"help": "Ask nothing."})
    inner: str | None = field(default=None, metadata={"internal": True})


class _Shop(Handler):
    module = "shop"
    safety_tier = "S0"
    params_cls: type[Params] = OrderParams

    def on_handle(self, request: Request) -> Outcome:
        SEEN.append((self.name, request.params))
        CALLERS.append(request.caller)
        return Outcome(report={"ordered": getattr(request.params, "name", None)})


class Order(_Shop):
    """Order something."""

    name = "shop.order"
    safety_tier = "S1"
    history_keys = ("ordered",)


class Look(_Shop):
    """Look at something."""

    name = "shop.look"


class Broken(_Shop):
    """Fail, quoting its secret."""

    name = "shop.broken"

    def on_handle(self, request: Request) -> Outcome:
        super().on_handle(request)
        raise HandlerError(
            ErrorCategory.EXTERNAL, "SHOP_CLOSED", f"no {request.params.token}", "Come back later."
        )


class Partly(_Shop):
    """Do a part of it."""

    name = "shop.partly"

    def on_handle(self, request: Request) -> Outcome:
        done = super().on_handle(request)
        return Outcome(
            status="partial", report=done.report, warnings=(Issue("SOLD_OUT", "2 were left"),)
        )


class Wipe(_Shop):
    """Delete every order."""

    name = "shop.wipe"
    safety_tier = "S2"
    asks_first = "Every order is deleted."
    params_cls = OrderParams


class Rows(_Shop):
    """The orders as rows."""

    name = "shop.rows"
    returns = Returns.VALUE

    def on_handle(self, request: Request) -> Outcome:
        import pyarrow as pa

        super().on_handle(request)
        return Outcome(report={"rows": 2}, value=pa.table({"id": [1, 2]}))


class Batches(_Shop):
    """The orders in batches."""

    name = "shop.batches"
    returns = Returns.CURSOR


class Load(_Shop):
    """Take rows."""

    name = "shop.load"
    value_required = "Pass them: s.shop.load(value=table)."


class Editor(_Shop):
    """Open an editor."""

    name = "shop.edit"
    needs_terminal = True


class Hidden(_Shop):
    """Not listed."""

    name = "shop.hidden"
    hidden = True


@dataclass(frozen=True, kw_only=True)
class OfRunParams(Params):
    run: str = field(metadata={"help": "A run.", "positional": True, "complete": "run"})


class OfRun(_Shop):
    """Look at a run."""

    name = "shop.of_run"
    params_cls = OfRunParams


@dataclass(frozen=True, kw_only=True)
class SignInParams(Params):
    user: str = field(metadata={"help": "Who.", "positional": True})
    password: str = field(metadata={"help": "A secret it needs.", "secret": True})


class SignIn(_Shop):
    """Sign in, with a secret it can't do without."""

    name = "shop.sign_in"
    params_cls = SignInParams


class Basket(_Shop):
    """Order as a child, giving a param only an operation gives."""

    name = "shop.basket"
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        self.context.dispatch("shop.order", name="part", inner="set")
        self.context.dispatch("shop.look", name="part")
        return Outcome()


@dataclass(frozen=True, kw_only=True)
class RepeatParams(Params):
    run: str = field(metadata={"help": "A run.", "complete": "run"})
    as_owner: bool = field(default=False, metadata={"help": "Try to call as the owner."})


class Repeat(_Shop):
    """Make a run again, as a plugin's operation."""

    name = "shop.repeat"
    params_cls = RepeatParams

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        call = self.context.dispatch_as_called if p.as_owner else self.context.dispatch
        return Outcome(report=dict(call("runs.rerun", run_id=p.run, confirm=True).report))


@dataclass(frozen=True, kw_only=True)
class ToolParams(Params):
    name: str = field(metadata={"help": "Where.", "positional": True})
    args: tuple[str, ...] = field(
        default=(), metadata={"help": "The tool's words.", "positional": True, "rest": True}
    )


class Tool(_Shop):
    """Run a tool with words of its own."""

    name = "shop.tool"
    safety_tier = "S1"
    asks_first = "The tool may delete everything."
    params_cls = ToolParams


@dataclass(frozen=True, kw_only=True)
class AnyParams(Params):
    data: Mapping[str, Any] = field(default_factory=dict, metadata={"help": "Any values."})


class AnyValues(_Shop):
    """Take any values."""

    name = "shop.any"
    params_cls = AnyParams


HANDLERS = (
    Order, Look, Broken, Partly, Wipe, Rows, Batches, Load, Hidden, OfRun, SignIn, Basket, Repeat,
    Tool, AnyValues, Editor,
)  # fmt: skip
SHOP = ModuleSpec("shop", ModuleConfig, HANDLERS)
WITH_SHOP = (*modules.MANAGING, SHOP)  # toft's own modules and this one
