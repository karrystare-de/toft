"""Params of the echo test plugin (light: no driver)."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.params import Params


@dataclass(frozen=True, kw_only=True)
class SayParams(Params):
    text: str = field(metadata={"help": "The text to say back.", "positional": True})
