"""The transfer module's errors (light: no driver). Each names the profile and what was asked
for, never what the server said: its words are its own, and it was sent the secret. Each hint
says how to fix it."""

from __future__ import annotations

import re
from collections.abc import Sequence

from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.packages import download_command
from toft.core.shell import word
from toft.dispatch.files import is_pattern
from toft_transfer.credentials import key_unreadable
from toft_transfer.server import HostKey, ServerFailed, Trouble

FEATURE = "transfer[sftp]"
_COMPARE = (
    "Ask the server's administrator for its fingerprint, by another way than this connection "
    "(on the server: ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub)"
)


def invalid(code: str, message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, code, message, hint)


def outside(code: str, message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.EXTERNAL, code, message, hint)


# -- the server's key -----------------------------------------------------------------------------


def key_not_known(profile: str) -> HandlerError:
    """HOST_KEY_UNKNOWN while planning: the profile does not say which key is the server's."""
    name = word(profile)
    return HandlerError(
        ErrorCategory.PERMISSION,
        "HOST_KEY_UNKNOWN",
        f"profile {profile!r} does not say which key is its server's, so nothing is read from it",
        f"See the key the server presents: toft vault test {name}. {_COMPARE}; when the two are "
        f"the same: toft vault edit {name} --settings fingerprint=SHA256:...",
    )


def key_presented(profile: str, address: str, key: HostKey) -> HandlerError:
    """HOST_KEY_UNKNOWN by the probe, which shows the key; nothing was sent to the server."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "HOST_KEY_UNKNOWN",
        f"with profile {profile!r}, {address} presents the {key.kind} key {key.fingerprint}, and "
        "the profile does not say that it is the server's; no login was sent",
        f"{_COMPARE}. When it is the same, keep it: toft vault edit {word(profile)} --settings "
        f"fingerprint={key.fingerprint}",
    )


def key_changed(profile: str, address: str, known: str, key: HostKey) -> HandlerError:
    """HOST_KEY_CHANGED: another key than the profile's. No login was sent."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "HOST_KEY_CHANGED",
        f"with profile {profile!r}, {address} presents the {key.kind} key {key.fingerprint}, and "
        f"the profile knows the server by {known}; no login was sent",
        "Someone may be between you and the server, or it has a new key. A server also has one "
        "key of each kind, and its administrator may have given another's: ask for the "
        f"{key.kind} one. Only when they confirm it: toft vault edit {word(profile)} --settings "
        f"fingerprint={key.fingerprint}",
    )


# -- a step that failed ---------------------------------------------------------------------------


def failed(
    profile: str, user: str, address: str, place: str, exc: ServerFailed, seconds: float
) -> HandlerError:
    """The error for a step that failed at `place` (`the login`, `out/a.csv`)."""
    name, said = word(profile), f"with profile {profile!r}, {place}"
    secret = f"toft vault edit {name} --secret -"
    show = f"toft vault show {name}"
    match exc.trouble:
        case Trouble.UNREACHABLE:
            return outside(
                "SFTP_UNREACHABLE",
                f"with profile {profile!r}, {address} could not be reached ({exc.error})",
                f"Check `host` and `port` ({show}) and that this machine can reach them (a VPN, "
                "a firewall); then run it again.",
            )
        case Trouble.TIMEOUT:
            return outside(
                "SFTP_TIMEOUT",
                f"{said} took longer than {seconds:g} seconds",
                "Run it again; for a slow server give it more time: toft vault edit "
                f"{name} --connector timeout_s=120",
            )
        case Trouble.BROKEN:
            return outside(
                "SFTP_BROKEN",
                f"{said}: the connection broke off, or what answers is no SFTP server "
                f"({exc.error})",
                f"Run it again. If it goes on, check `host` and `port` ({show}): SFTP is SSH's, "
                "on port 22 as a rule, and is not FTP or FTPS.",
            )
        case Trouble.INCOMPATIBLE:
            return outside(
                "SSH_INCOMPATIBLE",
                f"{said}: the server and toft have no algorithm in common",
                "The server is too old to connect to safely (SHA-1 keys, for one, are not "
                "taken): its administrator must update it.",
            )
        case Trouble.KEY_LOCKED:
            return invalid(
                "KEY_LOCKED",
                f"with profile {profile!r}, its private key has a passphrase, and none that opens "
                "it is in the secret",
                f"Give the key again, with its passphrase after it: {secret}, which asks for "
                "both in a terminal; from a pipe it is the line after the key's last.",
            )
        case Trouble.KEY_UNREADABLE:
            return key_unreadable(profile, "is a private key that can't be read")
        case Trouble.LOGIN:
            return HandlerError(
                ErrorCategory.PERMISSION,
                "LOGIN_FAILED",
                f"with profile {profile!r}, {address} did not accept the login of {user!r}",
                f"Check `user` ({show}) and give the secret again: {secret}. For a private key, "
                "its .pub file's line must be on the server, in that user's authorized_keys.",
            )
        case Trouble.LOGIN_KIND:
            return HandlerError(
                ErrorCategory.PERMISSION,
                "LOGIN_WAY_REFUSED",
                f"with profile {profile!r}, {address} takes no login of this kind",
                "A server may take only a private key, or only a password. Give the other as the "
                f"secret, with {secret}.",
            )
        case Trouble.SECOND_STEP:
            return HandlerError(
                ErrorCategory.UNSUPPORTED,
                "LOGIN_NEEDS_MORE",
                f"with profile {profile!r}, {address} took the login, and wants a second step "
                "after it",
                "A call can't answer a second step (a code, or a key and a password): ask the "
                "server's administrator for a login that needs one step.",
            )
        case Trouble.NO_SFTP:
            return outside(
                "SFTP_NOT_OFFERED",
                f"with profile {profile!r}, {address} took the login of {user!r} and gives it no "
                "SFTP",
                "Ask the server's administrator to turn SFTP on for that user.",
            )
        case Trouble.MISSING:
            return HandlerError(
                ErrorCategory.NOT_FOUND,
                "REMOTE_NOT_FOUND",
                f"{said} is not on the server",
                f"See what is there: toft transfer list {name}. `dir` starts from the profile's "
                f"base_dir ({show}), or at the server's top when it begins with /.",
            )
        case Trouble.DENIED:
            return HandlerError(
                ErrorCategory.PERMISSION,
                "REMOTE_DENIED",
                f"{said} may not be read by {user!r}",
                "Ask the server's administrator to let that user read it.",
            )
        case _:
            return outside(
                "REMOTE_REFUSED",
                f"{said}: the server refused it, and did not say why in a way toft knows",
                "Run it again; if it goes on, ask the server's administrator.",
            )


