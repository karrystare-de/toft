"""The storage module: scopes, the named folders where everything toft holds lives, and the
scoped paths inside them (see README.md). Its operations are `storage.<operation>`."""

from __future__ import annotations

from toft.dispatch import ModuleSpec, NameSource
from toft.storage.configs import StorageConfig
from toft.storage.handlers import HANDLERS

# what the shell completes and a terminal lists for a scope field
NAMES = {"scope": NameSource("storage.list", key="scopes")}

MODULE = ModuleSpec("storage", StorageConfig, HANDLERS, names=NAMES, doctor="storage.doctor")
