"""Params of the echo test plugin (light: no driver)."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.params import Params


@dataclass(frozen=True, kw_only=True)
class SayParams(Params):
    text: str = field(metadata={"help": "The text to say back.", "positional": True})


@dataclass(frozen=True, kw_only=True)
class ShoutParams(SayParams):
    shout: bool = field(
        default=False, metadata={"help": "Say it in capitals, and print it to stdout too."}
    )


@dataclass(frozen=True, kw_only=True)
class ScopeParams(Params):
    scope: str = field(metadata={"help": "A scope to ask main about.", "complete": "scope"})


@dataclass(frozen=True, kw_only=True)
class NameParams(Params):
    name: str = field(metadata={"help": "The name of the echo artifact to register."})


@dataclass(frozen=True, kw_only=True)
class OperationParams(Params):
    operation: str = field(metadata={"help": "An operation the plan never declared."})


@dataclass(frozen=True, kw_only=True)
class ProfileParams(Params):
    profile: str = field(metadata={"help": "A connection profile.", "complete": "profile"})
