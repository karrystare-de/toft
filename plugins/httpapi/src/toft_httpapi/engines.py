"""The job's side of a profile: its settings, its secret and the client made of them. The
transport is imported here alone, when a job sends its first request."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import HandlerContext
from toft.dispatch.profiles import Profile, job_secret, level_of
from toft_httpapi import settings as profile_settings
from toft_httpapi.client import HttpClient
from toft_httpapi.configs import HTTP, HttpConfig
from toft_httpapi.connection import Connection
from toft_httpapi.logins import Key
from toft_httpapi.settings import HttpSettings
from toft_httpapi.transport import Transport

HttpProfile = Profile[HttpSettings, HttpConfig]


def open_transport() -> Transport:
    """What sends a job's requests (a test gives one that has no network)."""
    from toft_httpapi.types.http import HttpTransport

    return HttpTransport()


def open_client(profile: HttpProfile, context: HandlerContext) -> HttpClient:
    """The client of a job's profile, with its secret (answered from the ticket)."""
    secret = None
    if profile.settings.logs_in:
        secret = job_secret(profile.name, context)
    key = Key(
        profile=profile.name,
        secret=secret or "",
        connection=Connection(
            profile=profile.name, transport=open_transport(), timeout_s=profile.config.timeout_s
        ),
        mark_secret=context.mark_secret,
    )
    return HttpClient(profile.settings, key, profile.config.retries)


def read_profile(name: str, resolved: Mapping[str, Any]) -> HttpProfile:
    """A profile on http, its settings and connector values refused when they can't make a
    request."""
    platform = resolved.get("platform")
    if platform != HTTP:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "NOT_AN_HTTP_PROFILE",
            f"profile {name!r} is on platform {platform!r}, which is no HTTP API's",
            "Use a profile on http; toft vault list shows each profile's platform.",
        )
    given, has_secret = resolved.get("settings") or {}, bool(resolved.get("has_secret"))
    settings = profile_settings.http_settings(name, given)
    profile_settings.refuse_unused_secret(name, given, has_secret)
    profile_settings.refuse_no_secret(name, settings, has_secret)
    config = HttpConfig.from_dict(resolved.get("connector") or {})
    return Profile(name, settings, config, level_of(resolved))
