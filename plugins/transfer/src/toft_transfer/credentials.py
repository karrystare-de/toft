"""A profile's secret as what it logs in with: a password, or a private key told by its own
first line (light: no driver). A key is read from this text alone: no key file, no `~/.ssh` and
no ssh agent is ever looked at, and none is written.

A key's passphrase, when it has one, is the line after the key's last: one secret holds both.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.shell import word

KEY_BEGIN, KEY_END = "-----BEGIN ", "-----END "
PUTTY = "PuTTY-User-Key-File-"
PRIVATE = "PRIVATE KEY-----"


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
    KEY_UNREADABLE for text that begins as a key and is none toft can log in with: it is
    never sent as a password."""
    text = secret.strip()
    if text.startswith(PUTTY):
        raise key_unreadable(profile, "is a key in PuTTY's own format")
    if not text.startswith(KEY_BEGIN):
        return Password(secret)
    lines = text.splitlines()
    if not lines[0].rstrip().endswith(PRIVATE):
        raise key_unreadable(profile, "is a certificate or a public key, not a private one")
    end = next((n for n, line in enumerate(lines) if line.startswith(KEY_END)), None)
    if end is None:
        raise key_unreadable(profile, "is a private key cut off before its last line")
    after = "\n".join(lines[end + 1 :]).strip("\n")
    if "\n" in after:
        raise key_unreadable(profile, "has more than a passphrase after its private key")
    return PrivateKey("\n".join(lines[: end + 1]) + "\n", after or None)


def key_unreadable(profile: str, what: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "KEY_UNREADABLE",
        f"profile {profile!r}: its secret {what}",
        "Give it an OpenSSH private key whole, from its first line to its last: toft vault "
        f"edit {word(profile)} --secret -, which takes it pasted, or the key's file piped in. "
        "ssh-keygen -t ed25519 makes one, and ssh-keygen -p -f FILE writes an older one anew; "
        "PuTTYgen exports one (Conversions, Export OpenSSH key).",
    )
