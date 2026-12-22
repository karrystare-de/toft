"""The job's side of a profile: its settings, its secret, and the mailbox opened with them. What
sends a request, and the driver of `ews`, are imported here alone, when a job connects."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from toft.core.shell import word
from toft.dispatch import HandlerContext, profiles
from toft.dispatch.http import Connection, HttpClient, Key, NoToken, TokenAccess, Transport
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


def open_ews(
    profile: EwsProfile, password: str, config: MailConfig, tick: Callable[[], None]
) -> Mailbox:
    """An `ews` job's mailbox (a test gives one that has no driver)."""
    from toft_mail.types.ews import EwsMailbox

    return EwsMailbox(profile, password, config, tick)


@contextmanager
def opened(profile: MailProfile, context: HandlerContext) -> Iterator[Mailbox]:
    """The mailbox of a job's profile. The secret is read here (answered from the ticket); the
    sign-in goes out with the first request. It is closed however the block ends."""
    config = context.config
    assert isinstance(config, MailConfig)
    secret = profiles.job_secret(profile.name, context) or ""
    if isinstance(profile.settings, OwaSettings):
        box: Mailbox = _graph(profile, profile.settings, secret, context, config)
    else:
        tick = _pace(profile.name, config.max_list_s, time.monotonic)
        box = open_ews(profile, secret, config, tick)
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
) -> GraphMailbox:
    transport = open_transport()
    connection = Connection(
        errors=errors.GraphErrors(profile.name, settings),
        transport=transport,
        timeout_s=profile.config.timeout_s,
    )
    key = Key(
        profile=profile.name,
        secret=secret,
        connection=connection,
        mark_secret=context.mark_secret,
    )

    def refused(answer: NoToken) -> Exception:
        return errors.token_refused(profile.name, settings.login, answer)

    client = HttpClient(
        settings.graph,
        connection,
        TokenAccess(settings.tokens, _token_form(settings, secret), key, refused),
        retries=profile.config.retries,
        headers=(IMMUTABLE_IDS,),
    )
    return GraphMailbox(
        client,
        settings.mailbox,
        server=settings.server,
        max_page_bytes=config.max_page_bytes,
        tick=_pace(profile.name, config.max_list_s, transport.clock),
    )


def _token_form(settings: OwaSettings, secret: str) -> list[tuple[str, str]]:
    """What a token is asked for with. Neither way needs a person: the app's own secret, or what
    is left of the sign-in a person did once."""
    form = [("client_id", settings.client_id), ("scope", settings.scope)]
    if settings.login is LoginKind.OAUTH_CLIENT:
        return [("grant_type", "client_credentials"), ("client_secret", secret), *form]
    return [("grant_type", "refresh_token"), ("refresh_token", secret), *form]


def _pace(profile: str, seconds: float, clock: Callable[[], float]) -> Callable[[], None]:
    """A `tick` that raises LIST_TOO_LONG once `seconds` have gone by since now."""
    started = clock()

    def tick() -> None:
        if clock() - started > seconds:
            raise errors.list_too_long(profile, seconds)

    return tick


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
