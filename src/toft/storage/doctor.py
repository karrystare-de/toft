"""Storage's doctor: what stays wrong in a tenant's storage until someone fixes it. Temp
scopes whose discard failed (the next sweep tries again; a busy one needs its session closed
first), folders of `temp/` that are links leading elsewhere (remove the link), lock files
no session can use (remove them; a job may wait behind one), scopes whose folder is gone
(moved or deleted by hand), and lakes
whose `lake.toml` is missing or out of step with the lake's scope (`toft storage mark`
rewrites it) or leads out of the lake through a link; projects that lack parts of the
template (`toft storage project_update` adds them). A missing VS Code `code` command is a
note, not a finding: only `storage.open` needs it. It only reads."""

from __future__ import annotations

import contextlib
import os
import tomllib
from collections import deque
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.paths import folder_closed
from toft.core.tenant import TenantContext
from toft.storage import built, buttons, env_files, temp_locks, temp_problems, updating
from toft.storage.catalog import ScopeRow, StorageCatalog
from toft.storage.scopes import (
    LAKE_TOML,
    checked_folder,
    folder_missing,
    named_folder,
    scoped,
)

DRIFT = "LAKE_TOML_DRIFT"
GAPS = "PROJECT_TEMPLATE_GAPS"
LINKED = "LAKE_TOML_LINKED"
MOVED = "LAKE_FOLDER_MOVED"
MOST_FOLDERS = 1000  # that no scope has, looked into for a lake's
MIRRORED = ("alias", "classification", "purpose")  # what lake.toml says of its lake


def examine(
    cat: StorageCatalog | None, tenant: TenantContext
) -> tuple[dict[str, Any], list[Issue]]:
    """The doctor's report and its findings, one warning each, the hint its fix. `cat` is
    None when the tenant has no storage catalog yet: nothing can be wrong."""
    linked, findings = temp_problems.linked(tenant)
    locks = temp_locks.unusable(tenant)
    findings += [Issue.from_error(exc) for _, exc in locks]
    if cat is None:
        empty = ("temp_kept", "temp_leftovers", "lake_toml_drift", "lake_toml_linked")
        report = {**{key: [] for key in empty}, "temp_linked": linked, "temp_backlog": None}
        report |= {"temp_locks": [str(p) for p, _ in locks], **{key: [] for key in PROJECT_LISTS}}
        return {**report, "folders_missing": []}, findings
    kept, found = temp_problems.kept(cat, tenant)
    left, leftover = temp_problems.leftovers(cat, tenant)
    behind, backlog = temp_problems.backlog(tenant)
    lakes = [(row, _lake_toml(tenant, row)) for row in cat.scopes(kind="lake")]
    drifted = [row for row, state in lakes if state == DRIFT]
    led_out = [row for row, state in lakes if state == LINKED]
    missing, gone = folders_missing(cat, tenant)
    closed = [folder_closed(named_folder(tenant.files_root, row.name)) for row in cat.scopes()]
    without = {row["scope"] for row in missing}
    projects = [row for row in cat.scopes(kind="project") if row.name not in without]
    of_projects, lacking = project_findings(tenant, projects)
    findings = [
        *found,
        *findings,
        *leftover,
        *backlog,
        *gone,
        *(Issue.from_error(one) for one in closed if one is not None),
        *(
            Issue(
                DRIFT,
                f"{row.name}/{LAKE_TOML} is missing or does not match the lake's scope",
                f"Rewrite it: toft storage mark {row.name} --alias {row.alias}",
            )
            for row in drifted
        ),
        *(_led_out(tenant, row) for row in led_out),
        *lacking,
    ]
    report = {
        "temp_kept": kept,
        "temp_linked": linked,
        "temp_leftovers": left,
        "temp_backlog": behind,
        "temp_locks": [str(path) for path, _ in locks],
        "lake_toml_drift": [{"scope": row.name, "alias": row.alias} for row in drifted],
        "lake_toml_linked": [{"scope": row.name, "alias": row.alias} for row in led_out],
        **of_projects,
        "folders_missing": missing,
    }
    return report, findings


def folders_missing(
    cat: StorageCatalog, tenant: TenantContext
) -> tuple[list[dict[str, Any]], list[Issue]]:
    """The scopes whose folder is gone, but a runtime (`runtimes.doctor`), and a finding for each.
    Of a lake `dataset.doctor` says that it is missing, so here it is one only when its folder is
    found somewhere else: `toft doctor` runs both."""
    gone = [row for row in cat.scopes() if not row.is_sealed and _is_gone(tenant, row.name)]
    aliases = {row.alias for row in gone if row.alias is not None}
    lakes = _lakes_elsewhere(tenant, cat.names(), aliases) if aliases else {}
    missing = [
        {"scope": row.name, "kind": row.kind, "at": lakes.get(row.alias or "")} for row in gone
    ]
    findings = [_gone(row) for row in gone if not row.is_lake]
    return missing, findings + [
        _moved(tenant, row, lakes[row.alias]) for row in gone if row.alias in lakes
    ]


def _is_gone(tenant: TenantContext, name: str) -> bool:
    return not os.path.lexists(named_folder(tenant.files_root, name))


def _gone(row: ScopeRow) -> Issue:
    found = Issue.from_error(folder_missing(row.name))
    if row.owner is None:
        return found
    hint = (
        f"Put it back where it was (toft storage show {row.name} says where). If it is gone for "
        f"good, the {row.owner} module makes an empty one with its next write."
    )
    return Issue(found.code, found.message, hint, found.category)


def _moved(tenant: TenantContext, row: ScopeRow, at: str) -> Issue:
    files = tenant.files_root
    return Issue(
        MOVED,
        f"the folder of lake {row.alias} ({row.name}) lies at {at!r} now, which is no scope",
        f"Move it back: {named_folder(files, at)} to {named_folder(files, row.name)}. Then the "
        "lake has its tables again.",
    )


