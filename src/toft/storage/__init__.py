"""The storage module: scopes, the named folders where everything toft holds lives, and the
scoped paths inside them (see README.md). Its operations are `storage.<operation>`."""

from __future__ import annotations

from toft.dispatch import ModuleSpec, NameSource
from toft.storage import (
    copying,
    envhandlers,
    handlers,
    lifecycle,
    packages,
    projects,
    reading,
    updating,
    writing,
    writing_many,
)
from toft.storage.catalog import ARTIFACT_TYPES
from toft.storage.configs import StorageConfig

HANDLERS = (
    handlers.HANDLERS
    + writing.HANDLERS
    + writing_many.HANDLERS
    + reading.HANDLERS
    + copying.HANDLERS
    + projects.HANDLERS
    + packages.HANDLERS
    + envhandlers.HANDLERS
    + lifecycle.HANDLERS
    + updating.HANDLERS
)

# what the shell completes and a terminal lists for a scope field, a project's and its tasks,
# and a file in the scope typed before it (by its path in the scope: DIR/NAME)
NAMES = {
    "scope": NameSource("storage.list", key="scopes"),
    "project": NameSource("storage.list", key="scopes", where={"kind": "project"}),
    "task": NameSource("storage.tasks", key="tasks", given=("scope",)),
    "file": NameSource("storage.search", key="matches", field="path", given=("scope",)),
}

MODULE = ModuleSpec(
    "storage",
    StorageConfig,
    HANDLERS,
    artifact_types=tuple(ARTIFACT_TYPES.values()),  # each scope a person makes is an artifact
    names=NAMES,
)