# -- which files ----------------------------------------------------------------------------------


def nothing_matches(
    profile: str, folder: str, name: str, names: Sequence[str] | None
) -> HandlerError:
    """REMOTE_NOT_FOUND; `names` are the files the folder does hold (None: not known)."""
    near = close_name(name, names or ())
    held = "" if names is None else f"The folder holds {len(names) or 'no'} file(s)."
    see = f"toft transfer list {word(profile)}" + (f" {word(folder)}" if folder else "")
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "REMOTE_NOT_FOUND",
        f"with profile {profile!r}, no file in {place(folder)} is or matches `{name}`",
        " ".join(p for p in (near, held, f"See them: {see}", "(names keep their case).") if p),
    )


def close_name(name: str, names: Sequence[str]) -> str:
    """What a `name` that matches nothing may have meant: the file called just that, which its
    own wildcard keeps it from, or the one closest to it."""
    if is_pattern(name) and name in names:
        itself = re.sub(r"([*?[])", r"[\1]", name)
        return f"One is called just that; `*`, `?` and `[` are a pattern, so write `{itself}`."
    return did_you_mean(name, names)


def not_a_file(profile: str, path: str, what: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "NOT_A_FILE",
        f"with profile {profile!r}, {path} is {what}, not a file",
        "Only plain files are read, and links are not followed: name the file itself. A "
        "folder's files are a pattern in it: dir='out', name='*'.",
    )


def too_many_names(profile: str, folder: str, most: int) -> HandlerError:
    return outside(
        "TOO_MANY_NAMES",
        f"with profile {profile!r}, {place(folder)} lists more than {most:_} names",
        "Name the file itself (no pattern), or a folder with fewer; or raise the transfer "
        "config's `max_names`.",
    )


def list_too_long(profile: str, folder: str, seconds: float) -> HandlerError:
    return outside(
        "SFTP_TIMEOUT",
        f"with profile {profile!r}, listing {place(folder)} took longer than {seconds:g} seconds",
        "Name the file itself (no pattern), or a folder with fewer names; or raise the transfer "
        "config's `max_list_s`.",
    )


# -- one file -------------------------------------------------------------------------------------


def size_mismatch(profile: str, path: str, said: int, came: int | None) -> HandlerError:
    """SIZE_MISMATCH; `came` is None for more than the server said."""
    got = f"more than {said:_} came" if came is None else f"{came:_} came"
    return outside(
        "SIZE_MISMATCH",
        f"with profile {profile!r}, the server said {path} is {said:_} bytes, and {got}; it was "
        "not kept",
        "The file may still be being written there: run the call again once it is finished.",
    )


def size_unknown(profile: str, path: str) -> HandlerError:
    return outside(
        "SIZE_UNKNOWN",
        f"with profile {profile!r}, the server does not say how large {path} is, so a copy cut "
        "short could not be told from a whole one; it was not downloaded",
        "Ask the server's administrator: every SFTP server can give a file's size.",
    )


def driver_missing() -> HandlerError:
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "DRIVER_MISSING",
        "paramiko is not installed here, so no sftp profile can connect",
        f"A runtime gets {word(FEATURE)} for a profile on sftp: download it while online "
        f"({download_command([FEATURE])}) and run the call again.",
    )


def place(folder: str) -> str:
    return f"`{folder}`" if folder else "the profile's folder"
