"""The job's side of a profile: its settings, its secret and the client made of them. The
transport is imported here alone, when a job sends its first request."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import HandlerContext, Planner
from toft.dispatch.profiles import level_of
from toft_httpapi import settings as profile_settings
from toft_httpapi.client import HttpClient
from toft_httpapi.configs import HTTP, HttpConfig
from toft_httpapi.connection import Connection
from toft_httpapi.logins import Key
from toft_httpapi.settings import HttpSettings
from toft_httpapi.transport import Transport

RESOLVE = "vault.resolve"
SECRET = "vault.secret"


@dataclass(frozen=True)
class Profile:
    """A profile as main resolved it, never its secret: its settings read, its connector
    values over their defaults, its level."""

    name: str
    settings: HttpSettings
    config: HttpConfig
    level: Classification


def open_transport() -> Transport:
    """What sends a job's requests (a test gives one that has no network)."""
    from toft_httpapi.types.http import HttpTransport

    return HttpTransport()


def planned_profile(name: str, planner: Planner, *, dry_run: bool = False) -> Profile:
    """A call's profile while planning, its settings and connector values refused now. A
    `dry_run` sends nothing, so it is resolved only: no secret is fetched."""
    return _profile(name, planner.ask(RESOLVE, name=name) if dry_run else planner.profile(name))


def job_profile(name: str, context: HandlerContext) -> Profile:
    """The job's profile, as main resolved it (answered from the ticket)."""
    return _profile(name, context.dispatch(RESOLVE, name=name).report)


def open_client(profile: Profile, context: HandlerContext) -> HttpClient:
    """The client of a job's profile, with its secret (answered from the ticket)."""
    secret = None
    if profile.settings.logs_in:
        secret = context.dispatch(SECRET, name=profile.name).report["secret"]
    key = Key(
        profile=profile.name,
        secret=secret or "",
        connection=Connection(
            profile=profile.name, transport=open_transport(), timeout_s=profile.config.timeout_s
        ),
        mark_secret=context.mark_secret,
    )
    return HttpClient(profile.settings, key, profile.config.retries)


def _profile(name: str, resolved: Mapping[str, Any]) -> Profile:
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
