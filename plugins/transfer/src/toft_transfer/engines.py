"""The job's side of a profile: its settings, its secret, and the connection made of them. The
driver is imported here alone, when a job connects."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from toft.core.shell import word
from toft.dispatch import HandlerContext, Planner, profiles
from toft.dispatch.connectors import LOCAL, platform_removed
from toft.dispatch.profiles import Profile, level_of, no_secret
from toft_transfer import errors
from toft_transfer.configs import SFTP, SftpConfig, TransferConfig
from toft_transfer.credentials import PrivateKey, credential_of
from toft_transfer.remote import Remote
from toft_transfer.server import HostKey, ServerFailed, Ssh
from toft_transfer.settings import SftpSettings, sftp_settings

HTTP = "http"
SftpProfile = Profile[SftpSettings, SftpConfig]


def open_ssh(timeout_s: float) -> Ssh:
    """What makes a job's connection (a test gives one that has no network)."""
    from toft_transfer.types.sftp import ParamikoSsh

    return ParamikoSsh(timeout_s)


def planned_profile(name: str, planner: Planner, *, dry_run: bool = False) -> SftpProfile:
    """A call's profile while planning (`toft.dispatch.profiles`), which must say which key is
    the server's: HOST_KEY_UNKNOWN. Only the probe plans one that does not."""
    profile = profiles.planned_profile(name, planner, read_profile, dry_run=dry_run)
    if profile.settings.fingerprint is None:
        raise errors.key_not_known(name)
    return profile


@dataclass(frozen=True)
class Job:
    """A job's connection, logged in: the server's files, the key it presented, and what it
    was logged in to with (`password`, `private key`)."""

    remote: Remote
    host_key: HostKey
    login: str


@contextmanager
def connected(profile: SftpProfile, context: HandlerContext) -> Iterator[Job]:
    """The files of a job's server, logged in to. The secret is read, the server
    reached, and its key compared, in that order; only then is the login sent. The
    connection is closed however the block ends."""
    config = context.config
    assert isinstance(config, TransferConfig)
    credential = credential_of(profile.name, profiles.job_secret(profile.name, context) or "")
    if isinstance(credential, PrivateKey) and credential.passphrase:
        context.mark_secret(credential.passphrase)
    settings, timeout_s = profile.settings, profile.config.timeout_s

    def failed(exc: ServerFailed, place: str) -> Exception:
        return errors.failed(profile.name, settings.user, settings.address, place, exc, timeout_s)

    ssh = open_ssh(timeout_s)
    try:
        loaded = ssh.load(credential)
        connection = ssh.connect(settings.host, settings.port)
    except ServerFailed as exc:
        raise failed(exc, "the connection") from None
    try:
        refuse_untrusted(profile, connection.host_key)
        try:
            connection.login(settings.user, loaded)
            sftp = connection.sftp()
        except ServerFailed as exc:
            raise failed(exc, "the login") from None
        remote = Remote(profile.name, settings.base_dir, sftp, config, failed)
        yield Job(remote, connection.host_key, credential.says)
    finally:
        connection.close()


def refuse_untrusted(profile: SftpProfile, key: HostKey) -> None:
    """HOST_KEY_UNKNOWN when the profile names no key, HOST_KEY_CHANGED for another than its
    own. Nothing is ever added by itself, and a job has no one to ask."""
    known, address = profile.settings.fingerprint, profile.settings.address
    if known is None:
        raise errors.key_presented(profile.name, address, key)
    if key.fingerprint != known:
        raise errors.key_changed(profile.name, address, known, key)


def read_profile(name: str, resolved: Mapping[str, Any], *, probing: bool = False) -> SftpProfile:
    """A profile on sftp, its settings and connector values refused when they can't make a
    connection. `probing` takes a `fingerprint` that can't be a key's as none."""
    platform = resolved.get("platform")
    if platform == LOCAL:
        raise platform_removed(name)
    if platform != SFTP:
        fix = (
            "Files over HTTP are httpapi's: toft httpapi download "
            f"{word(name)} PATH --to-scope SCOPE"
            if platform == HTTP
            else "Use a profile on sftp; toft vault list shows each profile's platform."
        )
        raise errors.invalid(
            "NOT_AN_SFTP_PROFILE",
            f"profile {name!r} is on platform {platform!r}, which is no SFTP server's",
            fix,
        )
    settings = sftp_settings(name, resolved.get("settings") or {}, probing=probing)
    if not resolved.get("has_secret"):
        raise no_secret(name, "has no password or private key to log in with")
    config = SftpConfig.from_dict(resolved.get("connector") or {})
    return Profile(name, settings, config, level_of(resolved))
