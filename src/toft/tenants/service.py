"""The tenant commands' work on the tenant list (`TenantCatalog`) and the tenants' folders.
The handlers pass `TOFT_HOME` in. A lookup never makes the list, nor `TOFT_HOME`. While
`TOFT_TENANT` is set they reach only its tenant and personal (TENANT_LOCKED)."""

from __future__ import annotations

import dataclasses
import unicodedata
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from toft.core.descriptions import shows
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import tenant_slug, validate_tenant_name
from toft.core.paths import TENANTS
from toft.core.personal import PERSONAL
from toft.core.tenant import (
    TENANT_VARIABLE,
    TenantCatalog,
    TenantContext,
    TenantRecord,
    default_tenant,
    locked_out,
    locked_tenant,
    next_marks,
    read_tenants,
    tenant_not_found,
)

type Report = dict[str, Any]

PROMOTE_WORDS = "promote_words"  # the setting that holds a tenant's promote word list
DISPLAY_NAME_MAX = 200  # as an artifact's title


def create(home: Path, name: str, display_name: str | None = None) -> Report:
    """Make tenant `name`: its folders and its row. On a home without personal, personal is
    made first, the same way. A name that is taken, reserved or breaks the rule is refused, and
    so is a display name that can't be shown on one line."""
    reachable(name)
    _check_name(home, name)
    if name == PERSONAL:
        raise _reserved()
    display_name = _display_name(display_name)
    if not home.exists():  # an existing home may be a folder the owner chose: keep its mode
        home.mkdir(mode=0o700, parents=True, exist_ok=True)  # two creates may race to it
        home.chmod(0o700)  # mkdir's mode is masked by the umask
    with TenantCatalog.at(home) as catalog, catalog.changing():
        # inside the write lock: a create running at the same moment waits for this one
        if catalog.record(name) is not None:
            raise _exists(name)
        personal_created = catalog.record(PERSONAL) is None
        if personal_created:
            _add(catalog, home, PERSONAL, None)
        record = _add(catalog, home, name, display_name)
    return {**report_of(home, record), "personal_created": personal_created}


def list_tenants(home: Path) -> Report:
    """Every tenant, personal first, or while `TOFT_TENANT` is set its tenant and personal.
    `current` marks the tenant toft takes when none is named. `next`: the number and the colour
    that the next new one gets; None where not every tenant is said."""
    records: Sequence[TenantRecord] = ()
    sizes: Mapping[str, int] = {}
    catalog = TenantCatalog.existing(home)
    if catalog is not None:
        with catalog:
            records, sizes = catalog.records(), catalog.setting_sizes(PROMOTE_WORDS)
    number, colour = next_marks(records)
    current = default_tenant(records)
    locked = locked_tenant()
    if locked:
        records = [r for r in records if r.name in (locked, PERSONAL)]
    listed = [
        {**report_of(home, r), "word_count": sizes.get(r.name, 0), "current": r.name == current}
        for r in records
    ]
    coming = {"number": number, "colour": colour.value}
    return {"tenants": listed, "next": None if locked else coming}


def show(home: Path, name: str) -> Report:
    """Tenant `name`, with how many promote words it has: which they are is in its settings."""
    reachable(name)
    with opened(home, name) as catalog:
        report = report_of(home, find(catalog, name))
        return {**report, "word_count": catalog.setting_sizes(PROMOTE_WORDS).get(name, 0)}


def set_archived(home: Path, name: str, archived: bool) -> Report:
    """Archive or unarchive tenant `name`. When it already is, nothing changes and the report
    says `already`. Personal is never archived."""
    reachable(name)
    if archived and name == PERSONAL:
        raise _personal_not_archivable()
    with opened(home, name) as catalog, catalog.changing():
        record = find(catalog, name)
        if record.archived == archived:
            return {**report_of(home, record), "already": True}
        catalog.set_archived(name, archived)
        return {**report_of(home, find(catalog, name)), "already": False}


