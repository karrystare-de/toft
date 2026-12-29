"""The storage module: scopes, the named folders where everything toft holds lives, and the
scoped paths inside them (see README.md). Its operations are `storage.<operation>`."""

from __future__ import annotations

from dataclasses import replace

from toft.dispatch import ModuleSpec, NameSource, Staged
from toft.storage import (
    begun,
    browsing,
    committing,
    context,
    copying,
    envhandlers,
    handlers,
    lifecycle,
    looking,
    packages,
    projects,
    reading,
    since_made,
    source,
    updating,
    whereabouts,
    writing,
    writing_many,
)
from toft.storage.catalog import ARTIFACT_TYPES, StorageCatalog
from toft.storage.configs import StorageConfig
from toft.storage.tally import TALLIED, TallyScopes

HANDLERS = (
    handlers.HANDLERS
    + writing.HANDLERS
    + writing_many.HANDLERS
    + reading.HANDLERS
    + browsing.HANDLERS
    + copying.HANDLERS
    + projects.HANDLERS
    + committing.HANDLERS
    + packages.HANDLERS
    + envhandlers.HANDLERS
    + lifecycle.HANDLERS
    + context.HANDLERS
    + updating.HANDLERS
    + looking.HANDLERS
    + source.HANDLERS
    + since_made.HANDLERS
    + begun.HANDLERS
    + whereabouts.HANDLERS
    + (TallyScopes,)
)

# what the shell completes and a terminal lists for a scope field, a project's and its tasks,
# and a place in the scope typed before it, under the `dir` typed before it: a file (DIR/NAME),
# any path a folder at a time, or the name of an entry of `dir`
_ENTRIES = NameSource(
    "storage.entries", key="entries", field="path", given=("scope",), maybe=("dir",), typed="typed"
)
_TRASHED = NameSource("storage.trash_list", key="trash", field="trash_id")
NAMES = {
    "scope": NameSource("storage.list", key="scopes"),
    "project": NameSource("storage.list", key="scopes", where={"kind": "project"}),
    "task": NameSource("storage.tasks", key="tasks", given=("scope",)),
    "file": replace(_ENTRIES, params={"deep": True}),
    "scope_path": _ENTRIES,
    "dir_entry": replace(_ENTRIES, field="name"),
    # an entry of the trash, and one that `restore` here brings back: a lake's table is dataset's
    "trashed": _TRASHED,
    "restorable": replace(_TRASHED, where={"restored_by": "storage"}),
    context.PERSONAL_CHOICE: NameSource(
        "storage.context_choices", key="personal", given=("scope",)
    ),
}

MODULE = ModuleSpec(
    "storage",
    StorageConfig,
    HANDLERS,
    catalog=StorageCatalog,
    tally=TALLIED,
    artifact_types=tuple(ARTIFACT_TYPES.values()),  # each scope a person makes is an artifact
    stages={ARTIFACT_TYPES["project"]: Staged()},
    whereabouts=dict.fromkeys(ARTIFACT_TYPES.values(), whereabouts.WhereIs.name),
    names=NAMES,
)
