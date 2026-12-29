"""toft-db: databases. Oracle, PostgreSQL and SQLite profiles, tested (`probe`), listed and
shown through toft; every call that touches a driver runs as a job in a runtime. The names of a
profile's tables and columns can be kept in the tenant, for an editor to offer."""

from __future__ import annotations

from toft.dispatch import ModuleSpec, NameSource
from toft_db import runs_needed
from toft_db.catalog import NamesCatalog
from toft_db.configs import DbConfig
from toft_db.handlers import HANDLERS
from toft_db.names import NAME_HANDLERS
from toft_db.params import OBJECT
from toft_db.platforms import CONNECTORS

MODULE = ModuleSpec(
    "db",
    DbConfig,
    (*HANDLERS, *NAME_HANDLERS, *runs_needed.HANDLERS),
    connector_configs=dict(CONNECTORS),
    catalog=NamesCatalog,
    loads=tuple(f"toft_db.types.{name}" for name in CONNECTORS),
    names={
        # nothing is said when it has none: it has the names that were read, and may lack some
        OBJECT: NameSource(
            "db.object_names", key="objects", given=("profile",), typed="typed", said=None
        ),
    },
)

__all__ = ["MODULE"]
