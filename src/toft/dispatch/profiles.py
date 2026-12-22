"""What every plugin that connects with a profile does with the vault's answer
(`vault.resolve`), so each says it in the same words: its level, and its settings' refusals.

A profile is tested while a call is planned, in main, so one that can't connect fails before a
runtime is chosen or built. A refusal names the setting, never its value: a login typed in the
wrong place may be in it.
"""

from __future__ import annotations

import difflib
from collections.abc import Mapping, Sequence
from typing import Any

from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError, with_names
from toft.core.shell import word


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
