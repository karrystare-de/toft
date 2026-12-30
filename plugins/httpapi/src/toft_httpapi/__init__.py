"""toft-httpapi: HTTP APIs. A profile's API is tested (`probe`), its JSON answers fetched as
rows a page at a time, and the files it answers with read or downloaded, through toft; every
call that sends a request runs as a job in a runtime."""

from __future__ import annotations

from toft.dispatch import ModuleSpec
from toft_httpapi.configs import HTTP, HttpApiConfig, HttpConfig
from toft_httpapi.handlers import HANDLERS

MODULE = ModuleSpec(
    "httpapi",
    HttpApiConfig,
    HANDLERS,
    connector_configs={HTTP: HttpConfig},
    loads=("toft.dispatch.http.stdlib",),
)

__all__ = ["MODULE"]
