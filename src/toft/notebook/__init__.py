"""The notebook module: the main notebooks, in JupyterLab or VS Code, kept in the tenant's
`notebooks` scope, which this module owns (see README.md)."""

from __future__ import annotations

from toft.core.config import ModuleConfig
from toft.dispatch import ModuleSpec
from toft.notebook.handlers import HANDLERS
from toft.notebook.registration import TYPE

MODULE = ModuleSpec(
    "notebook",
    ModuleConfig,
    HANDLERS,
    owns_scope=True,
    scope="notebooks",
    artifact_types=(TYPE,),  # each notebook in the scope (registration.py)
)
