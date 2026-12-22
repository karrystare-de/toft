"""What every plugin that connects with a profile does with the vault's answer
(`vault.resolve`), so each says it in the same words: its level, its settings' refusals, a
port, and a secret it needs and has not.

A profile is tested while a call is planned, in main, so one that can't connect fails before a
runtime is chosen or built. A refusal names the setting, never its value: a login typed in the
wrong place may be in it.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Mapping, Sequence
from typing import Any

from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError, with_names
from toft.core.shell import word

PORT_FIX = "--settings port=N"
_PORT = re.compile(r"[0-9]{1,9}")


def level_of(resolved: Mapping[str, Any]) -> Classification:
    """The profile's classification: the level of everything read through it."""
    return Classification(resolved["classification"])


def level_from(profile: str) -> str:
    """What set the level of rows and files read through `profile`, for a refusal's hint."""
    return f"profile {profile}, where they are read from"


def settings_invalid(profile: str, what: str, fix: str) -> HandlerError:
    """SETTINGS_INVALID: profile `profile`'s settings can't make a connection; `what` names
    the setting (never its value), `fix` the settings to give."""
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "SETTINGS_INVALID",
        f"profile {profile!r}: {what}",
        f"Give it: toft vault edit {word(profile)} {fix}",
    )


def no_secret(profile: str, what: str) -> HandlerError:
    """NO_SECRET: `profile` needs a secret and has none; `what` says so in the module's words
    (`has no password to log in with`)."""
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "NO_SECRET",
        f"profile {profile!r} {what}",
        f"Give it one: toft vault edit {word(profile)} --secret -",
    )


def known_settings(
    profile: str, settings: Mapping[str, Any], platform: str, keys: Sequence[str]
) -> None:
    """SETTINGS_INVALID for a setting no profile on `platform` takes, with its close name:
    one misspelt would be ignored, and the one meant found missing."""
    for key in settings:
        if key not in keys:
            near = difflib.get_close_matches(key, keys, n=1)  # with_names' own rule
            fix = f"--settings {key}=null" + (f" --settings {near[0]}=VALUE" if near else "")
            what = f"`{key}` is no setting of a profile on {platform}."
            raise settings_invalid(profile, with_names(what, key, keys, "Settings"), fix)


def text_setting(profile: str, settings: Mapping[str, Any], key: str, fix: str) -> str:
    """A setting that must be there, and be text, trimmed."""
    value = settings.get(key)
    if value is None:
        raise settings_invalid(profile, f"its settings have no `{key}`", fix)
    if not isinstance(value, str) or not value.strip():
        raise settings_invalid(profile, f"its `{key}` setting is not text", fix)
    return value.strip()


def port_setting(profile: str, settings: Mapping[str, Any], default: int) -> int:
    """The `port` setting, a number or its text; `default` without one."""
    value = settings.get("port", default)
    if isinstance(value, str) and _PORT.fullmatch(value.strip()):
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int):
        raise settings_invalid(profile, "its `port` setting is not a number", PORT_FIX)
    port_in_range(profile, value)
    return value


def port_in_range(profile: str, port: int) -> None:
    """SETTINGS_INVALID for a port no server has, also one read from an address."""
    if not 0 < port < 65536:
        raise settings_invalid(profile, "its `port` is not 1 to 65535", PORT_FIX)
