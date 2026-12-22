"""toft-db: databases. Oracle, PostgreSQL and SQLite profiles, tested (`probe`), listed and
shown through toft; every call that touches a driver runs as a job in a runtime."""

from __future__ import annotations

from toft.dispatch import ModuleSpec
from toft_db.configs import DbConfig
from toft_db.handlers import HANDLERS
from toft_db.platforms import CONNECTORS

MODULE = ModuleSpec("db", DbConfig, HANDLERS, connector_configs=dict(CONNECTORS))

__all__ = ["MODULE"]
