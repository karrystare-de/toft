"""A profile's secret as what it logs in with: a password, or a private key, which
`toft.core.private_keys` tells apart (light: no driver). A key is read from this text alone: no
key file, no `~/.ssh` and no ssh agent is ever looked at, and none is written.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.private_keys import NotAPrivateKey, key_in
from toft.core.shell import word


@dataclass(frozen=True)
class Password:
    text: str = field(repr=False)
    says = "password"


@dataclass(frozen=True)
class PrivateKey:
    text: str = field(repr=False)
    passphrase: str | None = field(default=None, repr=False)
    says = "private key"


Credential = Password | PrivateKey


def credential_of(profile: str, secret: str) -> Credential:
    """The secret of `profile` as a password, or as a private key and its passphrase.
    KEY_UNREADABLE for one that holds a key, or part of one, and none toft can log in with:
    it is never sent as a password."""
    try:
        key = key_in(secret)
    except NotAPrivateKey as exc:
        raise key_unreadable(profile, str(exc)) from None
    return Password(secret) if key is None else PrivateKey(key.text, key.passphrase)


def key_unreadable(profile: str, what: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "KEY_UNREADABLE",
        f"with profile {profile!r}, its secret {what}",
        "Give it an OpenSSH private key whole, from its first line to its last: toft vault "
        f"edit {word(profile)} --secret -, which takes it pasted, or the key's file piped in. "
        "ssh-keygen -t ed25519 makes one, and ssh-keygen -p -f FILE writes an older one anew; "
        "PuTTYgen exports one (Conversions, Export OpenSSH key).",
    )
