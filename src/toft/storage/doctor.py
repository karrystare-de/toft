"""Storage's doctor: what stays wrong in a tenant's storage until someone fixes it. Temp
scopes whose discard failed (the next sweep tries again; a busy one needs its session closed
first) and lakes whose `lake.toml` is missing or out of step with the lake's scope (`toft
storage mark` rewrites it). It only reads."""

from __future__ import annotations

import tomllib
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.tenant import TenantContext
from toft.storage import temp_problems
from toft.storage.catalog import ScopeRow, StorageCatalog
from toft.storage.scopes import LAKE_TOML, checked_folder, scoped

DRIFT = "LAKE_TOML_DRIFT"
MIRRORED = ("alias", "classification", "purpose")  # what lake.toml says of its lake


def examine(
    cat: StorageCatalog | None, tenant: TenantContext
) -> tuple[dict[str, Any], list[Issue]]:
    """The doctor's report and its findings, one warning each, the hint its fix. `cat` is
    None when the tenant has no storage catalog yet: nothing can be wrong."""
    if cat is None:
        return {"temp_kept": [], "lake_toml_drift": []}, []
    kept, findings = temp_problems.kept(cat, tenant)
    drifted = [row for row in cat.scopes(kind="lake") if _drifted(tenant, row)]
    findings += [
        Issue(
            DRIFT,
            f"{row.name}/{LAKE_TOML} is missing or does not match the lake's scope",
            f"Rewrite it: toft storage mark {row.name} --alias {row.alias}",
        )
        for row in drifted
    ]
    report = {
        "temp_kept": kept,
        "lake_toml_drift": [{"scope": row.name, "alias": row.alias} for row in drifted],
    }
    return report, findings


def _drifted(tenant: TenantContext, row: ScopeRow) -> bool:
    """Whether lake `row`'s `lake.toml` is missing, unreadable, or says other than its row. A
    lake whose folder is gone is not: there is no folder to write it into. Read through the
    lake's scoped path, so a link there is never followed out of it."""
    try:
        if not checked_folder(tenant, row.name).is_dir():
            return False
        text = scoped(tenant, row, LAKE_TOML, writable=False).read_bytes()
        mirror = tomllib.loads(text.decode("utf-8"))
    except (OSError, ValueError, HandlerError):  # ValueError: not UTF-8, or not TOML
        return True
    return any(mirror.get(key) != (getattr(row, key) or None) for key in MIRRORED)
