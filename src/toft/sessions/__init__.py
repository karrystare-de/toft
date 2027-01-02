"""The sessions module: the record of every notebook's and script's session in its tenant's
`sessions` catalog, `sessions.list`, and finishing a session whose process is gone
(`sessions.finish`, resuming one, `sessions.doctor`; see README.md), and the grant records of
the jobs that outlive their kernel (`jobs.py`). The session itself,
`toft.init()`, lives in `toft.session`."""

from __future__ import annotations

from toft.core.config import ModuleConfig
from toft.dispatch import SESSIONS_MODULE, ModuleSpec, NameSource
from toft.sessions.catalog import SessionsCatalog
from toft.sessions.handlers import HANDLERS
from toft.sessions.jobs import HANDLERS as JOB_HANDLERS
from toft.sessions.notebooks import HANDLERS as NOTEBOOK_HANDLERS

MODULE = ModuleSpec(
    SESSIONS_MODULE,
    ModuleConfig,
    (*HANDLERS, *JOB_HANDLERS, *NOTEBOOK_HANDLERS),
    catalog=SessionsCatalog,
    names={"session": NameSource("sessions.list", key="sessions", field="token")},
)
