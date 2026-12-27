"""The schedule module's config (light: no driver)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import time

from toft.core.config import ModuleConfig, at_least
from toft.core.days import WEEKDAYS
from toft.core.errors import ErrorCategory, HandlerError
from toft_schedule.times import parse_at

MIDNIGHT = "24:00"  # as the end of a day
_LONG = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_DAYS = {**dict(zip(_LONG, WEEKDAYS, strict=True)), **{day.casefold(): day for day in WEEKDAYS}}


@dataclass(frozen=True, kw_only=True)
class ScheduleConfig(ModuleConfig):
    """When the owner has time, and how much a calendar file may hold."""

    free_days: tuple[str, ...] = field(
        default=("Mon", "Tue", "Wed", "Thu", "Fri"),
        metadata={"help": "The days of the week on which toft looks for free hours."},
    )
    free_from: str = field(
        default="09:00", metadata={"help": "From when an hour of those days counts as free."}
    )
    free_until: str = field(
        default="17:00", metadata={"help": "Until when; 24:00 is the end of the day."}
    )
    max_file_bytes: int = field(
        default=50_000_000,
        metadata={"help": "The largest calendar file that is read, in bytes."},
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        at_least(self, "max_file_bytes", 1)
        days = {_DAYS.get(day.strip().casefold()) for day in self.free_days}
        if not days or None in days:
            raise _invalid("free_days", "names no day of the week", 'e.g. ["Mon", "Tue", "Thu"]')
        object.__setattr__(self, "free_days", tuple(day for day in WEEKDAYS if day in days))
        for name in ("free_from", "free_until"):
            object.__setattr__(self, name, _at(name, getattr(self, name)))
        opens, closes = self.hours
        if opens >= closes:
            raise _invalid("free_until", "is not after free_from", "a later time: 17:00")

    @property
    def hours(self) -> tuple[time, time]:
        """From when until when; `time.max` is the end of the day."""
        opens, closes = (
            time.max if at == MIDNIGHT else time.fromisoformat(at)
            for at in (self.free_from, self.free_until)
        )
        return opens, closes


def _at(name: str, text: str) -> str:
    if text.strip() == MIDNIGHT:
        return MIDNIGHT
    try:
        return parse_at(text, name)
    except HandlerError:
        raise _invalid(name, "is no time of day", "a time such as 09:00") from None


def _invalid(name: str, what: str, give: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_CONFIG",
        f"`{name}` {what}",
        f"Set `{name}` to {give}.",
    )
