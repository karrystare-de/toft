"""A profile's settings as an SFTP connection needs them (light: no driver).

They are read while a call is planned, in main, so a profile that can't connect fails before a
runtime is chosen or built. A refusal names the setting, never its value.

- `host`, `port` (22) and `user`;
- `fingerprint`: the server's key, `SHA256:...` as `ssh-keygen -lf` writes it. It is no secret.
  Only the probe connects without one, or with one that can't be a key's (`probing`), to show
  what the server presents;
- `base_dir`: the folder `dir` starts from (default: the login's own).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from toft.core.shell import word
from toft.dispatch.profiles import known_settings, port_setting, settings_invalid, text_setting
from toft_transfer.configs import SFTP
from toft_transfer.paths import DRIVE

PORT = 22
KEYS = ("host", "port", "user", "fingerprint", "base_dir")
_HOST = re.compile(r"[^\s/@]+")
_FINGERPRINT = re.compile(r"(SHA256:[A-Za-z0-9+/]{43})=?")


@dataclass(frozen=True, kw_only=True)
class SftpSettings:
    host: str
    port: int
    user: str
    fingerprint: str | None
    base_dir: str

    @property
    def address(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{host}:{self.port}"


def sftp_settings(
    profile: str, settings: Mapping[str, Any], *, probing: bool = False
) -> SftpSettings:
    known_settings(profile, settings, SFTP, KEYS)
    host = text_setting(profile, settings, "host", "--settings host=HOST")
    if not _HOST.fullmatch(host) or "://" in host:
        raise settings_invalid(
            profile,
            "its `host` holds more than a host's name or address (a scheme, a user or a path)",
            "--settings host=HOST --settings user=USER --settings port=N --settings "
            "base_dir=/FOLDER",
        )
    return SftpSettings(
        host=host.removeprefix("[").removesuffix("]"),
        port=port_setting(profile, settings, PORT),
        user=text_setting(profile, settings, "user", "--settings user=USER"),
        fingerprint=_fingerprint(profile, settings, probing),
        base_dir=_base_dir(profile, settings),
    )


def _fingerprint(profile: str, settings: Mapping[str, Any], probing: bool) -> str | None:
    given = settings.get("fingerprint")
    if given is None:
        return None
    found = _FINGERPRINT.fullmatch(given.strip()) if isinstance(given, str) else None
    if found is None:
        if probing:  # it knows no key by this, so it shows the server's and logs in to nothing
            return None
        fix = (
            "--settings fingerprint=SHA256:... (see the key the server presents: toft vault "
            f"test {word(profile)})"
        )
        raise settings_invalid(
            profile, "its `fingerprint` is not SHA256: and 43 characters, as ssh-keygen -lf", fix
        )
    return found[1]


def _base_dir(profile: str, settings: Mapping[str, Any]) -> str:
    if settings.get("base_dir") is None:
        return ""
    fix = "--settings base_dir=/FOLDER"
    folder = text_setting(profile, settings, "base_dir", fix)
    if DRIVE.match(folder):
        raise settings_invalid(
            profile,
            "its `base_dir` begins with a drive, and a server's folder begins with / (Git Bash "
            "rewrites a leading /)",
            f"{fix} (in Git Bash, //FOLDER)",
        )
    return folder
