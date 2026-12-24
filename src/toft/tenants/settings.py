"""A tenant's settings: records in the tenant list (`TenantCatalog`), read and changed only
through the operations here, never a settings file. The first one is the promote word list: what
gives the employer away, which promote looks for in what is taken to personal.

**The words stay in their tenant.** Only `tenant.settings` gives them, to a call made for that
tenant, and a change says which it took away, as promote looks for those no more: every other
report, each error, warning and run says how many there are, or a word's place. Personal has none,
as nothing is promoted out of it.

**A change keeps the list it replaced** in the setting's own record, under its run's id, so that
`undo` can put it back: for an hour. Then no answer has it, and the next change of the tenant list
erases it. An undo is a change like any other, so it can be undone too. Each change counts up the
setting's `edit`; a caller that names the `edit` its list was made from is refused once another
change came between (CHANGED_SINCE), so two pages that edit one list never lose each other's words
without saying so."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import PERSONAL
from toft.core.tenant import SettingRecord, TenantCatalog, TenantContext
from toft.dispatch import refuse_changes
from toft.tenants.service import PROMOTE_WORDS, Report, find, opened, reachable
from toft.tenants.words import read_words, word_key


def show(home: Path, name: str) -> Report:
    """Tenant `name`'s settings, its words included, and the last change of each setting."""
    reachable(name)
    with opened(home, name) as catalog:
        record = find(catalog, name)
        kept = catalog.setting(name, PROMOTE_WORDS)
    words = _words(kept)
    return {
        "name": record.name,
        "display_name": record.display_name,
        "status": record.status.value,
        "personal": record.name == PERSONAL,
        PROMOTE_WORDS: words,
        "word_count": len(words),
        "changes": [_last_change(PROMOTE_WORDS, kept)],
    }


def _last_change(setting: str, kept: SettingRecord | None) -> Report:
    """When a setting was last changed, how many times it was so far, and the run whose change
    can be undone."""
    return {
        "setting": setting,
        "changed_at": kept.changed_at if kept else None,
        "edit": kept.edit if kept else 0,
        "undo": kept.run_id if kept and kept.undoable else None,
    }


def set_words(
    home: Path,
    name: str,
    given: Sequence[str],
    *,
    add: bool = False,
    base: int | None,
    dry_run: bool,
    run_id: str,
    operation: str,
) -> tuple[Report, tuple[Issue, ...]]:
    """Replace tenant `name`'s word list with `given`, or `add` them to it (with `dry_run`, only
    say what that would change), and what to warn of. The same list again is no change: nothing is
    written."""
    _refuse_personal(name)
    reachable(name)
    new = read_words(given)
    with (
        opened(home, name) as catalog,
        catalog.transaction() if dry_run else catalog.changing(),
    ):
        _refuse_archived(home, catalog, name, operation)
        kept = catalog.setting(name, PROMOTE_WORDS)
        old, edit = _words(kept), kept.edit if kept else 0
        if add:
            new = read_words(given, old)
        changed = list(new.kept) != old
        if changed and base is not None and base != edit:
            raise _changed_since(
                f"{name}'s promote word list was changed since yours was read",
                f"Nothing was saved. Read the list as it is now (toft tenant settings {name}), "
                "then change that.",
            )
        written = changed and not dry_run
        if written:
            _write(catalog, name, PROMOTE_WORDS, new.kept, old, edit + 1, run_id)
    report = {
        **_compared(name, old, new.kept),
        "repeated": new.repeated,
        "changed": changed,
        "dry_run": dry_run,
        "edit": edit + 1 if written else edit,
        "undo": run_id if written else None,
    }
    return report, new.warnings()


def undo(home: Path, name: str, undone: str, *, run_id: str, operation: str) -> Report:
    """Put back what run `undone` replaced, while its change is the setting's last one. Every
    setting so far is a list of words."""
    _refuse_personal(name)
    reachable(name)
    with opened(home, name) as catalog, catalog.changing():
        _refuse_archived(home, catalog, name, operation)
        kept = catalog.setting_changed_by(name, undone)
        if kept is None and catalog.has_settings(name):
            raise _changed_since(
                f"the last change of {name}'s settings was made by another run",
                f"Undo takes back the last change alone, so nothing was changed. See the settings "
                f"as they are now: toft tenant settings {name}",
            )
        if kept is None or not kept.undoable:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "CHANGE_NOT_FOUND",
                f"no change of {name}'s settings by that run can be undone",
                "The last change can be undone once, and for an hour. Set the words as you "
                f"want them now: toft tenant set-promote-words {name} WORDS",
            )
        old, back = _words(kept), json.loads(kept.replaced or "[]")
        _write(catalog, name, kept.name, back, old, kept.edit + 1, run_id)
    return {
        **_compared(name, old, back),
        "setting": kept.name,
        "undone": undone,
        "edit": kept.edit + 1,
        "undo": run_id,
    }


def _words(kept: SettingRecord | None) -> list[str]:
    return [] if kept is None else json.loads(kept.value)


def _write(
    catalog: TenantCatalog,
    name: str,
    setting: str,
    words: Sequence[str],
    replaced: Sequence[str],
    edit: int,
    run_id: str,
) -> None:
    catalog.keep_setting(
        name,
        setting,
        json.dumps(list(words), ensure_ascii=False),
        replaced=json.dumps(list(replaced), ensure_ascii=False),
        edit=edit,
        run_id=run_id,
    )


def _compared(name: str, old: Sequence[str], new: Sequence[str]) -> Report:
    """How many words the list has now, and how many came and went; and which went, as promote
    looks for those no more."""
    before, after = {word_key(w) for w in old}, {word_key(w) for w in new}
    return {
        "name": name,
        "word_count": len(new),
        "added": len(after - before),
        "removed": len(before - after),
        "taken_away": [word for word in old if word_key(word) not in after],
    }


def _refuse_archived(home: Path, catalog: TenantCatalog, name: str, operation: str) -> None:
    """TENANT_ARCHIVED for an archived tenant, whose settings stay as they are: looked up in the
    change's own transaction, so an archive at the same moment comes before it or after."""
    archived = find(catalog, name).archived
    refuse_changes(TenantContext.at(home, name, archived=archived), operation)


def _refuse_personal(name: str) -> None:
    if name == PERSONAL:
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "PERSONAL_HAS_NO_WORDS",
            f"{PERSONAL} has no promote word list",
            f"Nothing is promoted out of {PERSONAL}. Set the words of the tenant you promote "
            "from: toft tenant set-promote-words NAME WORDS",
        )


def _changed_since(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.CONFLICT, "CHANGED_SINCE", message, hint)
