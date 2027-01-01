"""Two made-up modules that toft's own list has not: `stock`, and `shelf` for what needs no tenant.
Between them they have something of each kind that a call of toft or a console gets from its
modules: an operation, one that says it changed nothing, names for Tab and a form, and a doctor."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft import modules
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, NameSource, Outcome, Request
from toft.dispatch.doctor import report_of

ORDERED: list[str] = []


@dataclass(frozen=True, kw_only=True)
class OrderParams(Params):
    good: str = field(metadata={"help": "What to order.", "positional": True, "complete": "good"})
    shelf: str | None = field(default=None, metadata={"help": "Its place.", "complete": "shelf"})


class Order(Handler):
    """Order something."""

    name, module, safety_tier = "stock.order", "stock", "S1"
    params_cls = OrderParams

    def on_handle(self, request: Request) -> Outcome:
        ORDERED.append(request.params.good)
        return Outcome(report={"ordered": request.params.good})


class Count(Handler):
    """Count the goods again, which changes nothing when they are as many."""

    name, module, safety_tier = "stock.count", "stock", "S1"
    params_cls = Params

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"changed": False})


class Goods(Handler):
    """List the goods."""

    name, module, safety_tier = "stock.goods", "stock", "S0"
    params_cls, reads_only = Params, True

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"goods": [{"name": "pens"}]})


class Shelves(Handler):
    """List the shelves, which are every tenant's."""

    name, module, safety_tier = "shelf.all", "shelf", "S0"
    params_cls, reads_only, needs_tenant = Params, True, False

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"shelves": [{"name": "upper"}]})


class StockDoctor(Handler):
    """Look for goods that are lost."""

    name, module, safety_tier = "stock.doctor", "stock", "S0"
    params_cls = Params

    def on_handle(self, request: Request) -> Outcome:
        return report_of((), repair=False)


class ShelfDoctor(StockDoctor):
    """Look for a shelf that fell."""

    name, module, needs_tenant = "shelf.doctor", "shelf", False


STOCK = ModuleSpec(
    "stock",
    ModuleConfig,
    (Order, Count, Goods, StockDoctor),
    names={"good": NameSource("stock.goods", key="goods")},
)
SHELF = ModuleSpec(
    "shelf",
    ModuleConfig,
    (Shelves, ShelfDoctor),
    names={"shelf": NameSource("shelf.all", key="shelves")},
)
STOCKED = (*modules.MANAGING, STOCK, SHELF)  # a list with no plugin, `dataset` among them
