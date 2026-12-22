"""The job's side of a profile: its settings, its secret, and the mailbox opened with them. What
sends a request, and the driver of `ews`, are imported here alone, when a job connects."""

from __future__ import annotations

import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from toft.core.errors import HandlerError
from toft.core.shell import word
from toft.dispatch import HandlerContext, profiles
from toft.dispatch.http import Access, Key, NoToken, TokenAccess, Transport, job_client
from toft.dispatch.profiles import Profile, level_of, no_secret
from toft_mail import errors
from toft_mail.configs import EWS, OWA, EwsConfig, MailConfig, OwaConfig
from toft_mail.graph import IMMUTABLE_IDS, GraphMailbox
from toft_mail.mailbox import Mailbox
from toft_mail.settings import (
    EwsSettings,
    LoginKind,
    OwaSettings,
    ews_settings,
    owa_settings,
)

OwaProfile = Profile[OwaSettings, OwaConfig]
EwsProfile = Profile[EwsSettings, EwsConfig]
MailProfile = OwaProfile | EwsProfile


def open_transport() -> Transport:
    """What sends an `owa` job's requests (a test gives one that has no network)."""
    from toft.dispatch.http.stdlib import HttpTransport

    return HttpTransport()


def clock() -> float:
    """What an `ews` job's times are measured by (a test gives its own); an `owa` job's is its
    transport's."""
    return time.monotonic()


def open_ews(profile: EwsProfile, password: str, config: MailConfig, fewer: str | None) -> Mailbox:
    """An `ews` job's mailbox."""
    from toft_mail.types.ews import EwsMailbox

    return EwsMailbox(
        profile, password, own=errors.EwsErrors(profile.name, fewer), config=config, clock=clock
    )


@contextmanager
def opened(
    profile: MailProfile, context: HandlerContext, fewer: str | None = None
) -> Iterator[Mailbox]:
    """The mailbox of a job's profile. The secret is read here (answered from the ticket); the
    sign-in goes out with the first request. It is closed however the block ends. `fewer` is how
    the call may ask for fewer messages (`errors.MailErrors`)."""
    config = context.config
    assert isinstance(config, MailConfig)
    secret = profiles.job_secret(profile.name, context) or ""
    if isinstance(profile.settings, OwaSettings):
        box: Mailbox = _graph(profile, profile.settings, secret, context, config, fewer)
    else:
        box = open_ews(profile, secret, config, fewer)
    try:
        yield box
    finally:
        box.close()


def _graph(
    profile: OwaProfile,
    settings: OwaSettings,
    secret: str,
    context: HandlerContext,
    config: MailConfig,
    fewer: str | None,
) -> GraphMailbox:
    transport, own = open_transport(), errors.GraphErrors(profile.name, settings, fewer)

    def refused(answer: NoToken) -> HandlerError:
        return errors.token_refused(profile.name, settings.login, answer)

    def access(key: Key) -> Access:
        return TokenAccess(settings.tokens, _token_form(settings, key.secret), key, refused)

    client = job_client(
        profile,
        secret,
        context,
        site=settings.graph,
        errors=own,
        transport=transport,
        access=access,
        headers=(IMMUTABLE_IDS,),
    )
    return GraphMailbox(
        client,
        settings.mailbox,
        server=settings.server,
        own=own,
        config=config,
        clock=transport.clock,
    )


def _token_form(settings: OwaSettings, secret: str) -> list[tuple[str, str]]:
    """What a token is asked for with. Neither way needs a person: the app's own secret, or what
    is left of the sign-in a person did once."""
    form = [("client_id", settings.client_id), ("scope", settings.scope)]
    if settings.login is LoginKind.OAUTH_CLIENT:
        return [("grant_type", "client_credentials"), ("client_secret", secret), *form]
    return [("grant_type", "refresh_token"), ("refresh_token", secret), *form]


def read_profile(name: str, resolved: Mapping[str, Any]) -> MailProfile:
    """A profile on owa or ews, its settings and connector values refused when they can't open a
    mailbox, and a missing secret too: a job asks no one for it."""
    platform, given = resolved.get("platform"), resolved.get("settings") or {}
    connector, level = resolved.get("connector") or {}, level_of(resolved)
    has_secret = bool(resolved.get("has_secret"))
    if platform == OWA:
        settings = owa_settings(name, given)
        if not has_secret:
            if settings.login is LoginKind.OAUTH_DEVICE:
                raise errors.sign_in_required(name)
            raise no_secret(name, "has no client secret for its app to sign in with")
        return Profile(name, settings, OwaConfig.from_dict(connector), level)
    if platform == EWS:
        server = ews_settings(name, given)
        if not has_secret:
            raise no_secret(name, "has no password to sign in with")
        return Profile(name, server, EwsConfig.from_dict(connector), level)
    raise errors.invalid(
        f"profile {name!r} is on platform {platform!r}, which holds no mailbox",
        "Use a profile on owa (Exchange Online) or ews (Exchange on your own servers); toft "
        f"vault list shows each profile's platform. Files on SFTP are transfer's: toft transfer "
        f"list {word(name)}.",
        "NOT_A_MAILBOX",
    )
