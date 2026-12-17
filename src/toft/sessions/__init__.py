"""The sessions module: the record of every notebook's and script's session in its tenant's
`sessions` catalog, and `sessions.list` (see README.md). The session itself, `toft.init()`,
lives in `toft.session`."""

from __future__ import annotations

from toft.core.config import ModuleConfig
from toft.dispatch import ModuleSpec
from toft.sessions.handlers import HANDLERS

MODULE = ModuleSpec("sessions", ModuleConfig, HANDLERS)
