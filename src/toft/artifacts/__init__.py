"""The artifacts module: the catalog of what each module made (artifacts), the links between
them, search, the graph, saved views, `toft artifacts ...` and `@last` (see README.md)."""

from __future__ import annotations

from collections.abc import Callable

from toft.artifacts.away import Away, Has
from toft.artifacts.carried import HANDLERS as _CARRIED
from toft.artifacts.catalog import ArtifactCatalog
from toft.artifacts.changes import HANDLERS as _CHANGES
from toft.artifacts.doctor import Doctor
from toft.artifacts.drafts import HANDLERS as _DRAFTS
from toft.artifacts.graph import HANDLERS as _GRAPH
from toft.artifacts.linkable import Linkable
from toft.artifacts.linked import HANDLERS as _LINKED
from toft.artifacts.many import HANDLERS as _MANY
from toft.artifacts.mentions import HANDLERS as _MENTIONS
from toft.artifacts.near_names import NearNames
from toft.artifacts.owners import HANDLERS as _OWNERS
from toft.artifacts.pages import HANDLERS as _PAGES
from toft.artifacts.reads import HANDLERS as _READS
from toft.artifacts.runs_needed import HANDLERS as _RUNS_NEEDED
from toft.artifacts.screens import HANDLERS as _SCREENS
from toft.artifacts.search import HANDLERS as _SEARCH
from toft.artifacts.stages import HANDLERS as _STAGES
from toft.artifacts.undo import HANDLERS as _UNDO
from toft.artifacts.views import HANDLERS as _VIEWS
from toft.artifacts.whereabouts import HANDLERS as _WHEREABOUTS
from toft.contracts import ExecutionResult
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import ModuleSpec, NameSource, Shortcut, to_undo
from toft.dispatch.fetch import LAKE_TABLE

HANDLERS = (
    *_OWNERS, *_READS, *_SEARCH, *_GRAPH, *_CHANGES, *_MANY, *_STAGES, *_LINKED, *_MENTIONS, *_UNDO,
    *_VIEWS, *_PAGES, *_DRAFTS, *_SCREENS, *_WHEREABOUTS, *_RUNS_NEEDED, *_CARRIED, Away, Has,
    Linkable, NearNames, Doctor,
)  # fmt: skip

# the field types @last fills: `artifact` (any artifact, by id), `scope` (a scope, project or
# lake, by name), `project` (a project, by name), `profile` (a vault profile, by name),
# `runtime` (a runtime, by name), `lake_table` (a lake table, alias.table), `query` (a saved
# query, by name), `pipeline` (a saved pipeline, by name), `document` (a document, by id),
# `library_file` (a file of the library, by id), `preset` (a call kept, by name), `work_task` (a
# task, by id), `initiative` (one, by id) and `schedule_entry` (one, by id); `artifacts.recent --of`
# reads which artifact types a field type takes from the module that lists its names
LAST = frozenset(
    {"artifact", "scope", "project", "profile", "runtime", LAKE_TABLE, "query", "document"}
    | {"library_file", "pipeline", "preset", "work_task", "initiative", "schedule_entry"}
)
# their names are no key: an archived document's or library file's is free, and tasks and entries
# share theirs
BY_ID = frozenset(
    {"artifact", "document", "library_file", "work_task", "initiative", "schedule_entry"}
)


def last_artifact(dispatch: Callable[..., ExecutionResult], complete: str) -> str:
    """`@last`: the last artifact of the field's type this level's runs touched, archived
    ones too (the operation refuses what it can't take), by id in a field of `BY_ID`, by
    name in another; NO_ARTIFACTS when none did."""
    found = dispatch("artifacts.recent", limit=1, of=complete).raise_for_error()
    rows = found.report["artifacts"]
    if not rows:
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "NO_ARTIFACTS",
            f"@last names no {complete.replace('_', ' ')}: no run here touched one yet",
            "Pass its name, or find it first: toft artifacts find",
        )
    return str(rows[0]["id" if complete in BY_ID else "name"])


MODULE = ModuleSpec(
    "artifacts",
    ModuleConfig,
    HANDLERS,
    catalog=ArtifactCatalog,
    names={
        "artifact": NameSource("artifacts.names", key="artifacts"),
        "artifacts_change": to_undo("artifacts"),
        "artifact_type": NameSource("artifacts.types", key="types", field="type"),
        "artifact_kind": NameSource("artifacts.graph_filters", key="kinds", field="kind"),
        "tag": NameSource("artifacts.graph_filters", key="tags", field="tag"),
        "view": NameSource("artifacts.saved", key="views"),
        "link_type": NameSource("artifacts.graph_filters", key="link_types", field="type"),
    },
    shortcuts={"@last": Shortcut(LAST, last_artifact)},
)

__all__ = ["MODULE", "ArtifactCatalog", "last_artifact"]
