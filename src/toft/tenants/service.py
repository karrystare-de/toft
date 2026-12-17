"""The tenant commands' work on the tenant list (`TenantCatalog`) and the tenants' folders.
The handlers pass `TOFT_HOME` in. A lookup never makes the list, nor `TOFT_HOME`."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import (
    LIST_FILE,
    PERSONAL,
    TenantCatalog,
    TenantContext,
    TenantRecord,
    TenantStatus,
    check_name,
    default_tenant,
    employers,
    read_tenants,
    tenant_not_found,
)

type Report = dict[str, Any]


def create(home: Path, name: str, display_name: str | None = None) -> Report:
    """Make tenant `name`: its folders and its row. On a home without personal, personal is
    made first, the same way. A name that is taken, reserved or breaks the rule is refused."""
    check_name(name)
    if name == PERSONAL:
        raise _reserved()
    if not home.exists():  # an existing home may be a folder the owner chose: keep its mode
        _make_folder(home)
    with TenantCatalog.at(home) as catalog, catalog.transaction():
        # inside the write lock: a create running at the same moment waits for this one
        if catalog.record(name) is not None:
            raise _exists(name)
        personal_created = catalog.record(PERSONAL) is None
        if personal_created:
            _add(catalog, home, PERSONAL, None)
        record = _add(catalog, home, name, display_name)
    return {**_report(home, record), "personal_created": personal_created}


def list_tenants(home: Path, own: str | None) -> list[Report]:
    """Every tenant, personal first. `current` marks `own`, the Dispatcher's tenant, or
    without one the tenant toft takes when none is named."""
    records = read_tenants(home)
    current = own or default_tenant(employers(records))
    return [{**_report(home, r), "current": r.name == current} for r in records]


def show(home: Path, name: str) -> Report:
    if not (home / LIST_FILE).exists():
        raise tenant_not_found(name, [])
    with TenantCatalog.at(home) as catalog:
        return _report(home, _find(catalog, name))


def set_archived(home: Path, name: str, archived: bool) -> Report:
    """Archive or unarchive tenant `name`. When it already is, nothing changes and the report
    says `already`. Personal is never archived."""
    if archived and name == PERSONAL:
        raise _personal_not_archivable()
    if not (home / LIST_FILE).exists():
        raise tenant_not_found(name, [])
    with TenantCatalog.at(home) as catalog, catalog.transaction():
        record = _find(catalog, name)
        if record.archived == archived:
            return {**_report(home, record), "already": True}
        status = TenantStatus.ARCHIVED if archived else TenantStatus.ACTIVE
        catalog.execute(
            "UPDATE tenants SET status = ?, archived_at = ? WHERE name = ?",
            (status.value, _now() if archived else None, name),
        )
        return {**_report(home, _find(catalog, name)), "already": False}


def _find(catalog: TenantCatalog, name: str) -> TenantRecord:
    record = catalog.record(name)
    if record is None:
        raise tenant_not_found(name, [r.name for r in catalog.records()])
    return record


def _add(catalog: TenantCatalog, home: Path, name: str, display_name: str | None) -> TenantRecord:
    """Lay out tenant `name`'s folders, then write its row. Folders left by a create that
    stopped before its row are taken over, with what they hold."""
    _make_folder(home / "tenants")
    for folder in TenantContext.at(home, name).folders:
        _make_folder(folder)
    catalog.execute(
        "INSERT INTO tenants (name, display_name, status, created_at) VALUES (?, ?, ?, ?)",
        (name, display_name, TenantStatus.ACTIVE.value, _now()),
    )
    return _find(catalog, name)


def _make_folder(path: Path) -> None:
    """`path` at mode 0700, made if missing: only the owner may read a tenant's folders."""
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.chmod(0o700)  # mkdir's mode is masked by the umask, and a half-made folder kept its own


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _report(home: Path, record: TenantRecord) -> Report:
    return {
        **dataclasses.asdict(record),
        "status": record.status.value,
        "root": str(TenantContext.at(home, record.name).root),
        "personal": record.name == PERSONAL,
    }


def _reserved() -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "TENANT_NAME_RESERVED",
        f"{PERSONAL!r} is reserved for your own level",
        f"Pick another name. {PERSONAL} is made with your first tenant; see it with: "
        f"toft tenant show {PERSONAL}",
    )


def _exists(name: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "TENANT_EXISTS",
        f"tenant {name!r} already exists",
        f"See it with: toft tenant show {name}. Or pick another name.",
    )


def _personal_not_archivable() -> HandlerError:
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "PERSONAL_NOT_ARCHIVABLE",
        f"{PERSONAL} cannot be archived",
        f"{PERSONAL} is your own level, above every tenant: it is never archived. Archive an "
        "employer tenant instead (toft tenant list shows them).",
    )
