"""An HTTP client for a job that carries a profile's secret, for every plugin that speaks HTTP
(light: `stdlib` alone sends a request, and is imported when a job connects).

`HttpClient` makes the requests of one job on one profile (`job_client` makes it): to the
profile's own scheme, host and port and nowhere else, tried again when that is safe, each answer
read to a limit (`Body`). `Access` is the header it logs in with, and `TokenAccess` one whose
token is asked for first, at the profile's own address for that. A test gives the client
`toft.testing.FakeServer` in place of `stdlib.HttpTransport`. What goes wrong is told in a
module's own words (`HttpErrors`), never in the server's.
"""

from __future__ import annotations

from toft.dispatch.http.access import Access, Key, NoToken, TokenAccess
from toft.dispatch.http.bodies import Body
from toft.dispatch.http.client import PAGE_SECONDS, Call, HttpClient, job_client
from toft.dispatch.http.connection import Again, Connection
from toft.dispatch.http.errors import HttpErrors, status_text
from toft.dispatch.http.sites import Site, encoded_query, parse_site
from toft.dispatch.http.transport import Answer, Failure, Sent, Transport, TransportFailed

__all__ = [
    "PAGE_SECONDS",
    "Access",
    "Again",
    "Answer",
    "Body",
    "Call",
    "Connection",
    "Failure",
    "HttpClient",
    "HttpErrors",
    "Key",
    "NoToken",
    "Sent",
    "Site",
    "TokenAccess",
    "Transport",
    "TransportFailed",
    "encoded_query",
    "job_client",
    "parse_site",
    "status_text",
]
