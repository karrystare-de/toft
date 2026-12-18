"""Storage's doctor: what stays wrong in a tenant's storage until someone fixes it. Temp
scopes whose discard failed (the next sweep tries again; a busy one needs its session closed
first), folders of `temp/` that are links leading elsewhere (remove the link), and lakes
whose `lake.toml` is missing or out of step with the lake's scope (`toft storage mark`
rewrites it) or leads out of the lake through a link; projects that lack parts of the
template (`toft storage project_update` adds them). A missing VS Code `code` command is a
note, not a finding: only `storage.open` needs it. It only reads."""

from __future__ import annotations

import os
import tomllib
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.tenant import TenantContext
from toft.dispatch import DoctorNote
from toft.storage import lifecycle, temp_problems, updating
from toft.storage.catalog import ScopeRow, StorageCatalog
from toft.storage.scopes import LAKE_TOML, checked_folder, named_folder, scoped

DRIFT = "LAKE_TOML_DRIFT"
GAPS = "PROJECT_TEMPLATE_GAPS"
LINKED = "LAKE_TOML_LINKED"
MIRRORED = ("alias", "classification", "purpose")  # what lake.toml says of its lake


def examine(
    cat: StorageCatalog | None, tenant: TenantContext
) -> tuple[dict[str, Any], list[Issue]]:
    """The doctor's report and its findings, one warning each, the hint its fix. `cat` is
    None when the tenant has no storage catalog yet: nothing can be wrong."""
    linked, findings = temp_problems.linked(tenant)
    if cat is None:
        empty = ("temp_kept", "temp_leftovers", "lake_toml_drift", "lake_toml_linked")
        report = {**{key: [] for key in empty}, "temp_linked": linked, "temp_backlog": None}
        return {**report, "project_gaps": [], "notes": []}, findings
    kept, found = temp_problems.kept(cat, tenant)
    left, leftover = temp_problems.leftovers(cat, tenant)
    behind, backlog = temp_problems.backlog(tenant)
    lakes = [(row, _lake_toml(tenant, row)) for row in cat.scopes(kind="lake")]
    drifted = [row for row, state in lakes if state == DRIFT]
    led_out = [row for row, state in lakes if state == LINKED]
    projects = cat.scopes(kind="project")
    gaps, lacking = project_gaps(tenant, projects)
    findings = [
        *found,
        *findings,
        *leftover,
        *backlog,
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
        "lake_toml_drift": [{"scope": row.name, "alias": row.alias} for row in drifted],
        "lake_toml_linked": [{"scope": row.name, "alias": row.alias} for row in led_out],
        "project_gaps": gaps,
        "notes": code_notes(projects),
    }
    return report, findings


def project_gaps(
    tenant: TenantContext, projects: list[ScopeRow]
) -> tuple[list[dict[str, Any]], list[Issue]]:
    """Each project's missing parts of the template, a finding each, the fix
    `storage.project_update`; a project whose files can't be read is a finding with its own
    error's hint."""
    gaps: list[dict[str, Any]] = []
    findings: list[Issue] = []
    for row in projects:
        try:
            parts = updating.template_gaps(tenant, row)
        except HandlerError as e:
            findings.append(Issue(e.code, f"{row.name}: {e.message}", e.hint, e.category))
            continue
        if parts:
            gaps.append({"scope": row.name, "parts": parts})
            findings.append(
                Issue(
                    GAPS,
                    f"project {row.name} lacks parts of the template: {', '.join(parts)}",
                    f"Add them: toft storage project_update {row.name} (--dry-run lists them "
                    "first); it changes no line the project has, and commits nothing.",
                )
            )
    return gaps, findings


def code_notes(projects: list[ScopeRow]) -> list[DoctorNote]:
    """A note when the tenant has a project and VS Code's `code` command is missing."""
    if not projects or lifecycle.find_code() is not None:
        return []
    hint = lifecycle.CODE_HINT.replace("SCOPE", projects[0].name)
    return [
        DoctorNote(
            code="CODE_NOT_INSTALLED",
            message="VS Code's code command is not installed: storage.open needs it, and "
            "nothing else does",
            hint=hint,
        )
    ]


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