def _lakes_elsewhere(
    tenant: TenantContext, scopes: Collection[str], aliases: Collection[str]
) -> Mapping[str, str]:
    """Where in `files/` a folder that no scope has holds the `lake.toml` of a lake in `aliases`, by
    alias: the nearest one. It looks into no scope and through no link, and into at most
    MOST_FOLDERS folders."""
    taken = {name.casefold() for name in scopes}
    found: dict[str, str] = {}
    todo = deque([("", tenant.files_root)])
    for _ in range(MOST_FOLDERS):
        if not todo:
            break
        group, folder = todo.popleft()
        alias = _alias_in(folder) if group else ""  # `files/` itself is no lake's
        if alias in aliases:
            found.setdefault(alias, group)
            continue
        with contextlib.suppress(OSError), os.scandir(folder) as entries:
            for entry in sorted(entries, key=lambda e: e.name):
                name = f"{group}/{entry.name}".lstrip("/")
                own = entry.is_dir(follow_symlinks=False) and not entry.is_junction()
                if own and name.casefold() not in taken:
                    todo.append((name, folder / entry.name))
    return found


def _alias_in(folder: Path) -> str:
    """The alias that the `lake.toml` in `folder` says; none for a folder without one, and for one
    that is a link or can't be read."""
    path = folder / LAKE_TOML
    try:
        if os.path.islink(path):
            return ""
        alias = tomllib.loads(path.read_bytes().decode("utf-8")).get("alias")
    except (OSError, ValueError):  # ValueError: not UTF-8, or not TOML
        return ""
    return alias if isinstance(alias, str) else ""


PROJECT_LISTS = ("project_gaps", "project_buttons", "env_in_git", "env_open", "env_in_build")


def project_findings(
    tenant: TenantContext, projects: list[ScopeRow]
) -> tuple[dict[str, list[dict[str, Any]]], list[Issue]]:
    """The doctor's `PROJECT_LISTS`, and a finding for each entry: the project's missing parts of
    the template and its buttons of VS Code that go to another project, the fix of both
    `storage.project_update`; and its `.env` files, those that git has, those
    that it would take, and the files of `dist/` that hold one. A project whose files can't be read
    is a finding with its own error's hint."""
    lists: dict[str, list[dict[str, Any]]] = {key: [] for key in PROJECT_LISTS}
    findings: list[Issue] = []
    for row in projects:
        try:
            found, unsaid = env_files.asked(tenant, row)
            built_with, told = built.older(row, scoped(tenant, row, writable=False))
            findings += [*unsaid, *env_files.issues(row, found), *([told] if told else [])]
            taken = (*found.open, *found.let_in)
            for key, files in (
                ("env_in_git", found.held),
                ("env_open", taken),
                ("env_in_build", built_with),
            ):
                if files:
                    lists[key].append({"scope": row.name, "files": list(files)})
            plan = updating.plan_update(tenant, row, env_found=found)
        except HandlerError as e:
            findings.append(Issue(e.code, f"{row.name}: {e.message}", e.hint, e.category))
            continue
        if plan.elsewhere:
            lists["project_buttons"].append({"scope": row.name, "buttons": plan.elsewhere})
            findings.append(
                Issue(
                    buttons.ELSEWHERE,
                    f"{len(plan.elsewhere)} of the buttons that VS Code shows in project "
                    f"{row.name} call another project, or none: {', '.join(plan.elsewhere)}",
                    f"Have them call {row.name}: toft storage project_update {row.name} (--dry-run "
                    "says what it would do first).",
                )
            )
        if parts := plan.parts():
            lists["project_gaps"].append({"scope": row.name, "parts": parts})
            findings.append(
                Issue(
                    GAPS,
                    f"project {row.name} lacks parts of the template: {', '.join(parts)}",
                    f"Add them: toft storage project_update {row.name} (--dry-run lists them "
                    "first); it changes no line the project has, and commits nothing.",
                )
            )
    return lists, findings


def _lake_toml(tenant: TenantContext, row: ScopeRow) -> str | None:
    """None when lake `row`'s `lake.toml` says what its row does (or the lake's folder is
    gone: there is no folder to write it into); DRIFT when it is missing, unreadable or says
    otherwise; LINKED when a link on its way leads out of the lake. Read through the lake's
    scoped path, so a link there is never followed."""
    try:
        if not checked_folder(tenant, row.name).is_dir():
            return None
        text = scoped(tenant, row, LAKE_TOML, writable=False).read_bytes()
        mirror = tomllib.loads(text.decode("utf-8"))
    except HandlerError:  # PATH_OUTSIDE_SCOPE: `storage mark` would not write through it
        return LINKED
    except (OSError, ValueError):  # ValueError: not UTF-8, or not TOML
        return DRIFT
    drifted = any(mirror.get(key) != (getattr(row, key) or None) for key in MIRRORED)
    return DRIFT if drifted else None


def _led_out(tenant: TenantContext, row: ScopeRow) -> Issue:
    """The finding for a lake whose `lake.toml` (or its folder) is a link leading out of it:
    remove the link, named inside TOFT_HOME, then rewrite the file."""
    folder = named_folder(tenant.files_root, row.name)
    link = folder / LAKE_TOML if os.path.islink(folder / LAKE_TOML) else folder
    return Issue(
        LINKED,
        f"{row.name}/{LAKE_TOML} leads out of the lake through a link, so toft never reads it",
        f"Remove the link at {link} itself, never what it leads to; then rewrite it: toft "
        f"storage mark {row.name} --alias {row.alias}",
    )
