"""The storage module: scopes, the named folders where everything toft holds lives, and the
scoped paths inside them (see README.md). Its operations are `storage.<operation>`."""

from __future__ import annotations

from toft.dispatch import ModuleSpec, NameSource
from toft.storage.configs import StorageConfig
from toft.storage.handlers import HANDLERS

# what the shell completes and a terminal lists for a scope field
NAMES = {"scope": NameSource("storage.list", key="scopes")}

# each scope a person makes is an artifact of one of these types (see registration.py)
ARTIFACT_TYPES = ("scope", "project", "lake")

MODULE = ModuleSpec("storage", StorageConfig, HANDLERS, artifact_types=ARTIFACT_TYPES, names=NAMES)
