"""The sessions module: the record of every notebook's and script's session in its tenant's
`sessions` catalog, `sessions.list`, and finishing a session whose process is gone
(`sessions.finish`, resuming one, `sessions.doctor`; see README.md). The session itself,
`toft.init()`, lives in `toft.session`."""

from __future__ import annotations

from toft.core.config import ModuleConfig
from toft.dispatch import SESSIONS_MODULE, ModuleSpec, NameSource
from toft.sessions.handlers import HANDLERS

MODULE = ModuleSpec(
    SESSIONS_MODULE,
    ModuleConfig,
    HANDLERS,
    names={"session": NameSource("sessions.list", key="sessions", field="token")},
)
