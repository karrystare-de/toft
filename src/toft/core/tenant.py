"""Tenants as the rest of toft sees them: `TOFT_HOME`, the tenant name rule and a tenant's
context, the folders a module finds its catalog and files in."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import RESERVED_TEXT, is_reserved

HOME_VARIABLE = "TOFT_HOME"
NAME_RULE = "^[a-z0-9][a-z0-9_-]{0,99}$"
NAME = re.compile(NAME_RULE)
NAME_HINT = (
    f"Names match {NAME_RULE} (lower-case letters, digits, `_` and `-`, starting with a letter "
    f"or digit, at most 100 characters) and are not a Windows reserved name: {RESERVED_TEXT}."
)


def toft_home() -> Path:
    """Where toft keeps everything: `TOFT_HOME`, or `.toft` in the user's folder."""
    return Path(os.environ.get(HOME_VARIABLE) or Path.home() / ".toft")


def check_name(name: str, what: str = "tenant name") -> str:
    """`name` when it follows the tenant name rule; else INVALID_NAME, whose hint states the
    rule. Environment names follow it too. Neither message nor hint holds the name: what was
    typed may be anything."""
    if not isinstance(name, str):
        why = "is not text"
    elif is_reserved(name):
        why = "is a Windows reserved name"
    elif not NAME.fullmatch(name):
        why = "breaks the name rule"
    else:
        return name
    raise HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_NAME", f"{what} {why}", NAME_HINT)


@dataclass(frozen=True)
class TenantContext:
    """One tenant as a call sees it: its name, its folder under `TOFT_HOME/tenants/`, the
    session's environment and whether it is archived (the Dispatcher then refuses S1 and S2
    operations). It is the `toft.dispatch.Tenant` the Dispatcher runs for."""

    name: str
    root: Path
    environment: str | None
    archived: bool

    def __post_init__(self) -> None:
        check_name(self.name)
        if self.environment is not None:
            check_name(self.environment, "environment name")

    def catalog_path(self, module: str) -> Path:
        """Where `module` keeps its catalog: `catalogs/<module>.sqlite`."""
        return self.root / "catalogs" / f"{module}.sqlite"

    @property
    def files_root(self) -> Path:
        """Storage's root: the tenant's scopes live here."""
        return self.root / "files"

    @property
    def temp(self) -> Path:
        """The tenant's scratch: temp scopes, session locks."""
        return self.root / "temp"
