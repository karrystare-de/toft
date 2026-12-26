"""toft-day: what the day holds, gathered from the modules that own it. It keeps nothing of its own
but when the owner last looked, and which failures they have seen."""

from __future__ import annotations

from toft.core.config import ModuleConfig
from toft.dispatch import ModuleSpec
from toft_day.catalog import DayCatalog
from toft_day.seeing import HANDLERS as SEEING
from toft_day.show import HANDLERS as SHOWING

MODULE = ModuleSpec("day", ModuleConfig, (*SHOWING, *SEEING), catalog=DayCatalog)

__all__ = ["MODULE"]
