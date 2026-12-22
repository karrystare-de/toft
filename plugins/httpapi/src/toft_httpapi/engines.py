"""The job's side of a profile: its settings, its secret and the client made of them. The
transport is imported here alone, when a job sends its first request."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.shell import word
from toft.dispatch import HandlerContext
from toft.dispatch.http import HttpClient, Transport, job_client
from toft.dispatch.profiles import Profile, job_secret, level_of
from toft_httpapi import settings as profile_settings
from toft_httpapi.configs import HTTP, HttpConfig
from toft_httpapi.errors import ApiErrors
from toft_httpapi.settings import HttpSettings

HttpProfile = Profile[HttpSettings, HttpConfig]


def open_transport() -> Transport:
    """What sends a job's requests (a test gives one that has no network)."""
    from toft.dispatch.http.stdlib import HttpTransport

    return HttpTransport()


def open_client(profile: HttpProfile, context: HandlerContext) -> HttpClient:
    """The client of a job's profile, with its secret (answered from the ticket)."""
    settings = profile.settings
    secret = job_secret(profile.name, context) if settings.logs_in else None
    return job_client(
        profile,
        secret or "",
        context,
        site=settings.site,
        errors=ApiErrors(profile.name),
        transport=open_transport(),
        access=settings.login.access,
        headers=settings.headers,
    )


def clear_text_warnings(profile: HttpProfile) -> tuple[Issue, ...]:
    """SECRET_NOT_ENCRYPTED for a profile whose secret crosses a network in the clear."""
    setting = profile.settings.in_the_clear
    if setting is None:
        return ()
    return (
        Issue(
            "SECRET_NOT_ENCRYPTED",
            f"profile {profile.name!r} sends its secret over plain http, which anyone on the "
            "way can read, and a proxy this computer is set up with",
            f"Use the API's https address: toft vault edit {word(profile.name)} --settings "
            f"{setting}=https://HOST/PATH",
        ),
    )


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
