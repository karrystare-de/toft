"""`artifacts.views`: the saved views (a name, a `find` filter, the columns and the sort a list
shows), the pinned artifacts and the recently opened ones of a level. A view is checked as
`find` would check its filter, so a saved view always runs.

It is S0, as a list is a read: so that it lists in an archived tenant and on personal read
from a tenant, a change refuses there itself, as the Dispatcher refuses any other change."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, fields
from typing import Any, Literal

from toft.artifacts import checks
from toft.artifacts.catalog import ARTIFACT_COLUMNS, ArtifactCatalog, ViewRow, now
from toft.artifacts.handlers import ID, ArtifactsHandler, FindParams, Report
from toft.artifacts.levels import Levels
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.ids import new_id
from toft.core.params import Params, parse
from toft.core.personal import personal_read_only
from toft.dispatch import Request, tenant_archived

RECENT_KEPT = 20  # the recently opened artifacts a level keeps
FILTER_KEYS = tuple(f.name for f in fields(FindParams))

Action = Literal["list", "save", "delete", "pin", "unpin", "visit"]


@dataclass(frozen=True, kw_only=True)
class ViewsParams(Params):
    action: Action = field(
        default="list",
        metadata={
            "help": "list (the default), save or delete a view, pin or unpin an artifact, or "
            "visit one (it goes first among the recent ones).",
            "positional": True,
        },
    )
    name: str | None = field(
        default=None, metadata={"help": "The view's name (save, delete).", "positional": True}
    )
    id: str | None = field(
        default=None,
        metadata={**ID, "positional": False, "help": "The artifact (pin, unpin, visit)."},
    )
    filter: dict[str, Any] = field(
        default_factory=dict,
        metadata={"help": "What the view finds: find's params as KEY=VALUE (type=report)."},
    )
    columns: list[str] = field(
        default_factory=list, metadata={"help": "The columns it shows, in order."}
    )
    sort: str | None = field(
        default=None, metadata={"help": "The column it sorts on; -COLUMN for newest first."}
    )


class Views(ArtifactsHandler):
    """List, save and delete saved views; pin, unpin and visit artifacts."""

    name = "artifacts.views"
    params_cls = ViewsParams
    safety_tier = "S0"
    history_keys = ("action",)
    touches = False

    def writes(self, params: Any) -> bool:
        """A change opens the catalog to write, unless it is refused (`refuse_change`): then
        nothing is made, not even the file."""
        tenant = self.context.tenant
        refused = tenant is None or tenant.read_only or tenant.archived
        return params.action != "list" and not refused

    def run(self, levels: Levels, p: ViewsParams, r: Request) -> Report:
        if p.action == "list":
            return self.listed(levels)
        self.refuse_change()
        cat = self.catalog(levels)
        if p.action in ("save", "delete"):
            name = self.view_name(p)
            if p.action == "save":
                return self.save(cat, name, p)
            row = cat.view("view", name)
            if row is None:
                raise not_found(f"no saved view {checks.shown(name)}")
            cat.drop_view(row.id)
            return {"action": "delete", "name": name}
        if p.id is None:
            raise checks.invalid(
                f"{p.action} takes an artifact",
                f"Pass it with --id: toft artifacts views {p.action} --id ID",
            )
        found = levels.resolve(p.id)
        ref = found.ref
        if p.action == "pin":
            if cat.view("pin", ref) is None:
                cat.add_view(row_for("pin", ref))
        elif p.action == "unpin":
            row = cat.view("pin", ref)
            if row is None:
                raise not_found(f"{found.label} is not pinned")
            cat.drop_view(row.id)
        else:  # visit: first among the recent ones, the oldest past RECENT_KEPT dropped
            with cat.transaction():
                old = cat.view("recent", ref)
                if old is not None:
                    cat.drop_view(old.id)
                cat.add_view(row_for("recent", ref))
                cat.trim("recent", RECENT_KEPT)
        return {"action": p.action, "id": ref, "name": found.name}

    def refuse_change(self) -> None:
        """A change refused where the Dispatcher refuses any: on personal read from a tenant
        (PERSONAL_READ_ONLY) and in an archived tenant (TENANT_ARCHIVED)."""
        tenant = self.context.tenant
        assert tenant is not None  # artifacts operations need a tenant
        if tenant.read_only:
            raise personal_read_only(tenant.name, self.name)
        if tenant.archived:
            raise tenant_archived(tenant.name, self.name)

    @staticmethod
    def view_name(p: ViewsParams) -> str:
        if not p.name:
            raise checks.invalid(
                f"{p.action} takes a view's name",
                f"Pass it: toft artifacts views {p.action} NAME",
            )
        return checks.one_line(p.name, "name", checks.NAME_MAX)

    def save(self, cat: ArtifactCatalog, name: str, p: ViewsParams) -> Report:
        """Save view `name` (a view saved again is replaced), checked first."""
        checked = check_filter(p.filter)
        for column in p.columns:
            check_column(column)
        if p.sort is not None:
            check_column(p.sort.removeprefix("-"))
        values = {
            "filter": json.dumps(checked, ensure_ascii=False),
            "columns": json.dumps(p.columns),
            "sort": p.sort,
        }
        with cat.transaction():
            old = cat.view("view", name)
            if old is None:
                cat.add_view(row_for("view", None, name=name, **values))
            else:
                cat.change_view(old.id, **values)
        return {"action": "save", "name": name}

    def listed(self, levels: Levels) -> Report:
        cat = levels.own
        if cat is None:
            return {"views": [], "pins": [], "recent": []}

        def artifact(row: ViewRow) -> Report:
            assert row.artifact is not None
            found = levels.find(row.artifact)
            name = found.name if found is not None else "(gone)"
            kind = found.row.type if found is not None else "-"
            return {"id": row.artifact, "type": kind, "name": name, "at": row.updated_at}

        return {
            "views": [
                {
                    "name": v.name,
                    "filter": json.loads(v.filter),
                    "columns": json.loads(v.columns),
                    "sort": v.sort,
                }
                for v in cat.views("view")
            ],
            "pins": [artifact(v) for v in cat.views("pin")],
            "recent": [artifact(v) for v in cat.views("recent")],
        }


def row_for(kind: str, artifact: str | None, *, name: str | None = None, **values: Any) -> ViewRow:
    at = now()
    return ViewRow(
        id=new_id(), kind=kind, name=name, artifact=artifact,  # type: ignore[arg-type]
        filter=values.get("filter", "{}"), columns=values.get("columns", "[]"),
        sort=values.get("sort"), created_at=at, updated_at=at,
    )  # fmt: skip


def check_filter(given: dict[str, Any]) -> dict[str, Any]:
    """`given` when it is a filter `find` takes (its params, without `limit`'s default)."""
    for key in given:
        if key not in FILTER_KEYS:
            raise checks.invalid(
                f"a view's filter has no key {checks.shown(key)}",
                f"{did_you_mean(key, FILTER_KEYS)} It takes find's params: "
                f"{', '.join(FILTER_KEYS)}.".lstrip(),
            )
    for value in given.values():
        for text in value if isinstance(value, list) else [value]:
            if isinstance(text, str):
                checks.refuse_secret(text, "filter")
    parse(FindParams, given, from_cli=True)  # refuses what find would refuse
    return dict(given)


def check_column(column: str) -> None:
    if column not in ARTIFACT_COLUMNS:
        raise checks.invalid(
            f"an artifact has no column {checks.shown(column)}",
            f"{did_you_mean(column, ARTIFACT_COLUMNS)} Its columns: "
            f"{', '.join(ARTIFACT_COLUMNS)}.".lstrip(),
        )


def not_found(message: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "VIEW_NOT_FOUND",
        message,
        "See the views, pins and recent artifacts: toft artifacts views",
    )