def reachable(name: str) -> None:
    """TENANT_LOCKED for any tenant but the one `TOFT_TENANT` names and personal, while it is
    set: checked before the lookup, so not even whether `name` exists comes out."""
    locked = locked_tenant()
    if locked and name not in (locked, PERSONAL):
        raise locked_out(
            locked,
            f"While {TENANT_VARIABLE} is set the tenant commands reach only its tenant and "
            f"{PERSONAL}: unset {TENANT_VARIABLE} to work with the others.",
        )


@contextmanager
def opened(home: Path, name: str) -> Iterator[TenantCatalog]:
    """The tenant list, open to look `name` up in; TENANT_NOT_FOUND when there is none yet."""
    catalog = TenantCatalog.existing(home)
    if catalog is None:
        raise tenant_not_found(name, [])
    with catalog:
        yield catalog


def find(catalog: TenantCatalog, name: str) -> TenantRecord:
    record = catalog.record(name)
    if record is None:
        raise tenant_not_found(name, [r.name for r in catalog.records()])
    return record


def _add(catalog: TenantCatalog, home: Path, name: str, display_name: str | None) -> TenantRecord:
    """Lay out tenant `name`'s folders, then write its row. Folders left by a create that
    stopped before its row are taken over, with what they hold."""
    for folder in (home / TENANTS, *TenantContext.at(home, name).folders.values()):
        _make_folder(home, folder)
    catalog.add(name, display_name)
    return find(catalog, name)


def _make_folder(home: Path, folder: Path) -> None:
    """`folder` at mode 0700, made if missing: only the owner may read a tenant's folders. A
    link there (a symlink or a junction) is refused, as it would make the new tenant read and
    write wherever it leads, another tenant's folder included; so is a file."""
    if folder.is_symlink() or folder.is_junction():
        raise _blocked(home, folder, "a link, not a folder of its own")
    if folder.exists() and not folder.is_dir():
        raise _blocked(home, folder, "a file, not a folder")
    folder.mkdir(mode=0o700, exist_ok=True)
    folder.chmod(0o700)  # mkdir's mode is masked by the umask; a half-made folder kept its own


def _check_name(home: Path, name: str) -> None:
    """INVALID_NAME for a name that breaks the rule, with one to try that is free. That one
    follows the rule, so the refusal still holds nothing of what was typed but its letters."""
    try:
        validate_tenant_name(name)
    except HandlerError as exc:
        fix = tenant_slug(name)
        if fix and fix not in (PERSONAL, *(r.name for r in read_tenants(home))):
            exc.hint = f"{exc.hint} Try {fix}: toft tenant create {fix}"
        raise


def _display_name(given: str | None) -> str | None:
    """A display name as it is kept: in NFC, trimmed; an empty one is none."""
    text = unicodedata.normalize("NFC", given or "").strip()
    if text and (len(text) > DISPLAY_NAME_MAX or not shows(text)):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            f"`display_name` must be at most {DISPLAY_NAME_MAX} characters on one line, each one "
            "that shows",
            "Pass a shorter one, without line breaks or invisible characters; left out, the "
            "tenant is called by its name.",
        )
    return text or None


def report_of(home: Path, record: TenantRecord) -> Report:
    """What a tenant command says of a tenant."""
    return {
        **dataclasses.asdict(record),
        "colour": record.colour and record.colour.value,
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


def _blocked(home: Path, folder: Path, what: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "TENANT_FOLDER_BLOCKED",
        f"{folder.relative_to(home).as_posix()} is {what}",
        f"toft keeps a tenant's data there, and toft did not make it: move {folder} aside, "
        "then create the tenant again.",
    )


def _personal_not_archivable() -> HandlerError:
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "PERSONAL_NOT_ARCHIVABLE",
        f"{PERSONAL} cannot be archived",
        f"{PERSONAL} is your own level, above every tenant: it is never archived. Archive an "
        "employer tenant instead (toft tenant list shows them).",
    )
